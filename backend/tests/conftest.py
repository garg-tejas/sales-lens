"""Offline fixtures: SQLite and an in-process Redis, or real servers when configured.

CI sets TEST_DATABASE_URL and TEST_REDIS_URL, so the same tests also run against
PostgreSQL (through the Alembic migrations) and Redis. Speech, embedding and LLM
models are always stubbed.
"""

import os
import tempfile

_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
_REDIS_URL = os.environ.get("TEST_REDIS_URL")

# Settings are read at import time, so the environment must be ready first.
os.environ.update(
    DATABASE_URL=_DATABASE_URL or f"sqlite:///{tempfile.mkdtemp()}/test.db",
    REDIS_URL=_REDIS_URL or "redis://localhost:6379/0",
    HF_TOKEN="",
    API_KEY="",
    APP_ENV="test",
    PRELOAD_MODELS="false",
    STREAM_POLL_SEC="0.01",
)

import hashlib

import fakeredis
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import db as app_db
from app.config import settings
from app.main import app
from app.services import jobs, rag, redis_state
from app.services.transcription import Transcription

WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + bytes(64)

SEGMENTS = [
    {"speaker": "Agent", "text": "Thanks for joining, how is the rollout going?", "start_time": 0.0, "end_time": 4.0},
    {"speaker": "Customer", "text": "Honestly the price is too much for our budget.", "start_time": 4.5, "end_time": 9.0},
    {"speaker": "Agent", "text": "I will send a revised quote by Friday.", "start_time": 9.5, "end_time": 13.0},
]


class HashEmbedder:
    """Bag-of-words vectors: deterministic, offline, and similar for shared words."""

    def __init__(self):
        self.calls = 0

    def encode(self, texts, **_):
        self.calls += 1
        out = np.zeros((len(texts), 64), dtype="float32")
        for row, text in enumerate(texts):
            for word in text.lower().split():
                out[row, int(hashlib.md5(word.encode()).hexdigest(), 16) % 64] += 1
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


def fake_transcribe(_path, on_segment=None, on_diarization=None):
    for index, segment in enumerate(SEGMENTS):
        if on_segment:
            on_segment(index, {**segment, "speaker": "Speaker", "words": []}, 13.0)
    if on_diarization:
        on_diarization()
    return Transcription([dict(s) for s in SEGMENTS], "en", 13.0, "pyannote")


@pytest.fixture(scope="session", autouse=True)
def _schema():
    if _DATABASE_URL:
        from alembic import command
        from alembic.config import Config

        command.upgrade(Config("alembic.ini"), "head")
    else:
        app_db.Base.metadata.create_all(app_db.engine)
    yield


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    if not _REDIS_URL:
        monkeypatch.setattr(redis_state, "redis_client", fakeredis.FakeRedis(decode_responses=True))
    redis_state.redis_client.flushdb()
    with app_db.engine.begin() as connection:
        for table in reversed(app_db.Base.metadata.sorted_tables):
            connection.execute(table.delete())
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "index_dir", str(tmp_path / "indexes"))


@pytest.fixture
def embedder(monkeypatch):
    fake = HashEmbedder()
    monkeypatch.setattr(rag, "get_embedder", lambda: fake)
    return fake


@pytest.fixture
def client(monkeypatch, embedder):
    monkeypatch.setattr(jobs, "transcribe_segments", fake_transcribe)
    monkeypatch.setattr(jobs, "clear_gpu_cache", lambda: None)
    with TestClient(app) as test_client:
        yield test_client
    # Let running jobs finish against this test's Redis and database.
    app.state.jobs._pool.shutdown(wait=True)


@pytest.fixture
def upload(client):
    def _upload(name="call.wav", content=WAV):
        response = client.post("/calls/upload", files={"file": (name, content)})
        assert response.status_code == 200, response.text
        return response.json()["call_id"]

    return _upload


@pytest.fixture
def watch(client):
    """Read one stream to its last event."""

    def _watch(call_id, query=""):
        events = []
        with client.websocket_connect(f"/calls/{call_id}/stream{query}") as socket:
            while not events or events[-1]["type"] not in ("completed", "error"):
                events.append(socket.receive_json())
        return events

    return _watch
