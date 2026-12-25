"""Jobs and streaming: viewers, retries, leases and replay."""

import threading
import time
import uuid

import pytest

from app import main
from app.config import settings
from app.db import SessionLocal
from app.models import Call
from app.services import jobs, redis_state
from app.services.jobs import LeaseLost, ProcessingJob
from tests.conftest import SEGMENTS, fake_transcribe


def wait_until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def call_status(call_id):
    with SessionLocal() as db:
        return db.get(Call, uuid.UUID(call_id)).status


def final_segments(events):
    return [e["segment"] for e in events if e["type"] == "transcript_segment"]


@pytest.fixture
def held_job(monkeypatch):
    """A transcription that waits, so tests can act while a job is running."""
    release, runs = threading.Event(), []

    def transcribe(path, on_segment=None, on_diarization=None):
        runs.append(path)
        on_segment(0, {**SEGMENTS[0], "words": []}, 13.0)
        assert release.wait(5)
        return fake_transcribe(path)

    monkeypatch.setattr(jobs, "transcribe_segments", transcribe)
    yield release, runs
    release.set()


def test_stream_sends_words_then_speakers_then_completion(client, upload, watch):
    call_id = upload()
    events = watch(call_id)

    words = [e for e in events if e["type"] == "transcript_word"]
    assert "".join(w["word"] for w in words if w["segment_index"] == 0).strip() == SEGMENTS[0]["text"]
    assert events.index(words[-1]) < next(i for i, e in enumerate(events) if e["type"] == "transcript_segment")
    assert final_segments(events) == SEGMENTS
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    progress = [e["progress"] for e in events]
    assert progress == sorted(progress) and progress[-1] == 100
    assert call_status(call_id) == "completed"

    insights = client.get(f"/calls/{call_id}/insights").json()
    assert [o["speaker"] for o in insights["objections"]] == ["Customer"]
    assert insights["analysis_source"] == "rules"
    assert insights["diarization"] == "pyannote"
    assert insights["metrics"]["speaker_turns"] == 3


def test_job_survives_a_viewer_that_leaves(client, upload, watch, held_job):
    release, runs = held_job
    call_id = upload()
    with client.websocket_connect(f"/calls/{call_id}/stream") as socket:
        assert socket.receive_json()["status"] == "queued"
    release.set()
    wait_until(lambda: call_status(call_id) == "completed")
    wait_until(lambda: not redis_state.lease_is_held(call_id))
    assert watch(call_id)[0]["segments"] == SEGMENTS
    assert len(runs) == 1


def test_two_viewers_share_one_job(client, upload, held_job):
    release, runs = held_job
    call_id = upload()
    path = f"/calls/{call_id}/stream"
    with client.websocket_connect(path) as first, client.websocket_connect(path) as second:
        release.set()
        seen = []
        for socket in (first, second):
            events = [socket.receive_json()]
            while events[-1]["type"] != "completed":
                events.append(socket.receive_json())
            seen.append(events)
    assert seen[0] == seen[1]
    assert len(runs) == 1


def test_reconnecting_viewer_resumes_after_its_cursor(client, upload, held_job):
    release, _ = held_job
    call_id = upload()
    path = f"/calls/{call_id}/stream"
    with client.websocket_connect(path) as socket:
        seen = [socket.receive_json() for _ in range(3)]
    with client.websocket_connect(f"{path}?since_seq={seen[-1]['seq']}") as socket:
        release.set()
        assert socket.receive_json()["seq"] == 4


def test_failure_is_reported_and_can_be_retried(client, upload, watch, monkeypatch):
    call_id = upload()
    monkeypatch.setattr(jobs, "transcribe_segments", lambda *a, **k: 1 / 0)
    event = watch(call_id)[-1]
    assert event["type"] == "error" and event["retryable"]
    assert "division" not in event["message"]
    wait_until(lambda: not redis_state.lease_is_held(call_id))
    assert call_status(call_id) == "failed"
    # Looking at a failed call again must not restart it.
    assert watch(call_id)[-1]["retryable"]

    monkeypatch.setattr(jobs, "transcribe_segments", fake_transcribe)
    assert client.post(f"/calls/{call_id}/retry").status_code == 200
    assert final_segments(watch(call_id)) == SEGMENTS
    wait_until(lambda: not redis_state.lease_is_held(call_id))
    assert client.post(f"/calls/{call_id}/retry").status_code == 409


