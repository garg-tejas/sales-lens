"""Deterministic coaching metrics computed from speaker-labelled segments."""

from __future__ import annotations

HEATMAP_BINS = 10


def _monologues(segments: list[dict]) -> list[tuple[str, float]]:
    """Merge consecutive segments of one speaker into (speaker, seconds)."""
    runs: list[list] = []
    for segment in segments:
        if runs and runs[-1][0] == segment["speaker"]:
            runs[-1][2] = max(runs[-1][2], segment["end_time"])
        else:
            runs.append([segment["speaker"], segment["start_time"], segment["end_time"]])
    return [(speaker, end - start) for speaker, start, end in runs]


def conversation_metrics(segments: list[dict], objections: list[dict]) -> dict:
    """Talk time, pace, questions, longest monologue and where objections cluster."""
    if not segments:
        return {}

    monologues = _monologues(segments)
    speakers: dict[str, dict] = {}
    for segment in segments:
        stats = speakers.setdefault(segment["speaker"], {"seconds": 0.0, "words": 0, "questions": 0})
        stats["seconds"] += segment["end_time"] - segment["start_time"]
        stats["words"] += len(segment["text"].split())
        stats["questions"] += segment["text"].count("?")

    spoken = sum(stats["seconds"] for stats in speakers.values())
    for name, stats in speakers.items():
        minutes = stats["seconds"] / 60
        stats["talk_share"] = round(stats["seconds"] / spoken, 3) if spoken else 0.0
        stats["words_per_minute"] = round(stats["words"] / minutes) if minutes else 0
        stats["longest_monologue_sec"] = round(max(d for who, d in monologues if who == name), 1)
        stats["seconds"] = round(stats["seconds"], 1)

    end = max(segment["end_time"] for segment in segments)
    heatmap = [0] * HEATMAP_BINS
    for objection in objections:
        timestamp = objection.get("timestamp")
        if timestamp is not None and end > 0:
            heatmap[min(int(timestamp / end * HEATMAP_BINS), HEATMAP_BINS - 1)] += 1

    return {
        "speakers": speakers,
        "speaker_turns": len(monologues),
        "objection_heatmap": heatmap,
    }
