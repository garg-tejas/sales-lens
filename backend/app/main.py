from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import anyio
from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect, WebSocketState

from app.config import settings
from app.db import SessionLocal, get_db
from app.models import Call, Insight, Transcript
from app.schemas import CallOut, QueryRequest, TicketResponse, UploadResponse
from app.security import (
    check_production_settings,
    issue_ticket,
    origin_is_allowed,
    require_key,
    ticket_is_valid,
)
from app.services import redis_state
from app.services.jobs import RETRY_MESSAGE, JobRunner
from app.services.llm import LLMUnavailable
from app.services.models import get_diarization, get_embedder, get_whisper
from app.services.rag import delete_index, query_transcript
from app.services.review_replay import existing_review_events
from app.services.uploads import (
    ALLOWED_SUFFIXES,
    InvalidUpload,
    UploadSizeLimit,
    display_name,
    find_recording,
    save_recording,
)

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s %(message)s"
)
logger = logging.getLogger("saleslens")


def preload_models() -> None:
    for name, load in (
        ("Whisper", get_whisper),
        ("diarization", get_diarization),
        ("embedding", get_embedder),
    ):
        try:
            load()
        except Exception:
            logger.exception("Failed to preload the %s model", name)
    logger.info("Model preloading complete.")


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    check_production_settings(settings)
    if not settings.api_key:
        logger.warning("API_KEY is not set, so anyone who can reach this API can read every call")
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    if settings.preload_models:
        await asyncio.to_thread(preload_models)
    app.state.jobs = JobRunner()
    yield
    app.state.jobs.shutdown()


app = FastAPI(title="SalesLens API", version="0.3.0", lifespan=lifespan)
app.add_middleware(UploadSizeLimit)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/ready")
def ready(db: Session = Depends(get_db)) -> JSONResponse:
    checks = {}
    for name, probe in (
        ("database", lambda: db.execute(text("SELECT 1"))),
        ("redis", redis_state.redis_client.ping),
    ):
        try:
            probe()
            checks[name] = "ok"
        except Exception:
            logger.exception("Readiness check failed: %s", name)
            checks[name] = "unavailable"
    healthy = all(value == "ok" for value in checks.values())
    return JSONResponse(checks, status_code=200 if healthy else 503)


@app.post("/calls/upload", response_model=UploadResponse, dependencies=[Depends(require_key)])
def upload_call(file: UploadFile = File(...), db: Session = Depends(get_db)) -> UploadResponse:
    call_id = uuid.uuid4()
    filename = display_name(file.filename)
    try:
        path = save_recording(call_id, filename, file.file)
    except InvalidUpload as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc

    try:
        db.add(Call(id=call_id, filename=filename, language="auto", duration=0.0))
        db.commit()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return UploadResponse(call_id=call_id, status="queued")


def _saved_state(call_id: uuid.UUID) -> dict:
    """Session state from Redis, or from PostgreSQL once the cached copy has expired."""
    state = redis_state.get_state(str(call_id))
    if state:
        return state
    with SessionLocal() as db:
        call = db.get(Call, call_id)
        if call is None:
            return {}
        if call.status != "completed":
            return {"status": call.status}
        return {"status": "completed", "segments": _load_segments(db, call_id)}


def _load_segments(db: Session, call_id: uuid.UUID) -> list[dict]:
    rows = db.scalars(
        select(Transcript)
        .where(Transcript.call_id == call_id)
        .order_by(Transcript.start_time, Transcript.id)
    )
    return [
        {
            "speaker": row.speaker,
            "text": row.text,
            "start_time": row.start_time,
            "end_time": row.end_time,
        }
        for row in rows
    ]


