"""Offline fixtures; never import speech, embedding, or application runtimes."""
import json
import unittest

from app.services.transcript_evidence import chunk_segments, parse_answer_evidence


class TranscriptEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.chunks = [{"chunk_id": "chunk-0", "text": "The customer asked about monthly pricing.", "start_time": 5, "end_time": 12}]

    def response(self, citations):
        return json.dumps({"answer": "The customer asked about pricing.", "citations": citations})

    def test_timestamps_end_at_real_segment_not_next_segment_gap(self):
        chunks = chunk_segments([
            {"text": "first text", "start_time": 0, "end_time": 2},
            {"text": "second text", "start_time": 30, "end_time": 34},
        ], max_len=12)
        self.assertEqual(chunks[0]["end_time"], 2)
        self.assertEqual(chunks[1]["start_time"], 30)

    def test_overlapping_segments_keep_latest_actual_end(self):
        chunks = chunk_segments([{"text": "long segment", "start_time": 0, "end_time": 10}, {"text": "overlap", "start_time": 2, "end_time": 3}])
        self.assertEqual(chunks[0]["end_time"], 10)

    def test_chunk_budget_counts_separating_spaces(self):
        self.assertEqual(len(chunk_segments([{"text": "first", "start_time": 0, "end_time": 1}, {"text": "second", "start_time": 1, "end_time": 2}], 11)), 2)

    def test_citations_take_times_from_source_not_model(self):
        report = parse_answer_evidence(self.response([{"chunk_id": "chunk-0", "quote": "customer asked about monthly pricing", "start_time": 999}]), self.chunks)
        self.assertEqual(report["grounding_status"], "source_matched")
        self.assertEqual(report["citations"][0]["start_time"], 5)

    def test_unmatched_and_unknown_sources_are_not_attached(self):
        report = parse_answer_evidence(self.response([{"chunk_id": "chunk-0", "quote": "customer agreed to a yearly contract"}, {"chunk_id": "unknown", "quote": "The customer asked about monthly pricing."}]), self.chunks)
        self.assertEqual(report["citations"], [])
        self.assertEqual(report["rejected_citations"], 2)

    def test_duplicates_collapse_and_no_arbitrary_retrieval_citations_added(self):
        item = {"chunk_id": "chunk-0", "quote": "The customer asked about monthly pricing."}
        self.assertEqual(len(parse_answer_evidence(self.response([item, item]), self.chunks)["citations"]), 1)
        self.assertEqual(parse_answer_evidence(self.response([]), self.chunks)["citations"], [])

    def test_plain_text_and_malformed_json_remain_unverified(self):
        for raw in ("A plain answer.", "{}", "[]", '{"answer": "A", "citations": null}'):
            report = parse_answer_evidence(raw, self.chunks)
            self.assertEqual(report["grounding_status"], "unverified_format")
            self.assertEqual(report["citations"], [])

    def test_invalid_and_unordered_transcript_times_fail(self):
        for times in ((3, 2), (float("nan"), 4), (True, 4), (-1, 3)):
            with self.assertRaises(ValueError):
                chunk_segments([{"text": "test", "start_time": times[0], "end_time": times[1]}])


if __name__ == "__main__":
    unittest.main()
