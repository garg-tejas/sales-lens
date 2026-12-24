"""The evaluation scripts, on committed data and small examples."""

import json

from eval import diarization_significance, insights_eval, retrieval_eval


def test_keyword_rules_do_not_regress_on_the_labelled_calls():
    calls = json.loads(insights_eval.DATA.read_text(encoding="utf-8"))["calls"]
    report = insights_eval.evaluate(calls, "rules")
    assert report["objection"]["precision"] == 1.0
    assert report["objection"]["recall"] >= 0.5
    assert report["action_item"]["f1"] == 1.0


def test_significance_uses_paired_clips():
    rows = [
        {"model_id": "a", "clip_index": 0, "der": 0.1}, {"model_id": "b", "clip_index": 0, "der": 0.3},
        {"model_id": "a", "clip_index": 1, "error": "x"}, {"model_id": "b", "clip_index": 1, "der": 0.9},
    ]
    assert diarization_significance.paired_differences(rows, "a", "b", "der") == [0.3 - 0.1]
    low, high = diarization_significance.bootstrap_interval([0.1, 0.2, 0.3], rounds=1000)
    assert 0.1 <= low < 0.2 < high <= 0.3


def test_retrieval_scores():
    turns = [{0, 1}, {2}, {5, 6}]
    hit, mrr, precision, recall = retrieval_eval.score([0, 2, 1], turns, gold={5, 7}, k=2)
    assert (hit, mrr, precision, recall) == (1.0, 0.5, 0.5, 0.5)
    assert retrieval_eval.score([0, 1], turns, gold={5}, k=2) == [0.0, 0.0, 0.0, 0.0]


def test_meeting_turns_become_whisper_sized_segments():
    meeting = {"meeting_transcripts": [{"speaker": "A", "content": "{vocalsound} " + "Some words here . " * 40}]}
    segments = retrieval_eval.to_segments(meeting, with_speakers=True)
    assert len(segments) > 1
    assert all(len(s["text"]) <= retrieval_eval.SEGMENT_CHARS and "{" not in s["text"] for s in segments)
