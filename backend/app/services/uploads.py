"""Validate and store uploaded recordings."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import BinaryIO

from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import settings

ALLOWED_SUFFIXES = {".mp3": "audio/mpeg", ".wav": "audio/wav"}
_COPY_CHUNK = 1024 * 1024
_MULTIPART_OVERHEAD = 64 * 1024


class InvalidUpload(ValueError):
    """The upload is not a recording this service accepts."""


def display_name(raw: str | None) -> str:
    """The client's filename, for display only. It never reaches the filesystem."""
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    return name[-255:] or "recording"


def _looks_like_audio(suffix: str, head: bytes) -> bool:
    if suffix == ".wav":
        return head[:4] in (b"RIFF", b"RF64") and head[8:12] == b"WAVE"
    # MP3: an ID3 tag, or an MPEG frame header (11 sync bits).
    return head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0)


def save_recording(call_id: uuid.UUID, filename: str, source: BinaryIO) -> Path:
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise InvalidUpload("Only .mp3 and .wav recordings are supported")
    head = source.read(16)
    if not _looks_like_audio(suffix, head):
        raise InvalidUpload(f"The file content is not {suffix[1:].upper()} audio")

    directory = Path(settings.upload_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{call_id}{suffix}"
    try:
        with path.open("wb") as out:
            out.write(head)
            while block := source.read(_COPY_CHUNK):
                out.write(block)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def find_recording(call_id: uuid.UUID) -> Path | None:
    directory = Path(settings.upload_dir)
    for suffix in ALLOWED_SUFFIXES:
        path = directory / f"{call_id}{suffix}"
        if path.is_file():
            return path
    # Uploads from before 0.3 are stored as "<id>_<original name>".
    return next(iter(sorted(directory.glob(f"{call_id}_*"))), None)


class UploadSizeLimit:
    """Reject oversized bodies before the multipart parser spools them to disk."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = settings.max_upload_mb * 1024 * 1024 + _MULTIPART_OVERHEAD
        too_large = HTTPException(413, f"Recordings are limited to {settings.max_upload_mb} MB")
        declared = dict(scope["headers"]).get(b"content-length", b"")
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            if declared.isdigit() and int(declared) > limit:
                raise too_large
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise too_large
            return message

        await self.app(scope, limited_receive, send)
