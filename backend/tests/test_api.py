"""HTTP behaviour: uploads, access control, playback, search and deletion."""

import uuid
from pathlib import Path

import pytest
from starlette.websockets import WebSocketDisconnect

from app import security
from app.config import Settings, settings
from app.services.uploads import display_name
from tests.conftest import WAV


@pytest.mark.parametrize(
    ("name", "content"),
    [("notes.txt", b"hello"), ("page.html", b"<script>"), ("fake.wav", b"<script>alert(1)</script>"), ("fake.mp3", b"MZ" * 20)],
)
def test_non_audio_uploads_are_rejected_and_leave_nothing_behind(client, name, content):
    response = client.post("/calls/upload", files={"file": (name, content)})
    assert response.status_code == 415
    assert client.get("/calls").json() == []
    assert not any(Path(settings.upload_dir).glob("*"))


def test_client_filename_never_reaches_the_filesystem(client, upload):
    call_id = upload("../../etc/passwd/" + "x" * 300 + ".wav")
    assert [p.name for p in Path(settings.upload_dir).iterdir()] == [f"{call_id}.wav"]
    assert "/" not in client.get("/calls").json()[0]["filename"]


def test_display_name_strips_paths_and_control_characters():
    assert display_name("C:\\calls\\q3\x00 demo.mp3") == "q3 demo.mp3"
    assert display_name(None) == "recording"
    assert display_name("a" * 400 + ".wav").endswith(".wav")


def test_oversized_upload_is_rejected_from_its_declared_and_actual_size(client, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    body = WAV + bytes(2 * 1024 * 1024)
    assert client.post("/calls/upload", files={"file": ("a.wav", body)}).status_code == 413

    # A chunked request has no Content-Length, so the bytes have to be counted.
    head = b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n\r\n'
    response = client.post(
        "/calls/upload",
        content=iter([head, body, b"\r\n--b--\r\n"]),
        headers={"Content-Type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 413


def test_malformed_call_ids_are_client_errors(client):
    assert client.get("/calls/not-a-uuid/insights").status_code == 422
    assert client.post("/calls/not-a-uuid/query", json={"question": "x"}).status_code == 422


def test_audio_supports_seeking(client, upload):
    call_id = upload()
    response = client.get(f"/calls/{call_id}/audio", headers={"Range": "bytes=0-3"})
    assert response.status_code == 206
    assert response.content == b"RIFF"
    assert response.headers["content-type"] == "audio/wav"


def test_search_covers_transcripts_and_treats_wildcards_literally(client, upload, watch):
    call_id = upload("acme.wav")
    upload("other.wav")
    watch(call_id)
    assert [c["id"] for c in client.get("/calls", params={"q": "REVISED quote"}).json()] == [call_id]
    assert len(client.get("/calls", params={"q": ".wav"}).json()) == 2
    assert client.get("/calls", params={"q": "%"}).json() == []
    assert client.get("/calls", params={"q": "revised\x00 quote"}).json()[0]["id"] == call_id


def test_paging_reaches_every_call(client, upload):
    ids = {upload() for _ in range(5)}
    pages = [client.get("/calls", params={"limit": 2, "offset": n}).json() for n in (0, 2, 4)]
    assert [len(page) for page in pages] == [2, 2, 1]
    assert {call["id"] for page in pages for call in page} == ids


def test_timestamps_are_marked_as_utc(client, upload):
    upload()
    assert client.get("/calls").json()[0]["created_at"].endswith("+00:00")


def test_delete_erases_every_copy(client, upload, watch):
    call_id = upload()
    watch(call_id)
    assert any(Path(settings.index_dir).iterdir())
    assert client.delete(f"/calls/{call_id}").status_code == 204
    assert not any(Path(settings.upload_dir).iterdir())
    assert not any(Path(settings.index_dir).iterdir())
    assert client.get("/calls").json() == []
    assert client.get(f"/calls/{call_id}/insights").status_code == 404
    assert watch(call_id)[-1]["message"] == "Unknown call_id"


# --- access control --------------------------------------------------------


@pytest.fixture
def locked(monkeypatch):
    monkeypatch.setattr(settings, "api_key", "s3cret")
    return {"Authorization": "Bearer s3cret"}


def test_every_call_endpoint_requires_the_key(client, locked):
    call = f"/calls/{uuid.uuid4()}"
    requests = [
        ("GET", "/calls"), ("GET", f"{call}/insights"), ("POST", f"{call}/query"),
        ("POST", "/calls/upload"), ("POST", f"{call}/ticket"), ("POST", f"{call}/retry"),
        ("DELETE", call), ("GET", f"{call}/audio"),
    ]
    for method, path in requests:
        assert client.request(method, path).status_code == 401, (method, path)
    assert client.get("/calls", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/calls", headers=locked).status_code == 200
    assert client.get("/health").status_code == 200


def test_ticket_opens_the_stream_of_one_call_only(client, locked):
    headers = {**locked}
    ids = [
        client.post("/calls/upload", files={"file": ("a.wav", WAV)}, headers=headers).json()["call_id"]
        for _ in range(2)
    ]
    ticket = client.post(f"/calls/{ids[0]}/ticket", headers=headers).json()["ticket"]

    with client.websocket_connect(f"/calls/{ids[0]}/stream?ticket={ticket}") as socket:
        assert socket.receive_json()["type"] == "status"
    assert client.get(f"/calls/{ids[0]}/audio?ticket={ticket}").status_code == 200

    assert client.get(f"/calls/{ids[1]}/audio?ticket={ticket}").status_code == 401
    for query in ("", f"?ticket={ticket}"):
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(
            f"/calls/{ids[1]}/stream{query}"
        ):
            pass


def test_tickets_expire_and_cannot_be_extended(locked):
    ticket = security.issue_ticket("call", now=1000)
    assert security.ticket_is_valid(ticket, "call", now=1000 + settings.ticket_ttl_sec)
    assert not security.ticket_is_valid(ticket, "call", now=1001 + settings.ticket_ttl_sec)
    expires, _, signature = ticket.partition(".")
    assert not security.ticket_is_valid(f"{int(expires) + 999}.{signature}", "call", now=1000)
    for junk in (None, "", ".", "x.y", "²." + signature, ticket + "é"):
        assert not security.ticket_is_valid(junk, "call", now=1000)


def test_websocket_rejects_foreign_origins(client, upload):
    call_id = upload()
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(
        f"/calls/{call_id}/stream", headers={"Origin": "https://evil.example"}
    ):
        pass


def test_cors_allows_only_configured_origins(client):
    allowed = client.get("/health", headers={"Origin": "http://localhost:3000"})
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    foreign = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in foreign.headers


def test_production_refuses_to_start_without_a_key():
    with pytest.raises(RuntimeError, match="API_KEY"):
        security.check_production_settings(Settings(app_env="production", api_key=""))
    security.check_production_settings(Settings(app_env="production", api_key="x"))


def test_readiness_reports_a_broken_dependency(client, monkeypatch):
    from app.services import redis_state

    assert client.get("/ready").json() == {"database": "ok", "redis": "ok"}
    monkeypatch.setattr(redis_state.redis_client, "ping", lambda: 1 / 0)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["redis"] == "unavailable"
