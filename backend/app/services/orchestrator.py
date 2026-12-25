from __future__ import annotations

import logging

from app.services.intelligence import run_intelligence
from app.services.rag import build_or_load_index, searchable_chunks

logger = logging.getLogger("saleslens.orchestrator")


def analyze_call(call_id: str, segments: list[dict]) -> dict:
    """Compute the insights, then build the search index for questions."""
    result = run_intelligence(segments)
    try:
        chunks = searchable_chunks(segments)
        if chunks:
            build_or_load_index(call_id, chunks)
    except Exception:
        # The index is a cache. The first question rebuilds it.
        logger.exception("Could not build the index for call %s", call_id)
    return result
