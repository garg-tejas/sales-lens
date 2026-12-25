"""Background processing of a call, independent of any WebSocket.

The socket that opens a queued call submits a job and then only follows the
event log in Redis. Closing the tab does not stop the job, and any number of
viewers can follow it from any API process.
"""

from __future__ import annotations

import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import delete, select

from app.config import settings
from app.db import SessionLocal
from app.models import Call, Insight, Transcript
from app.services import redis_state
from app.services.models import clear_gpu_cache
from app.services.orchestrator import analyze_call
from app.services.transcription import Transcription, transcribe_segments
from app.services.uploads import find_recording

logger = logging.getLogger("saleslens.jobs")

RETRY_MESSAGE = "Processing stopped before it finished. Retry to start it again."


class LeaseLost(RuntimeError):
    """Another worker may own the call now, so this one must stop writing."""


class ProcessingJob:
    def __init__(self, call_id: uuid.UUID) -> None:
        self.call_id = call_id
        self.key = str(call_id)
        self.token = uuid.uuid4().hex
        self._stopped = threading.Event()
        self._lease_lost = threading.Event()

    # -- lease --------------------------------------------------------------
    def claim(self) -> bool:
        if not redis_state.acquire_lease(self.key, self.token):
            return False
        threading.Thread(target=self._keep_lease, name=f"lease-{self.key}", daemon=True).start()
        return True

    def _keep_lease(self) -> None:
        while not self._stopped.wait(settings.job_lease_ttl_sec / 3):
            try:
                if not redis_state.renew_lease(self.key, self.token):
                    self._lease_lost.set()
                    return
            except Exception:
                logger.warning("Could not renew the lease for call %s", self.key, exc_info=True)

    def release(self) -> None:
        self._stopped.set()
        redis_state.release_lease(self.key, self.token)

    def _check_lease(self) -> None:
        if self._lease_lost.is_set():
            raise LeaseLost(self.key)

    # -- progress -----------------------------------------------------------
    def _publish(self, *events: dict) -> None:
        self._check_lease()
        redis_state.append_events(self.key, list(events))

    def _stage(self, stage: str, progress: int) -> None:
        self._publish(
            {"type": "status", "status": "processing", "stage": stage, "progress": progress}
        )

    def _on_segment(self, index: int, segment: dict, duration: float) -> None:
        """Publish words as soon as Whisper has decoded them, before speakers are known."""
        progress = 1 + int(59 * min(segment["end_time"] / duration, 1.0)) if duration else 1
        words = segment["words"] or [
            {
                "text": f" {word}",
                "start_time": segment["start_time"],
                "end_time": segment["end_time"],
            }
            for word in segment["text"].split()
        ]
        self._publish(
            *(
                {
                    "type": "transcript_word",
                    "segment_index": index,
                    "word": word["text"],
                    "start_time": word["start_time"],
                    "end_time": word["end_time"],
                    "progress": progress,
                }
                for word in words
            )
        )

    # -- work ---------------------------------------------------------------
    def run(self) -> None:
        try:
            self._process()
        except LeaseLost:
            logger.warning("Lost the lease for call %s, leaving it to its new owner", self.key)
        except Exception:
            logger.exception("Processing failed for call %s", self.key)
            self._record_failure()
        finally:
            try:
                self.release()
            except Exception:
                logger.warning("Could not release the lease for call %s", self.key, exc_info=True)
            clear_gpu_cache()

    def _process(self) -> None:
        recording = find_recording(self.call_id)
        if recording is None:
            raise FileNotFoundError(f"No recording is stored for call {self.key}")

        self._set_call_status("processing")
        self._stage("transcribing", 1)
        transcription = transcribe_segments(
            str(recording),
            on_segment=self._on_segment,
            on_diarization=lambda: self._stage("diarizing", 60),
        )
        self._save_transcript(transcription)

        total = len(transcription.segments)
        self._publish(
            *(
                {
                    "type": "transcript_segment",
                    "progress": 80 + int(10 * index / total),
                    "segment": segment,
                }
                for index, segment in enumerate(transcription.segments, start=1)
            )
        )

        self._stage("analyzing", 90)
        result = analyze_call(self.key, transcription.segments)
        self._save_insights(result, transcription)

        redis_state.set_state(
            self.key,
            {"status": "completed", "progress": 100, "segments": transcription.segments},
        )
        self._publish({"type": "completed", "progress": 100})

    def _set_call_status(self, status: str) -> None:
        self._check_lease()
        with SessionLocal.begin() as db:
            call = db.get(Call, self.call_id)
            if call is None:
                raise LookupError(f"Call {self.key} was deleted")
            call.status = status

    def _save_transcript(self, transcription: Transcription) -> None:
        """Replace the transcript in one transaction, so a retry never duplicates it."""
        self._check_lease()
        with SessionLocal.begin() as db:
            call = db.get(Call, self.call_id)
            if call is None:
                raise LookupError(f"Call {self.key} was deleted")
            call.language = transcription.language
            call.duration = transcription.duration
            db.execute(delete(Transcript).where(Transcript.call_id == self.call_id))
            db.add_all(
                Transcript(call_id=self.call_id, **segment) for segment in transcription.segments
            )

    def _save_insights(self, result: dict, transcription: Transcription) -> None:
        self._check_lease()
        with SessionLocal.begin() as db:
            call = db.get(Call, self.call_id)
            if call is None:
                raise LookupError(f"Call {self.key} was deleted")
            db.execute(delete(Insight).where(Insight.call_id == self.call_id))
            db.add(
                Insight(
                    call_id=self.call_id,
                    objections=result["objections"],
                    action_items=result["action_items"],
                    sentiment_timeline=result["sentiment_timeline"],
                    # The table has no columns for the rest, so it travels with the score.
                    call_score={
                        **result["call_score"],
                        "summary": result["summary"],
                        "key_topics": result["key_topics"],
                        "metrics": result["metrics"],
                        "analysis_source": result["analysis_source"],
                        "diarization": transcription.diarization,
                    },
                )
            )
            call.status = "completed"

    def _record_failure(self) -> None:
        try:
            # Record the status first: a viewer may retry as soon as it sees the event.
            self._set_call_status("failed")
            redis_state.set_state(self.key, {"status": "failed"})
            self._publish({"type": "error", "message": RETRY_MESSAGE, "retryable": True})
        except Exception:
            logger.warning("Could not record the failure of call %s", self.key, exc_info=True)


class JobRunner:
    """A small pool, so several uploads queue for the GPU instead of sharing it."""

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(settings.max_concurrent_jobs, thread_name_prefix="job")

    def submit(self, call_id: uuid.UUID) -> bool:
        """Start processing unless a worker already owns or finished the call."""
        job = ProcessingJob(call_id)
        if not job.claim():
            return False
        try:
            # Another worker may have finished between the caller's check and this claim.
            with SessionLocal() as db:
                if db.scalar(select(Call.status).where(Call.id == call_id)) != "queued":
                    job.release()
                    return False
            redis_state.reset_session(job.key)
            redis_state.set_state(job.key, {"status": "processing", "progress": 1})
            redis_state.append_events(
                job.key, [{"type": "status", "status": "queued", "stage": "queued", "progress": 0}]
            )
            self._pool.submit(job.run)
        except BaseException:
            job.release()
            raise
        return True

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
