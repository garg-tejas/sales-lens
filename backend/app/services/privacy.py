"""Mask contact and payment details before a transcript leaves for an LLM provider.

Pattern matching catches structured identifiers. It does not find names,
postal addresses or numbers that were transcribed as words.
"""

from __future__ import annotations

import re

from app.config import settings

_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_CARD = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")
_PHONE = re.compile(r"(?<![\w.,$€£₹])\+?\(?\d(?:[ .()-]{0,2}\d){8,14}(?![\w%]|[.,]\d)")


def _passes_luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _mask_card(match: re.Match[str]) -> str:
    return "[CARD]" if _passes_luhn(re.sub(r"\D", "", match[0])) else match[0]


def redact(text: str) -> str:
    if not settings.redact_pii:
        return text
    return _PHONE.sub("[PHONE]", _CARD.sub(_mask_card, _EMAIL.sub("[EMAIL]", text)))


def redact_segments(segments: list[dict]) -> list[dict]:
    return [{**segment, "text": redact(segment["text"])} for segment in segments]
