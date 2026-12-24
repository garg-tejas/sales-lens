"""Hybrid retrieval, index caching and the question endpoint."""

import json

import pytest

from app.config import settings
from app.services import rag
from app.services.llm import LLMUnavailable
from app.services.retrieval import bm25_ranking, reciprocal_rank_fusion

SEGMENTS = [
    {"speaker": "Agent", "text": "Good morning and thanks for your time.", "start_time": 0.0, "end_time": 5.0},
    {"speaker": "Customer", "text": "We already use Zendesk for support tickets.", "start_time": 5.0, "end_time": 11.0},
    {"speaker": "Customer", "text": "Write to me at jo@acme.com about it.", "start_time": 11.0, "end_time": 15.0},
]


def test_bm25_prefers_rare_terms_and_ignores_stopwords():
    documents = ["the price is the price", "zendesk and the price", "nothing here"]
    assert bm25_ranking("what is the zendesk price", documents)[0] == 1
    assert bm25_ranking("what is the", documents) == []
    assert bm25_ranking("price", []) == []


def test_fusion_rewards_agreement():
    assert reciprocal_rank_fusion([[0, 1, 2], [1, 2]]) == [1, 2, 0]


def test_exact_terms_are_retrieved_when_embeddings_miss_them(monkeypatch):
    import faiss
    import numpy as np

    vectors = np.eye(3, dtype="float32")
    index = faiss.IndexFlatIP(3)
    index.add(vectors)
    # The embedding prefers chunk 0. Only the words point at chunk 2.
    monkeypatch.setattr(rag, "embed_texts", lambda _: np.array([[1, 0.2, 0.1]], dtype="float32"))
    chunks = [{"text": t} for t in ("hello there", "good bye", "we use Zendesk")]
    assert rag.retrieve(index, chunks, "Zendesk?", k=1)[0]["text"] == "we use Zendesk"


def test_index_is_reused_and_rebuilt_when_the_model_changes(embedder, monkeypatch):
    chunks = rag.searchable_chunks(SEGMENTS)
    rag.build_or_load_index("c", chunks)
    rag.build_or_load_index("c", chunks)
    assert embedder.calls == 1
    monkeypatch.setattr(settings, "embedding_model", "another/model")
    rag.build_or_load_index("c", chunks)
    assert embedder.calls == 2


def test_damaged_index_is_rebuilt(embedder):
    chunks = rag.searchable_chunks(SEGMENTS)
    rag.build_or_load_index("c", chunks)
    index_path, _ = rag._index_paths("c")
    index_path.write_bytes(b"broken")
    assert rag.build_or_load_index("c", chunks).ntotal == len(chunks)


@pytest.fixture
def ready_call(client, upload, watch):
    call_id = upload()
    watch(call_id)
    return call_id


def test_question_returns_a_citation_with_speaker_and_exact_seconds(client, ready_call, monkeypatch):
    prompts = []

    def chat(messages, **_):
        prompts.append(messages)
        quote = "the price is too much\n for our budget"
        return json.dumps({"answer": "Price.", "citations": [{"chunk_id": "chunk-0", "quote": quote}]}), "stub"

    monkeypatch.setattr(rag, "chat_with_fallback", chat)
    result = client.post(f"/calls/{ready_call}/query", json={"question": "What worried them?"}).json()
    citation = result["citations"][0]
    assert result["grounding_status"] == "source_matched"
    assert (citation["speaker"], citation["start_time"], citation["end_time"]) == ("Customer", 4.5, 9.0)
    assert [m["role"] for m in prompts[0]] == ["system", "user"]


def test_question_is_masked_and_checked_against_what_the_model_saw(embedder, monkeypatch):
    seen = []

    def chat(messages, **_):
        seen.append(messages[1]["content"])
        return json.dumps({"answer": "x", "citations": [{"chunk_id": "chunk-0", "quote": "Write to me at [EMAIL] about it."}]}), "stub"

    monkeypatch.setattr(rag, "chat_with_fallback", chat)
    result = rag.query_transcript("c", "Is it jo@acme.com?", SEGMENTS)
    assert "jo@acme.com" not in seen[0]
    assert result["grounding_status"] == "source_matched"
    _, meta_path = rag._index_paths("c")
    assert "jo@acme.com" not in meta_path.read_text()


def test_question_errors_have_clear_statuses(client, ready_call, monkeypatch):
    path = f"/calls/{ready_call}/query"
    assert client.post(path, json={"question": ""}).status_code == 422
    assert client.post(path, json={"question": "x" * 1001}).status_code == 422

    def down(**_):
        raise LLMUnavailable("secret upstream detail")

    monkeypatch.setattr(rag, "chat_with_fallback", down)
    response = client.post(path, json={"question": "hi"})
    assert response.status_code == 503
    assert "secret" not in response.text