async def _follow_events(websocket: WebSocket, call_id: str, since_seq: int) -> None:
    """Forward the call's event log until it ends or its worker disappears."""
    cursor = since_seq
    while True:
        # Read the lease first: a worker publishes its last event before it lets go.
        running = await asyncio.to_thread(redis_state.lease_is_held, call_id)
        events = await asyncio.to_thread(redis_state.get_events_since, call_id, cursor)
        for event in events:
            await websocket.send_json(event)
            cursor = event["seq"]
            if event["type"] in ("completed", "error"):
                return
        if not running:
            await websocket.send_json(
                {"type": "error", "message": RETRY_MESSAGE, "retryable": True}
            )
            return
        await asyncio.sleep(settings.stream_poll_sec)


async def _wait_for_disconnect(websocket: WebSocket) -> None:
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass


@app.websocket("/calls/{call_id}/stream")
async def stream_call(call_id: str, websocket: WebSocket) -> None:
    # Closing before accept() rejects the handshake with HTTP 403.
    if not origin_is_allowed(websocket.headers.get("origin")) or not ticket_is_valid(
        websocket.query_params.get("ticket"), call_id
    ):
        await websocket.close(code=1008)
        return

    await websocket.accept()
    try:
        await _stream_review(call_id, websocket)
        if websocket.client_state is WebSocketState.CONNECTED:
            await websocket.close()
    except WebSocketDisconnect:
        logger.info("A viewer of call %s disconnected", call_id)


async def _stream_review(call_id: str, websocket: WebSocket) -> None:
    try:
        since_seq = max(0, int(websocket.query_params.get("since_seq", "0")))
    except ValueError:
        await websocket.send_json({"type": "error", "message": "Invalid review cursor"})
        return
    try:
        call_uuid = uuid.UUID(call_id)
    except ValueError:
        await websocket.send_json({"type": "error", "message": "Unknown call_id"})
        return

    call_id = str(call_uuid)
    state = await asyncio.to_thread(_saved_state, call_uuid)
    if not state:
        await websocket.send_json({"type": "error", "message": "Unknown call_id"})
        return

    if state["status"] == "queued":
        if await asyncio.to_thread(find_recording, call_uuid) is None:
            await websocket.send_json({"type": "error", "message": "Audio file not found"})
            return
        if await asyncio.to_thread(websocket.app.state.jobs.submit, call_uuid):
            since_seq = 0
    elif state["status"] == "completed" or not await asyncio.to_thread(
        redis_state.lease_is_held, call_id
    ):
        if state["status"] != "completed":
            # The job may have finished between the two reads. It saves its state first.
            state = await asyncio.to_thread(_saved_state, call_uuid)
        for event in existing_review_events(state):
            await websocket.send_json(event)
        return

    # Watch for a disconnect too. Otherwise a closed tab is only noticed on the
    # next send, which can be minutes away while a stage runs.
    async with anyio.create_task_group() as viewer:

        async def stop_when_gone() -> None:
            await _wait_for_disconnect(websocket)
            viewer.cancel_scope.cancel()

        viewer.start_soon(stop_when_gone)
        with contextlib.suppress(WebSocketDisconnect):
            await _follow_events(websocket, call_id, since_seq)
        viewer.cancel_scope.cancel()


@app.post("/calls/{call_id}/retry", response_model=UploadResponse, dependencies=[Depends(require_key)])
def retry_call(call_id: uuid.UUID, db: Session = Depends(get_db)) -> UploadResponse:
    """Queue a failed or interrupted call again. The next stream connection starts it."""
    call = db.get(Call, call_id)
    if call is None:
        raise HTTPException(status_code=404, detail="Call not found")
    if call.status == "completed":
        raise HTTPException(status_code=409, detail="This call is already processed")
    if redis_state.lease_is_held(str(call_id)):
        raise HTTPException(status_code=409, detail="This call is being processed")
    if find_recording(call_id) is None:
        raise HTTPException(status_code=410, detail="The recording is no longer stored")
    call.status = "queued"
    db.commit()
    redis_state.reset_session(str(call_id))
    return UploadResponse(call_id=call_id, status="queued")


