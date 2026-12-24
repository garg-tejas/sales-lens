"""LLM output handling, rule fallbacks, metrics and masking."""

import json

import pytest

from app.config import settings
from app.services import intelligence, llm
from app.services.conversation_metrics import conversation_metrics
from app.services.llm_json import parse_json_object
from app.services.privacy import redact

SEGMENTS = [
    {"speaker": "Agent", "text": "What is holding you back?", "start_time": 0.0, "end_time": 6.0},
    {"speaker": "Customer", "text": "The annual price is over budget for us.", "start_time": 6.0, "end_time": 10.0},
    {"speaker": "Customer", "text": "Call me on +1 (415) 555-0132 please.", "start_time": 10.0, "end_time": 20.0},
]
RATINGS = {"rapport": 80, "needs_discovery": 60, "objection_handling": 70, "next_steps": 150}


@pytest.fixture
def model_says(monkeypatch):
    prompts = []

    def configure(answer):
        def chat(messages, **_):
            prompts.append(messages[0]["content"])
            return (answer if isinstance(answer, str) else json.dumps(answer)), "stub"

        monkeypatch.setattr(intelligence, "chat_with_fallback", chat)
        return prompts

    return configure


def analysis(**overrides):
    return {
        "objections": [{"text": "Too costly", "quote": "annual price is over budget", "timestamp": 999, "speaker": "Agent", "severity": "HIGH"}],
        "action_items": [], "key_topics": ["pricing", 3], "summary": "Short.",
        "call_score": {"total": 12, "breakdown": RATINGS}, **overrides,
    }


@pytest.mark.parametrize("wrap", ["{}", "```json\n{}\n```", "<think>is {{x}} ok?</think>\n{}", "Here you go:\n{}\nDone."])
def test_json_is_found_inside_common_wrappers(wrap):
    assert parse_json_object(wrap.format('{"a": 1}')) == {"a": 1}


@pytest.mark.parametrize("raw", ["", "no json", "[1]", '{"a": '])
def test_unusable_json_raises(raw):
    with pytest.raises(ValueError):
        parse_json_object(raw)


def test_speaker_and_time_come_from_the_transcript_not_the_model(model_says):
    model_says("```json\n" + json.dumps(analysis()) + "\n```")
    result = intelligence.run_intelligence(SEGMENTS)
    objection = result["objections"][0]
    assert (objection["speaker"], objection["timestamp"], objection["grounded"]) == ("Customer", 6.0, True)
    assert objection["severity"] == "high"
    assert result["key_topics"] == ["pricing"]
    assert result["analysis_source"] == "stub"


def test_invented_items_are_marked_and_get_no_timestamp(model_says):
    model_says(analysis(objections=[{"text": "Wants a unicorn", "quote": "we demand unicorns", "timestamp": 6.0}]))
    objection = intelligence.run_intelligence(SEGMENTS)["objections"][0]
    assert objection["grounded"] is False
    assert objection["timestamp"] is None


def test_total_is_computed_from_clamped_ratings(model_says):
    model_says(analysis())
    score = intelligence.run_intelligence(SEGMENTS)["call_score"]
    assert score["breakdown"]["next_steps"] == 100
    assert score["total"] == round((80 + 60 + 70 + 100) / 4)


@pytest.mark.parametrize(
    "answer",
    ["sorry", {}, {"objections": "none", "action_items": []}],
)
def test_unusable_analysis_falls_back_to_rules(model_says, answer):
    model_says(answer)
    result = intelligence.run_intelligence(SEGMENTS)
    assert result["analysis_source"] == "rules"
    assert result["objections"][0]["severity"] == "high"
    assert set(result["call_score"]["breakdown"]) == {"talk_balance", "objection_load", "next_steps"}


def test_malformed_items_and_scores_do_not_break_the_analysis(model_says):
    model_says(analysis(objections=[None, {"text": ""}, {"text": "ok price", "timestamp": "NaN", "severity": 5}], call_score={"total": "x"}, summary=None))
    result = intelligence.run_intelligence(SEGMENTS)
    assert [o["severity"] for o in result["objections"]] == ["medium"]
    assert 0 <= result["call_score"]["total"] <= 100
    json.dumps(result, allow_nan=False)


def test_rules_match_whole_words_and_skip_the_agent():
    def objections(speaker, text):
        return intelligence.detect_objections([{**SEGMENTS[0], "speaker": speaker, "text": text}])

    assert not objections("Customer", "The collateral looks brisk.")
    assert not objections("Agent", "The price is ten dollars.")
    assert objections("Customer", "The price is a problem.")
    assert not intelligence.extract_actions([{**SEGMENTS[0], "text": "The sender was unknown."}])


