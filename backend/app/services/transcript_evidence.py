"""Pure transcript chunking/source checks; no embedding, speech, or LLM imports."""
import json
import math


def chunk_segments(segments, max_len=1200):
    if not isinstance(max_len, int) or isinstance(max_len, bool) or max_len <= 0:
        raise ValueError("Chunk size must be a positive integer")
    chunks, buffer = [], []
    buffer_length, start, end = 0, 0.0, 0.0
    previous_start = -1.0
    for segment in segments:
        text = segment.get("text")
        left, right = segment.get("start_time"), segment.get("end_time")
        if not isinstance(text, str):
            raise ValueError("Transcript text must be a string")
        if any(not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) for value in (left, right)) or not 0 <= left <= right or left < previous_start:
            raise ValueError("Transcript timestamps must be finite, nonnegative, and ordered")
        previous_start = left
        if not text.strip():
            continue
        separator = 1 if buffer else 0
        if buffer and buffer_length + separator + len(text) > max_len:
            chunks.append({"text": " ".join(buffer), "start_time": start, "end_time": end})
            buffer, buffer_length = [], 0
        if not buffer:
            start, end = left, right
        buffer.append(text)
        buffer_length += len(text) + (1 if len(buffer) > 1 else 0)
        end = max(end, right)
    if buffer:
        chunks.append({"text": " ".join(buffer), "start_time": start, "end_time": end})
    return chunks


def parse_answer_evidence(raw, selected):
    """Validate quote occurrence, not entailment or truth of the answer."""
    value = raw.strip()
    if value.startswith("```json\n") and value.endswith("\n```"):
        value = value[8:-4]
    try:
        payload = json.loads(value)
    except (ValueError, TypeError):
        return {"answer": raw, "citations": [], "grounding_status": "unverified_format", "rejected_citations": 0}
    if not isinstance(payload, dict) or not isinstance(payload.get("answer"), str) or not payload["answer"].strip() or not isinstance(payload.get("citations"), list):
        return {"answer": "The model did not return a usable structured answer. Please try again.", "citations": [], "grounding_status": "unverified_format", "rejected_citations": 0}
    available = {chunk["chunk_id"]: chunk for chunk in selected}
    citations, seen = [], set()
    rejected = 0
    for citation in payload["citations"]:
        if not isinstance(citation, dict) or not isinstance(citation.get("chunk_id"), str) or not isinstance(citation.get("quote"), str):
            rejected += 1
            continue
        chunk = available.get(citation["chunk_id"])
        quote = citation["quote"].strip()
        if chunk is None or not 12 <= len(quote) <= 1200 or quote not in chunk["text"]:
            rejected += 1
            continue
        key = (chunk["chunk_id"], quote)
        if key in seen:
            continue
        seen.add(key)
        citations.append({
            "chunk_id": chunk["chunk_id"], "quote": quote,
            "start_time": chunk["start_time"], "end_time": chunk["end_time"],
        })
    return {
        "answer": payload["answer"].strip(), "citations": citations,
        "grounding_status": "source_matched" if citations else "no_matched_sources",
        "rejected_citations": rejected,
    }