@app.delete("/calls/{call_id}", status_code=204, dependencies=[Depends(require_key)])
def delete_call(call_id: uuid.UUID, db: Session = Depends(get_db)) -> None:
    """Erase a call everywhere: database, audio, search index and cached events."""
    call = db.get(Call, call_id)
    if call is None:
        raise HTTPException(status_code=404, detail="Call not found")
    if redis_state.lease_is_held(str(call_id)):
        raise HTTPException(status_code=409, detail="This call is being processed")
    # Files first. If one cannot be removed the row stays, so the delete can be repeated.
    while recording := find_recording(call_id):
        recording.unlink()
    delete_index(str(call_id))
    redis_state.reset_session(str(call_id))
    db.delete(call)
    db.commit()


@app.post("/calls/{call_id}/ticket", response_model=TicketResponse, dependencies=[Depends(require_key)])
def create_ticket(call_id: uuid.UUID) -> TicketResponse:
    """A short-lived credential for the stream and audio URLs of one call."""
    return TicketResponse(ticket=issue_ticket(str(call_id)), expires_in=settings.ticket_ttl_sec)


@app.get("/calls/{call_id}/audio")
def get_audio(call_id: uuid.UUID, ticket: str | None = None) -> FileResponse:
    """The recording, with HTTP Range support so players can seek."""
    if not ticket_is_valid(ticket, str(call_id)):
        raise HTTPException(status_code=401, detail="A valid ticket is required")
    path = find_recording(call_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Recording not found")
    return FileResponse(
        path,
        media_type=ALLOWED_SUFFIXES.get(path.suffix.lower(), "application/octet-stream"),
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@app.get("/calls/{call_id}/insights", dependencies=[Depends(require_key)])
def get_insights(call_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    insight = db.scalar(select(Insight).where(Insight.call_id == call_id))
    if not insight:
        raise HTTPException(status_code=404, detail="Insights not ready")
    score = dict(insight.call_score or {})
    details = {
        "summary": score.pop("summary", ""),
        "key_topics": score.pop("key_topics", []),
        "metrics": score.pop("metrics", {}),
        "analysis_source": score.pop("analysis_source", None),
        "diarization": score.pop("diarization", None),
    }
    return {
        "objections": insight.objections or [],
        "action_items": insight.action_items or [],
        "sentiment_timeline": insight.sentiment_timeline or [],
        "call_score": score,
        **details,
    }


@app.post("/calls/{call_id}/query", dependencies=[Depends(require_key)])
def query_call(call_id: uuid.UUID, req: QueryRequest, db: Session = Depends(get_db)) -> dict:
    segments = _load_segments(db, call_id)
    if not segments:
        raise HTTPException(status_code=404, detail="Transcript not found")
    # Embedding and the LLM call take seconds. Do not hold a pooled connection meanwhile.
    db.close()
    try:
        return query_transcript(str(call_id), req.question, segments)
    except LLMUnavailable as exc:
        logger.warning("Q&A is unavailable: %s", exc)
        raise HTTPException(
            status_code=503, detail="The language model is unavailable. Try again later."
        ) from exc


@app.get("/calls", response_model=list[CallOut], dependencies=[Depends(require_key)])
def list_calls(
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[Call]:
    """Past calls, newest first. ``q`` matches filenames and everything that was said."""
    query = select(Call).order_by(Call.created_at.desc(), Call.id)
    # PostgreSQL text cannot hold NUL, and rejects a query that contains one.
    if term := q.replace("\x00", "").strip():
        # Uncorrelated, so PostgreSQL searches the transcripts once, through the trigram index.
        said = Call.id.in_(
            select(Transcript.call_id).where(Transcript.text.icontains(term, autoescape=True))
        )
        query = query.where(said | Call.filename.icontains(term, autoescape=True))
    return list(db.scalars(query.limit(limit).offset(offset)))
