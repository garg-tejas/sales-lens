from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.config import settings
from app.services.intelligence import identify_roles
from app.services.models import get_diarization, get_whisper

logger = logging.getLogger("saleslens.transcription")

SAMPLE_RATE = 16_000


@dataclass
class Transcription:
    segments: list[dict]
    language: str
    duration: float
    # "pyannote" when speakers were separated and named, "roles_unknown" when they
    # were only separated, otherwise why they were not.
    diarization: str


def _merge_turns(
    turns: list[tuple[float, float, str]],
    gap: float,
) -> list[tuple[float, float, str]]:
    turns.sort(key=lambda t: t[0])
    merged = [turns[0]]

    for start, end, label in turns[1:]:
        prev_start, prev_end, prev_label = merged[-1]
        if label == prev_label and (start - prev_end) <= gap:
            merged[-1] = (prev_start, max(prev_end, end), prev_label)
        else:
            merged.append((start, end, label))

    return merged


def _normalize_speaker_bounds() -> tuple[int, int]:
    min_speakers = max(1, int(settings.diarization_min_speakers))
    max_speakers = max(min_speakers, int(settings.diarization_max_speakers))
    return min_speakers, max_speakers


def _collect_turns(diarization: Any) -> list[tuple[float, float, str]]:
    """Read speaker turns from any pyannote output.

    A DiarizeOutput holds several annotations. The "exclusive" one has one speaker
    at a time, which is what word alignment needs. A pipeline configured with
    legacy=True returns the annotation itself.
    """
    annotation = getattr(diarization, "exclusive_speaker_diarization", diarization)
    turns = []
    for turn, _, speaker in annotation.itertracks(yield_label=True):
        turns.append((float(turn.start), float(turn.end), str(speaker)))
    return turns


