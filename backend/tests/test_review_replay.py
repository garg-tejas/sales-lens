"""Saved-transcript fixtures only; no provider, speech, Redis or database imports."""
import copy
import ast
import asyncio
from pathlib import Path
import unittest

from app.services.review_replay import existing_review_events


class FakeSocket:
    def __init__(self, cursor="0"):
        self.query_params = {"since_seq": cursor}
        self.events = []
        self.closed = False

    async def accept(self):
        pass

    async def send_json(self, event):
        self.events.append(copy.deepcopy(event))

    async def close(self):
        self.closed = True


def saved_review_handler(state):
    """Execute the actual handler with inert I/O; never import application ML modules."""
    source = Path(__file__).parents[1] / "app/main.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    handler = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "stream_call")
    handler.decorator_list = []
    handler.returns = None
    for argument in handler.args.args:
        argument.annotation = None

    def no_processing(*_args, **_kwargs):
        raise AssertionError("Review must not enter processing, file lookup, Redis replay, or database initialization")

    namespace = {"get_state": lambda _id: state, "get_events_since": no_processing,
                 "Path": no_processing, "transcribe_segments": no_processing,
                 "SessionLocal": no_processing, "CallProcessingGraph": no_processing}
    exec(compile(ast.Module(body=[handler], type_ignores=[]), str(source), "exec"), namespace)
    return namespace["stream_call"]


class ReviewReplayTests(unittest.TestCase):
    def setUp(self):
        self.segment = {"speaker": "Customer", "text": "Please send the pricing.", "start_time": 5.5, "end_time": 9}

    def test_completed_review_returns_authoritative_snapshot_and_terminal_event(self):
        events = existing_review_events({"status": "completed", "segments": [self.segment]})
        self.assertEqual([event["type"] for event in events], ["transcript_snapshot", "completed"])
        self.assertEqual(events[0]["segments"], [self.segment])
        self.assertEqual(events[1]["progress"], 100)
        self.assertTrue(events[0]["replayed"])

    def test_snapshot_does_not_alias_mutable_cache_records_or_leak_extra_fields(self):
        source = {**self.segment, "internal_trace": "not review evidence"}
        events = existing_review_events({"status": "completed", "segments": [source]})
        source["text"] = "changed later"
        self.assertEqual(events[0]["segments"], [self.segment])

    def test_empty_completed_transcript_is_distinct_from_missing_cache(self):
        self.assertEqual(existing_review_events({"status": "completed", "segments": []})[0]["segments"], [])
        self.assertEqual(existing_review_events({"status": "completed"})[0]["type"], "error")

    def test_only_queued_uploads_are_eligible_to_start_processing(self):
        self.assertIsNone(existing_review_events({"status": "queued"}))
        for status in ["processing", "failed", "interrupted", None]:
            with self.subTest(status=status):
                events = existing_review_events({"status": status})
                self.assertEqual(events[0]["type"], "error")
                self.assertNotIn("transcript_snapshot", [event["type"] for event in events])

    def test_invalid_intervals_fail_closed_without_requesting_analysis(self):
        for field, value in [("start_time", -1), ("start_time", True), ("start_time", float("nan")), ("end_time", float("inf")), ("end_time", 1), ("end_time", "9")]:
            with self.subTest(field=field, value=value):
                segment = {**self.segment, field: value}
                self.assertEqual(existing_review_events({"status": "completed", "segments": [segment]})[0]["type"], "error")

    def test_malformed_segment_records_fail_closed(self):
        for segment in [None, "text", {}, {**self.segment, "text": None}, {**self.segment, "speaker": []}]:
            self.assertEqual(existing_review_events({"status": "completed", "segments": [segment]})[0]["type"], "error")

    def test_inputs_are_not_modified(self):
        state = {"status": "completed", "segments": [self.segment]}
        before = copy.deepcopy(state)
        existing_review_events(state)
        self.assertEqual(state, before)

    def test_actual_handler_replays_completed_review_for_fresh_or_old_client_cursor(self):
        handler = saved_review_handler({"status": "completed", "segments": [self.segment]})
        for cursor in ["0", "52"]:
            socket = FakeSocket(cursor)
            asyncio.run(handler("synthetic-call", socket))
            self.assertEqual([event["type"] for event in socket.events], ["transcript_snapshot", "completed"])
            self.assertTrue(socket.closed)

    def test_actual_handler_does_not_restart_recorded_processing_attempt(self):
        socket = FakeSocket()
        asyncio.run(saved_review_handler({"status": "processing"})("synthetic-call", socket))
        self.assertEqual(socket.events[0]["type"], "error")
        self.assertTrue(socket.closed)

    def test_actual_handler_rejects_invalid_cursor_before_reading_or_processing(self):
        socket = FakeSocket("not-a-cursor")
        asyncio.run(saved_review_handler({"status": "queued"})("synthetic-call", socket))
        self.assertEqual(socket.events[0]["message"], "Invalid review cursor")
        self.assertTrue(socket.closed)


if __name__ == "__main__":
    unittest.main()
