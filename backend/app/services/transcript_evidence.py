"""Pure transcript chunking/source checks; no embedding, speech, or LLM imports."""
import math

from app.services.llm_json import parse_json_object


def _collapse(text):
    return " ".join(text.split())


def chunk_segments(segments, max_len=1200):
    """Group segments into chunks of at most ``max_len`` characters.

    Each speaker change starts a "Speaker: ..." line, so retrieval and the LLM can
    tell who said what. ``spans`` maps character ranges back to the segments, which
    lets a citation point at the seconds that were quoted, not the whole chunk.
    """
    if not isinstance(max_len, int) or isinstance(max_len, bool) or max_len <= 0:
        raise ValueError("Chunk size must be a positive integer")
    chunks, current = [], None
    previous_start = -1.0
    for segment in segments:
        text = segment.get("text")
        left, right = segment.get("start_time"), segment.get("end_time")
        if not isinstance(text, str):
            raise ValueError("Transcript text must be a string")
        if any(not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) for value in (left, right)) or not 0 <= left <= right or left < previous_start:
            raise ValueError("Transcript timestamps must be finite, nonnegative, and ordered")
        previous_start = left
        text = _collapse(text)
        if not text:
            continue
        speaker = segment.get("speaker") or ""
        for attempt in range(2):
            if current is None:
                current = {"text": "", "start_time": left, "end_time": right, "spans": []}
            new_speaker = speaker and (not current["spans"] or current["spans"][-1]["speaker"] != speaker)
            prefix = f"{speaker}: " if new_speaker else ""
            if current["spans"]:
                prefix = ("\n" if new_speaker else " ") + prefix
            if attempt or not current["spans"] or len(current["text"]) + len(prefix) + len(text) <= max_len:
                break
            chunks.append(current)
            current = None
        offset = len(current["text"]) + len(prefix)
        current["text"] += prefix + text
        current["end_time"] = max(current["end_time"], right)
        current["spans"].append({"start": offset, "end": offset + len(text), "speaker": speaker, "start_time": left, "end_time": right})
    if current:
        chunks.append(current)
    return chunks


def _locate(quote, chunk):
    """Seconds and speakers covered by a quote, or None if it is not in the chunk."""
    # Only line breaks between speakers differ from the collapsed quote, and both are one character.
    position = chunk["text"].replace("\n", " ").find(quote)
    if position < 0:
        return None
    covered = [span for span in chunk.get("spans", []) if span["start"] < position + len(quote) and span["end"] > position]
    if not covered:
        return {"start_time": chunk["start_time"], "end_time": chunk["end_time"], "speaker": None}
    speakers = list(dict.fromkeys(span["speaker"] for span in covered if span["speaker"]))
    return {
        "start_time": covered[0]["start_time"],
        "end_time": max(span["end_time"] for span in covered),
        "speaker": ", ".join(speakers) or None,
    }


def parse_answer_evidence(raw, selected):
    """Validate quote occurrence, not entailment or truth of the answer."""
    try:
        payload = parse_json_object(raw)
    except ValueError:
        return {"answer": raw, "citations": [], "grounding_status": "unverified_format", "rejected_citations": 0}
    if not isinstance(payload.get("answer"), str) or not payload["answer"].strip() or not isinstance(payload.get("citations"), list):
        return {"answer": "The model did not return a usable structured answer. Please try again.", "citations": [], "grounding_status": "unverified_format", "rejected_citations": 0}
    available = {chunk["chunk_id"]: chunk for chunk in selected}
    citations, seen = [], set()
    rejected = 0
    for citation in payload["citations"]:
        if not isinstance(citation, dict) or not isinstance(citation.get("chunk_id"), str) or not isinstance(citation.get("quote"), str):
            rejected += 1
            continue
        chunk = available.get(citation["chunk_id"])
        quote = _collapse(citation["quote"])
        source = _locate(quote, chunk) if chunk is not None and 12 <= len(quote) <= 1200 else None
        if source is None:
            rejected += 1
            continue
        key = (chunk["chunk_id"], quote)
        if key in seen:
            continue
        seen.add(key)
        citations.append({"chunk_id": chunk["chunk_id"], "quote": quote, **source})
    return {
        "answer": payload["answer"].strip(), "citations": citations,
        "grounding_status": "source_matched" if citations else "no_matched_sources",
        "rejected_citations": rejected,
    }
