from __future__ import annotations

import logging
import time

from openai import (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)

from app.config import settings

logger = logging.getLogger("saleslens.llm")

_RETRYABLE = (APIConnectionError, APITimeoutError, RateLimitError, InternalServerError)
_ATTEMPTS = 2


class LLMUnavailable(RuntimeError):
    """No configured model produced an answer."""


def get_client() -> OpenAI:
    # Retries are handled below. The SDK's own retries would multiply the timeout.
    return OpenAI(
        base_url=settings.hf_router_base_url,
        api_key=settings.hf_token,
        max_retries=0,
    )


def candidate_models(primary: str, secondary: str | None = None) -> list[str]:
    """Models to try in order.

    "org/model:provider" pins one Hugging Face provider, which fails outright if
    that provider stops serving the model. The unpinned name comes last, so the
    router can pick another provider.
    """
    pinned = [name for name in (primary, secondary) if name]
    unpinned = [name.partition(":")[0] for name in pinned]
    return list(dict.fromkeys(pinned + unpinned))


def chat_with_fallback(
    messages: list[dict[str, str]],
    primary_model: str,
    secondary_model: str | None = None,
) -> tuple[str, str]:
    if not settings.hf_token:
        raise LLMUnavailable("HF_TOKEN is not configured")

    client = get_client()
    last_error: Exception | None = None
    for model_name in candidate_models(primary_model, secondary_model):
        for attempt in range(1, _ATTEMPTS + 1):
            try:
                out = client.chat.completions.create(
                    model=model_name, messages=messages, temperature=0, timeout=45
                )
                text = out.choices[0].message.content if out.choices else None
                if text and text.strip():
                    return text, model_name
                last_error = RuntimeError(f"{model_name} returned an empty answer")
                break
            except _RETRYABLE as exc:
                last_error = exc
                logger.warning("LLM attempt %d failed for %s: %s", attempt, model_name, exc)
                if attempt < _ATTEMPTS:
                    time.sleep(attempt)
            except Exception as exc:
                last_error = exc
                logger.warning("LLM error for %s: %s", model_name, exc)
                break

    raise LLMUnavailable(f"LLM request failed across all models: {last_error}")
