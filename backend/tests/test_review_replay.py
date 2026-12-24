"""Saved-transcript fixtures only; no provider, speech, Redis or database imports."""
import copy
import unittest

from app.services.review_replay import existing_review_events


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


if __name__ == "__main__":
    unittest.main()