def test_retry_after_a_late_failure_does_not_duplicate_the_transcript(client, upload, watch, monkeypatch):
    call_id = upload()
    with monkeypatch.context() as patch:
        patch.setattr(jobs, "CallProcessingGraph", lambda **_: 1 / 0)
        assert watch(call_id)[-1]["type"] == "error"
    wait_until(lambda: not redis_state.lease_is_held(call_id))
    client.post(f"/calls/{call_id}/retry")
    watch(call_id)
    redis_state.redis_client.flushdb()
    assert watch(call_id)[0]["segments"] == SEGMENTS


def test_a_dead_worker_is_reported_instead_of_hanging(client, upload, watch):
    call_id = upload()
    with SessionLocal.begin() as db:
        db.get(Call, uuid.UUID(call_id)).status = "processing"
    redis_state.set_state(call_id, {"status": "processing"})
    assert watch(call_id)[-1]["retryable"]
    assert client.post(f"/calls/{call_id}/retry").status_code == 200


def test_a_job_that_finishes_while_a_viewer_connects_is_not_an_error(client, upload, watch, monkeypatch):
    call_id = upload()
    watch(call_id)
    wait_until(lambda: not redis_state.lease_is_held(call_id))
    saved_state, stale = main._saved_state, [{"status": "processing"}]
    monkeypatch.setattr(main, "_saved_state", lambda call: stale.pop() if stale else saved_state(call))
    assert [e["type"] for e in watch(call_id)] == ["transcript_snapshot", "completed"]


def test_review_outlives_the_redis_cache(client, upload, watch):
    call_id = upload()
    watch(call_id)
    redis_state.redis_client.flushdb()
    events = watch(call_id)
    assert [e["type"] for e in events] == ["transcript_snapshot", "completed"]
    assert events[0]["segments"] == SEGMENTS


def test_running_calls_cannot_be_retried_or_deleted(client, upload, held_job):
    call_id = upload()
    with client.websocket_connect(f"/calls/{call_id}/stream") as socket:
        socket.receive_json()
        assert client.post(f"/calls/{call_id}/retry").status_code == 409
        assert client.delete(f"/calls/{call_id}").status_code == 409


def test_unknown_and_malformed_streams_are_refused(client, upload, watch):
    for bad in (str(uuid.uuid4()), "not-a-uuid"):
        assert watch(bad)[-1]["message"] == "Unknown call_id"
    assert watch(upload(), "?since_seq=x")[-1]["message"] == "Invalid review cursor"


# --- lease -----------------------------------------------------------------


def test_lease_has_one_owner_and_ignores_stale_tokens():
    assert redis_state.acquire_lease("c", "old")
    assert not redis_state.acquire_lease("c", "new")
    redis_state.redis_client.delete(redis_state.lease_key("c"))  # expiry
    assert redis_state.acquire_lease("c", "new")
    assert not redis_state.renew_lease("c", "old")
    redis_state.release_lease("c", "old")
    assert redis_state.lease_is_held("c")
    assert redis_state.renew_lease("c", "new")


def test_worker_that_lost_its_lease_stops_writing(client, upload, monkeypatch):
    monkeypatch.setattr(settings, "job_lease_ttl_sec", 0.03)
    monkeypatch.setattr(redis_state, "acquire_lease", lambda *_: True)
    monkeypatch.setattr(redis_state, "renew_lease", lambda *_: False)
    call_id = upload()
    job = ProcessingJob(uuid.UUID(call_id))
    assert job.claim()
    wait_until(job._lease_lost.is_set)
    with pytest.raises(LeaseLost):
        job._stage("analyzing", 90)
    job.run()
    assert call_status(call_id) == "queued"
    assert redis_state.get_events_since(call_id, 0) == []
