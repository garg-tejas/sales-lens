from __future__ import annotations

import logging

from app.services.intelligence import run_intelligence
from app.services.rag import build_or_load_index, searchable_chunks

logger = logging.getLogger("saleslens.orchestrator")


class CallProcessingGraph:
    """Orchestrator: insights -> rag_index -> finalize."""

    def __init__(self, segments: list[dict], call_id: str) -> None:
        self.state: dict = {
            "segments": segments,
            "call_id": call_id,
            "objections": [],
            "sentiment": [],
            "actions": [],
            "score": {},
            "index_ready": False,
        }

    def insights_node(self) -> None:
        result = run_intelligence(self.state["segments"])
        self.state["objections"] = result["objections"]
        self.state["sentiment"] = result["sentiment_timeline"]
        self.state["actions"] = result["action_items"]
        # The insights table has no columns for these, so they travel with the score.
        self.state["score"] = {
            **result["call_score"],
            "summary": result["summary"],
            "key_topics": result["key_topics"],
            "metrics": result["metrics"],
            "analysis_source": result["analysis_source"],
        }

    def rag_index_node(self) -> None:
        try:
            chunks = searchable_chunks(self.state["segments"])
            if chunks:
                build_or_load_index(self.state["call_id"], chunks)
            self.state["index_ready"] = True
        except Exception:
            # The index is a cache. The first question rebuilds it.
            logger.exception("Could not build the index for call %s", self.state["call_id"])

    def run(self) -> dict:
        self.insights_node()
        self.rag_index_node()
        return self.state
