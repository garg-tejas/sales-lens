"""Saved-review decisions without importing model, database or Redis runtimes."""
import math


def existing_review_events(state: dict) -> list[dict] | None:
    """Only a queued upload may start processing; other attempts never auto-restart.

    This is a review/replay policy. The lease in redis_state decides which worker
    owns a running attempt; this only covers attempts without a live worker.
    """
    status = state.get("status")
    if status == "queued":
        return None
    if status != "completed":
        return [{"type": "error", "message": "An existing processing attempt is recorded. No duplicate analysis was started. Return after completion; interrupted attempts need explicit recovery.", "retryable": True}]

    segments = state.get("segments")
    if not isinstance(segments, list):
        return [{"type": "error", "message": "The completed recording has no readable cached transcript. No new analysis was started."}]
    snapshot = []
    for segment in segments:
        if not isinstance(segment, dict) or not isinstance(segment.get("speaker"), str) or not isinstance(segment.get("text"), str):
            return [{"type": "error", "message": "The cached transcript is invalid. No new analysis was started."}]
        start, end = segment.get("start_time"), segment.get("end_time")
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in (start, end)) or not 0 <= start <= end:
            return [{"type": "error", "message": "The cached transcript intervals are invalid. No new analysis was started."}]
        snapshot.append({"speaker": segment["speaker"], "text": segment["text"], "start_time": start, "end_time": end})
    return [
        {"type": "transcript_snapshot", "segments": snapshot, "replayed": True},
        {"type": "completed", "progress": 100, "replayed": True},
    ]
