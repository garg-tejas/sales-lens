"""Read JSON objects out of model answers. Standard library only."""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE = re.compile(r"\A```(?:json)?\s*(.*?)\s*```\Z", re.DOTALL)


def strip_wrappers(raw: str) -> str:
    """Remove reasoning blocks and a Markdown fence around a JSON answer."""
    text = raw.rsplit("</think>", 1)[-1].strip()
    fenced = _FENCE.match(text)
    return fenced.group(1) if fenced else text


def parse_json_object(raw: str) -> dict[str, Any]:
    text = strip_wrappers(raw)
    start = text.find("{")
    if start < 0:
        raise ValueError("The model did not return a JSON object")
    value, _ = json.JSONDecoder().raw_decode(text[start:])
    if not isinstance(value, dict):
        raise ValueError("The model did not return a JSON object")
    return value
