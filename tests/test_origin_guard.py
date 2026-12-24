"""Una página cualquiera abierta en un navegador de la red no puede leer ni mandar nada al Bridge."""

from pathlib import Path

import pytest
from starlette.websockets import WebSocketDisconnect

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
])
def test_own_machines_keep_working(tmp_path: Path, origin: str) -> None:
    answer = _client(tmp_path).get("/sessions", headers={"origin": origin})
    assert answer.status_code == 200
    assert answer.headers["access-control-allow-origin"] in {"*", origin}


@pytest.mark.parametrize("origin", [
    "null", "https://localhost.evil.example", "https://otra.tailffff.ts.net", "https://tail0302c4.ts.net.evil.example",
])
def test_lookalikes_do_not_pass(tmp_path: Path, origin: str) -> None:
    assert _client(tmp_path).get("/sessions", headers={"origin": origin}).status_code == 403


def test_the_apps_in_development_still_send_feedback(tmp_path: Path) -> None:
    client = _client(tmp_path)
    app = {"origin": "https://una-app-dev.example"}
    for path in ("/feedback-contract", "/api/v1/feedback-workflow-presets"):
        assert client.get(path, headers=app).status_code == 200
    preflight = client.options("/feedback-batches/start-session", headers={
        **app, "access-control-request-method": "POST", "access-control-request-headers": "content-type"})
    assert preflight.status_code == 200
    assert client.get("/feedback-queue", headers=app).status_code == 403
