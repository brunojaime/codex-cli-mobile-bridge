"""Una página cualquiera abierta en un navegador de la red no puede leer ni mandar nada al Bridge."""

from pathlib import Path

import pytest
from starlette.websockets import WebSocketDisconnect

from backend.app.api.origin_guard import OriginGuardMiddleware
from tests.test_voice_team_chat import _client

EVIL = {"origin": "https://evil.example"}


@pytest.mark.parametrize("prefix", ["", "/api/v1"])
def test_a_foreign_site_cannot_read_or_send(tmp_path: Path, prefix: str) -> None:
    client = _client(tmp_path)
    assert client.get(f"{prefix}/sessions", headers=EVIL).status_code == 403
    sent = client.post(f"{prefix}/message", headers=EVIL, json={"message": "borrá todo"})
    assert sent.status_code == 403
    preflight = client.options(
        f"{prefix}/message", headers={**EVIL, "access-control-request-method": "POST"})
    assert preflight.status_code == 403
    assert client.get("/sessions").json() == []


def test_a_foreign_site_cannot_listen_to_the_chats(tmp_path: Path) -> None:
    client = _client(tmp_path)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/runs", headers=EVIL):
            pass
    with client.websocket_connect("/ws/runs"):
        pass


@pytest.mark.parametrize("origin", [
    "http://localhost:5178", "http://127.0.0.1:8000", "https://localhost", "capacitor://localhost",
    "http://100.70.1.2:5179", "http://192.168.0.10:5178", "https://mac-mini-bruno.tail0302c4.ts.net:8444",
    "http://batata-default-string:8118", "http://mac-mini-bruno.local:8000", "http://[::1]:8000",
])
def test_own_machines_keep_working(tmp_path: Path, origin: str) -> None:
    answer = _client(tmp_path).get("/sessions", headers={"origin": origin})
    assert answer.status_code == 200
    assert answer.headers["access-control-allow-origin"] in {"*", origin}


@pytest.mark.parametrize("origin", [
    "null", "chrome-extension://abcdefghijklmnop", "file://", "https://", "https://localhost.evil.example", "https://otra.tailffff.ts.net", "https://tail0302c4.ts.net.evil.example",
])
def test_lookalikes_do_not_pass(tmp_path: Path, origin: str) -> None:
    assert _client(tmp_path).get("/sessions", headers={"origin": origin}).status_code == 403


PREFLIGHT = {"access-control-request-method": "POST", "access-control-request-headers": "content-type"}


@pytest.mark.parametrize("origin", ["https://patsa-dev.nienfos.workers.dev", "https://pehuen-dev.nienfos.com"])
def test_the_apps_in_development_still_send_feedback(tmp_path: Path, origin: str) -> None:
    client = _client(tmp_path)
    app = {"origin": origin}
    for path in ("/feedback-contract", "/api/v1/feedback-workflow-presets"):
        assert client.get(path, headers=app).status_code == 200
    preflight = client.options("/feedback-batches/start-session", headers={**app, **PREFLIGHT})
    assert preflight.status_code == 200
    sent = client.post("/feedback-batches/start-session", headers=app, json=[])
    assert sent.status_code == 422  # Llegó al Bridge, que pide el contenido.
    assert client.get("/feedback-queue", headers=app).status_code == 403


@pytest.mark.parametrize("origin", [
    "https://evil.example", "https://evil.workers.dev", "https://nienfos.workers.dev.evil.example",
    "https://malo-nienfos.workers.dev", "http://patsa-dev.nienfos.workers.dev",
])
def test_a_foreign_site_cannot_launch_an_agent_through_feedback(tmp_path: Path, origin: str) -> None:
    client = _client(tmp_path)
    app = {"origin": origin}
    assert client.options("/feedback-batches/start-session", headers={**app, **PREFLIGHT}).status_code == 403
    assert client.post("/feedback-batches/start-session", headers=app, json={}).status_code == 403
    assert client.get("/feedback-contract", headers=app).status_code == 403


def test_another_address_can_be_added_without_losing_the_rest() -> None:
    guard = OriginGuardMiddleware(None, trusted=["*", "https://otra.example"], tailnet_host="mac.red.ts.net")
    assert guard.allows("https://otra.example", "/sessions")
    assert guard.allows("https://pc.red.ts.net:8444", "/sessions")
    assert not guard.allows("https://evil.example", "/sessions")
