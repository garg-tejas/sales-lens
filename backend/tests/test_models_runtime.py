"""Contracts with pyannote and Whisper, checked with stand-in objects."""

import sys
from types import SimpleNamespace

import numpy as np
import pytest

from app.config import Settings, settings
from app.services import intelligence, models, transcription


class Annotation:
    def __init__(self, *turns):
        self.turns = turns

    def itertracks(self, yield_label=False):
        for start, end, speaker in self.turns:
            yield SimpleNamespace(start=start, end=end), "_", speaker


WORDS = [
    SimpleNamespace(word=" Hello", start=0.0, end=0.5),
    SimpleNamespace(word=" there.", start=0.5, end=1.0),
    SimpleNamespace(word=" Hi!", start=2.0, end=2.4),
]
SEGMENT = SimpleNamespace(text=" Hello there. Hi!", start=0.0, end=2.4, words=WORDS)


@pytest.fixture
def whisper(monkeypatch):
    """A lazy decoder, like the real one, plus a torch stand-in for the waveform."""
    decoded = []

    def segments():
        for segment in [SEGMENT, SimpleNamespace(text="  ", start=3, end=4, words=[])]:
            decoded.append(segment)
            yield segment

    model = SimpleNamespace(
        transcribe=lambda *_a, **_k: (segments(), SimpleNamespace(language="en"))
    )
    monkeypatch.setattr(transcription, "get_whisper", lambda: model)
    monkeypatch.setitem(
        sys.modules,
        "faster_whisper",
        SimpleNamespace(decode_audio=lambda *_a, **_k: np.zeros(48_000, dtype="float32")),
    )
    monkeypatch.setitem(
        sys.modules, "torch", SimpleNamespace(from_numpy=lambda a: SimpleNamespace(unsqueeze=lambda _: a))
    )
    monkeypatch.setattr(transcription, "identify_roles", lambda _: {})
    return decoded


def test_speakers_are_read_from_the_pyannote_4_output(whisper, monkeypatch):
    exclusive = Annotation((0.0, 1.0, "SPEAKER_00"), (1.9, 2.5, "SPEAKER_01"))
    output = SimpleNamespace(
        speaker_diarization=Annotation((0.0, 2.5, "SPEAKER_00")),
        exclusive_speaker_diarization=exclusive,
    )
    monkeypatch.setattr(transcription, "get_diarization", lambda: lambda *_a, **_k: output)
    roles = {"SPEAKER_00": "Agent", "SPEAKER_01": "Customer"}
    monkeypatch.setattr(transcription, "identify_roles", lambda _: roles)
    result = transcription.transcribe_segments("call.wav")
    assert [(s["speaker"], s["text"]) for s in result.segments] == [
        ("Agent", "Hello there."),
        ("Customer", "Hi!"),
    ]
    assert (result.diarization, result.duration, result.language) == ("pyannote", 3.0, "en")


@pytest.mark.parametrize("customer", ["SPEAKER_00", "SPEAKER_01"])
def test_unknown_roles_are_not_guessed_and_keep_the_objections(whisper, monkeypatch, customer):
    output = Annotation((0.0, 1.0, "SPEAKER_00"), (1.9, 2.5, "SPEAKER_01"))
    if customer == "SPEAKER_00":
        words = [SimpleNamespace(word=" Too expensive.", start=0.0, end=1.0), WORDS[2]]
    else:
        words = [WORDS[0], SimpleNamespace(word=" Too expensive.", start=2.0, end=2.4)]
    monkeypatch.setattr(SEGMENT, "words", words)
    monkeypatch.setattr(transcription, "get_diarization", lambda: lambda *_a, **_k: output)
    result = transcription.transcribe_segments("call.wav")
    assert result.diarization == "roles_unknown"
    assert [s["speaker"] for s in result.segments] == ["Speaker 1", "Speaker 2"]
    assert [o["text"] for o in intelligence.detect_objections(result.segments)] == ["Too expensive."]


def test_a_lone_speaker_is_not_assumed_to_be_the_agent(whisper, monkeypatch):
    monkeypatch.setattr(transcription, "identify_roles", intelligence.identify_roles)
    monkeypatch.setattr(SEGMENT, "words", [SimpleNamespace(word=" Too expensive.", start=0.0, end=1.0)])
    monkeypatch.setattr(
        transcription, "get_diarization", lambda: lambda *_a, **_k: Annotation((0.0, 2.5, "SPEAKER_00"))
    )
    result = transcription.transcribe_segments("call.wav")
    assert result.diarization == "roles_unknown"
    assert len(intelligence.detect_objections(result.segments)) == 1


def test_plain_annotations_from_legacy_pipelines_are_read():
    assert transcription._collect_turns(Annotation((0, 1, "A"))) == [(0.0, 1.0, "A")]


@pytest.mark.parametrize(
    ("pipeline", "status"),
    [(None, "unavailable"), (lambda *_a, **_k: 1 / 0, "failed"), (lambda *_a, **_k: Annotation(), "no_turns")],
)
def test_missing_diarization_is_reported_and_keeps_the_transcript(whisper, monkeypatch, pipeline, status):
    monkeypatch.setattr(transcription, "get_diarization", lambda: pipeline)
    result = transcription.transcribe_segments("call.wav")
    assert result.diarization == status
    assert [s["text"] for s in result.segments] == ["Hello there. Hi!"]


def test_segments_are_published_while_decoding(whisper, monkeypatch):
    monkeypatch.setattr(transcription, "get_diarization", lambda: None)
    decoded_when_published = []
    transcription.transcribe_segments(
        "call.wav", on_segment=lambda *_: decoded_when_published.append(len(whisper))
    )
    assert decoded_when_published == [1]


def test_diarization_uses_the_pyannote_4_token_argument(monkeypatch):
    def from_pretrained(checkpoint, *, token=None):  # pyannote 4 rejects use_auth_token
        return SimpleNamespace(to=lambda _: None, loaded=(checkpoint, token))

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(device=lambda name: name))
    monkeypatch.setitem(
        sys.modules,
        "pyannote.audio",
        SimpleNamespace(Pipeline=SimpleNamespace(from_pretrained=from_pretrained)),
    )
    monkeypatch.setattr(models, "_diarization", None)
    monkeypatch.setattr(settings, "hf_token", "hf_x")
    monkeypatch.setattr(settings, "diarization_device", "cpu")
    assert models.get_diarization().loaded == (settings.diarization_model, "hf_x")


def test_whisper_falls_back_to_the_cpu(monkeypatch):
    cuda = SimpleNamespace(get_cuda_device_count=lambda: 1)
    monkeypatch.setitem(sys.modules, "ctranslate2", cuda)
    assert models.whisper_runtime("cuda", "float16") == ("cuda", "float16")
    cuda.get_cuda_device_count = lambda: 0
    assert models.whisper_runtime("cuda", "float16") == ("cpu", "int8")
    assert models.whisper_runtime("cpu", "int8_float16") == ("cpu", "int8")


def test_env_example_matches_the_defaults():
    defaults = Settings(_env_file=None).model_dump() | {
        name: field.default for name, field in Settings.model_fields.items()
    }
    example = Settings(_env_file=".env.example").model_dump()
    # The environment wins over the file, so skip what conftest sets.
    for name in set(example) - {"database_url", "redis_url", "app_env", "preload_models", "stream_poll_sec"}:
        assert example[name] == defaults[name], name


def test_hosted_postgres_urls_use_the_installed_driver():
    for url in ("postgres://u:p@h/d", "postgresql://u:p@h/d"):
        assert Settings(database_url=url).database_url == "postgresql+psycopg://u:p@h/d"