def test_contact_details_never_reach_the_provider(model_says):
    prompts = model_says({"SPEAKER_00": "Agent", "SPEAKER_01": "Customer"})
    segments = [{**SEGMENTS[0], "speaker": "SPEAKER_00"}, {**SEGMENTS[2], "speaker": "SPEAKER_01"}]
    assert intelligence.identify_roles(segments) == {"SPEAKER_00": "Agent", "SPEAKER_01": "Customer"}
    intelligence.run_intelligence(segments)
    assert len(prompts) == 2
    assert all("555" not in prompt and "[PHONE]" in prompt for prompt in prompts)


@pytest.mark.parametrize("answer", [{"SPEAKER_00": "Agent", "SPEAKER_01": "Agent"}, {"X": "Agent"}, "[]"])
def test_incomplete_role_maps_are_rejected(model_says, answer):
    model_says(answer)
    segments = [{**SEGMENTS[0], "speaker": "SPEAKER_00"}, {**SEGMENTS[1], "speaker": "SPEAKER_01"}]
    assert intelligence.identify_roles(segments) == {}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("mail jo.k@acme.co.uk now", "mail [EMAIL] now"),
        ("card 4111 1111 1111 1111 ok", "card [CARD] ok"),
        ("ring +44 20 7946 0958.", "ring [PHONE]."),
        ("from 2024-2025 on 2026-10-12", "from 2024-2025 on 2026-10-12"),
        ("$1,200,000.50 for 100000 seats", "$1,200,000.50 for 100000 seats"),
    ],
)
def test_redaction(text, expected):
    assert redact(text) == expected


def test_redaction_can_be_disabled(monkeypatch):
    monkeypatch.setattr(settings, "redact_pii", False)
    assert redact("a@b.co") == "a@b.co"


def test_conversation_metrics():
    metrics = conversation_metrics(SEGMENTS, [{"timestamp": 6.0}, {"timestamp": 20.0}, {"timestamp": None}])
    agent, customer = metrics["speakers"]["Agent"], metrics["speakers"]["Customer"]
    assert (agent["talk_share"], customer["talk_share"]) == (0.3, 0.7)
    assert (agent["questions"], agent["words_per_minute"]) == (1, 50)
    assert customer["longest_monologue_sec"] == 14.0
    assert metrics["speaker_turns"] == 2
    assert metrics["objection_heatmap"] == [0, 0, 0, 1, 0, 0, 0, 0, 0, 1]
    assert conversation_metrics([], []) == {}


def test_empty_transcript_needs_no_model(model_says):
    prompts = model_says("unused")
    assert intelligence.run_intelligence([])["objections"] == []
    assert prompts == []


# --- provider client -------------------------------------------------------


def test_an_unavailable_provider_pin_falls_back_to_routing():
    pinned = "Qwen/Qwen3.5-9B:together"
    assert llm.candidate_models(pinned, pinned) == [pinned, "Qwen/Qwen3.5-9B"]


def test_missing_token_fails_fast(monkeypatch):
    monkeypatch.setattr(settings, "hf_token", "")
    with pytest.raises(llm.LLMUnavailable):
        llm.chat_with_fallback([], "a/b")


def test_transient_errors_are_retried_and_permanent_ones_are_not(monkeypatch):
    import httpx
    import openai

    request = httpx.Request("POST", "http://x")
    calls = []

    def create(model, **_):
        calls.append(model)
        if model == "a/b:gone":
            raise openai.BadRequestError("no", response=httpx.Response(400, request=request), body=None)
        if len(calls) == 2:
            raise openai.RateLimitError("slow", response=httpx.Response(429, request=request), body=None)
        message = type("M", (), {"content": "hi"})
        return type("R", (), {"choices": [type("C", (), {"message": message})]})

    completions = type("X", (), {"create": staticmethod(create)})
    client = type("C", (), {"chat": type("H", (), {"completions": completions})})
    monkeypatch.setattr(llm, "get_client", lambda: client)
    monkeypatch.setattr(llm.time, "sleep", lambda _: None)
    monkeypatch.setattr(settings, "hf_token", "x")
    assert llm.chat_with_fallback([], "a/b:gone") == ("hi", "a/b")
    assert calls == ["a/b:gone", "a/b", "a/b"]
