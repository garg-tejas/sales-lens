"""Access control: an API key for requests, short-lived tickets for media URLs.

Browsers cannot attach an Authorization header to a WebSocket or an <audio>
element. Putting the API key in those URLs would leak it into access logs and
history, so the client trades it for an HMAC ticket that opens one call and
expires.
"""

from __future__ import annotations

import hashlib
import hmac
import time

from fastapi import Header, HTTPException

from app.config import Settings, settings


def check_production_settings(config: Settings) -> None:
    if config.app_env.lower() in ("prod", "production") and not config.api_key:
        raise RuntimeError("API_KEY must be set when APP_ENV=production")


def _signature(call_id: str, expires_at: int) -> str:
    message = f"saleslens-ticket:{call_id}:{expires_at}".encode()
    return hmac.new(settings.api_key.encode(), message, hashlib.sha256).hexdigest()


def issue_ticket(call_id: str, now: float | None = None) -> str:
    expires_at = int(now if now is not None else time.time()) + settings.ticket_ttl_sec
    return f"{expires_at}.{_signature(call_id, expires_at)}"


def ticket_is_valid(ticket: str | None, call_id: str, now: float | None = None) -> bool:
    if not settings.api_key:
        return True
    expires_text, _, signature = (ticket or "").partition(".")
    if not (expires_text.isascii() and expires_text.isdigit()):
        return False
    expires_at = int(expires_text)
    if expires_at < (now if now is not None else time.time()):
        return False
    return hmac.compare_digest(signature.encode(), _signature(call_id, expires_at).encode())


def key_is_valid(authorization: str | None) -> bool:
    if not settings.api_key:
        return True
    scheme, _, token = (authorization or "").partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(
        token.strip().encode(), settings.api_key.encode()
    )


def require_key(authorization: str | None = Header(default=None)) -> None:
    if not key_is_valid(authorization):
        raise HTTPException(
            status_code=401,
            detail="A valid API key is required",
            headers={"WWW-Authenticate": "Bearer"},
        )


def origin_is_allowed(origin: str | None) -> bool:
    """CORS does not cover WebSockets, so the handshake checks Origin itself."""
    return origin is None or "*" in settings.allowed_origins or origin in settings.allowed_origins