def _overlap_duration(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def _nearest_label(
    start: float, end: float, turns: list[tuple[float, float, str]]
) -> str:
    midpoint = (start + end) / 2.0
    best_label = turns[0][2]
    best_distance = float("inf")
    for t_start, t_end, label in turns:
        if t_start <= midpoint <= t_end:
            return label
        distance = min(abs(midpoint - t_start), abs(midpoint - t_end))
        if distance < best_distance:
            best_distance = distance
            best_label = label
    return best_label


def _assign_label_for_span(
    start: float,
    end: float,
    turns: list[tuple[float, float, str]],
    min_overlap_ratio: float,
) -> str:
    duration = max(0.001, end - start)
    best_label = None
    best_overlap = 0.0
    for t_start, t_end, label in turns:
        ov = _overlap_duration(start, end, t_start, t_end)
        if ov > best_overlap:
            best_overlap = ov
            best_label = label

    if best_label is not None and best_overlap / duration >= min_overlap_ratio:
        return best_label
    return _nearest_label(start, end, turns)


def _speakerize_with_words(
    segment: dict,
    turns: list[tuple[float, float, str]],
) -> list[dict]:
    """Split a segment wherever the speaker changes between two words."""
    chunks: list[dict] = []
    for word in segment["words"]:
        start, end = word["start_time"], word["end_time"]
        label = _assign_label_for_span(start, end, turns, min_overlap_ratio=0.0)
        if chunks and chunks[-1]["speaker"] == label:
            chunks[-1]["text"] += word["text"]
            chunks[-1]["end_time"] = end
        else:
            chunks.append(
                {"speaker": label, "text": word["text"], "start_time": start, "end_time": end}
            )
    for chunk in chunks:
        chunk["text"] = chunk["text"].strip()
    return [chunk for chunk in chunks if chunk["text"]]


def _name_speakers(segments: list[dict]) -> str:
    """Replace pyannote's labels in place and return the diarization status.

    Without identified roles the speakers are numbered. Guessing would hide a
    customer's objections, because the keyword rules skip the agent.
    """
    names = identify_roles(segments)
    status = "pyannote" if names else "roles_unknown"
    if not names:
        labels = sorted({seg["speaker"] for seg in segments})
        names = {label: f"Speaker {number}" for number, label in enumerate(labels, start=1)}
    for seg in segments:
        seg["speaker"] = names.get(seg["speaker"], seg["speaker"])
    return status


def _emit_diarization_metrics(
    segments: list[dict], turns: list[tuple[float, float, str]]
) -> None:
    if not settings.diarization_debug_metrics:
        return

    speakers = sorted(set(label for _, _, label in turns))
    switches = 0
    prev = None
    for s in segments:
        curr = s.get("speaker")
        if prev is not None and curr != prev:
            switches += 1
        prev = curr

    total = max(1, len(segments))
    logger.info(
        "Diarization metrics: speakers=%d segments=%d switch_rate=%.3f",
        len(speakers),
        len(segments),
        switches / total,
    )


def apply_diarization(audio: Any, segments: list[dict]) -> tuple[list[dict], str]:
    """Label segments by speaker. Returns the segments and the diarization status."""
    if not segments:
        return segments, "no_speech"
    pipeline = get_diarization()
    if pipeline is None:
        return segments, "unavailable"

    import torch

    min_speakers, max_speakers = _normalize_speaker_bounds()
    try:
        # Decoded samples skip pyannote's own file decoder and its codec requirements.
        diarization = pipeline(
            {"waveform": torch.from_numpy(audio).unsqueeze(0), "sample_rate": SAMPLE_RATE},
            min_speakers=min_speakers,
            max_speakers=max_speakers,
        )
        raw_turns = _collect_turns(diarization)
    except Exception:
        logger.exception("Diarization failed, keeping the transcript without speakers")
        return segments, "failed"
    if not raw_turns:
        return segments, "no_turns"

    turns = _merge_turns(raw_turns, gap=settings.diarization_merge_gap_sec)

    diarized_segments: list[dict] = []
    for seg in segments:
        if settings.diarization_enable_word_level and seg.get("words"):
            diarized_segments.extend(_speakerize_with_words(seg, turns))
            continue

        label = _assign_label_for_span(
            float(seg["start_time"]),
            float(seg["end_time"]),
            turns,
            min_overlap_ratio=settings.diarization_min_overlap_ratio,
        )
        diarized_segments.append(
            {
                "speaker": label,
                "text": seg["text"],
                "start_time": float(seg["start_time"]),
                "end_time": float(seg["end_time"]),
            }
        )

    status = _name_speakers(diarized_segments)
    _emit_diarization_metrics(diarized_segments, turns)
    return diarized_segments, status


def _segment_words(segment: Any) -> list[dict]:
    return [
        {
            "text": word.word,
            "start_time": float(word.start),
            "end_time": float(word.end),
        }
        for word in (getattr(segment, "words", None) or [])
        if (word.word or "").strip()
    ]


def transcribe_segments(
    audio_path: str,
    on_segment: Callable[[int, dict, float], None] | None = None,
    on_diarization: Callable[[], None] | None = None,
) -> Transcription:
    """Transcribe, then separate speakers.

    Whisper decodes lazily, so ``on_segment(index, segment, duration)`` fires
    while the rest of the recording is still being transcribed. Speakers are
    only known after the diarization pass.
    """
    from faster_whisper import decode_audio

    audio = decode_audio(audio_path, sampling_rate=SAMPLE_RATE)
    duration = len(audio) / SAMPLE_RATE

    raw_segments, info = get_whisper().transcribe(
        audio,
        vad_filter=settings.whisper_vad_filter,
        language=None,
        beam_size=settings.whisper_beam_size,
        initial_prompt=settings.whisper_initial_prompt,
        word_timestamps=settings.diarization_enable_word_level,
    )

    segments: list[dict] = []
    for raw in raw_segments:
        text = raw.text.strip()
        if not text:
            continue
        segment = {
            "speaker": "Speaker",
            "text": text,
            "start_time": float(raw.start),
            "end_time": float(raw.end),
            "words": _segment_words(raw),
        }
        segments.append(segment)
        if on_segment:
            on_segment(len(segments) - 1, segment, duration)

    if on_diarization:
        on_diarization()
    segments, diarization = apply_diarization(audio, segments)
    cleaned = [
        {
            "speaker": segment["speaker"],
            "text": segment["text"],
            "start_time": max(0.0, segment["start_time"]),
            "end_time": max(0.0, segment["start_time"], segment["end_time"]),
        }
        for segment in sorted(segments, key=lambda item: item["start_time"])
    ]
    return Transcription(
        segments=cleaned,
        language=getattr(info, "language", None) or "auto",
        duration=duration,
        diarization=diarization,
    )
