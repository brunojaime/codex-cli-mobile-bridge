import json
import socket
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pathlib import Path

from backend.app.api import relevo_routes


def _client(tmp_path, monkeypatch, script_body: str, self_name: str = "lenovo", hosts=None,
            reachable=lambda url, socks5=None: True) -> TestClient:
    hosts = hosts or {"hosts": {
        "lenovo": {"match_hostnames": ["lenovo-host"], "bridges": ["http://x"]},
        "batata": {"match_hostnames": ["batata"], "bridges": ["http://b"]},
        "mac": {"enabled": False, "match_hostnames": [], "bridges": []},
    }}
    hosts["hosts"][self_name]["match_hostnames"] = [socket.gethostname()]
    monkeypatch.setattr(relevo_routes, "_reachable", reachable)
    hosts_path = tmp_path / "hosts.json"
    hosts_path.write_text(json.dumps(hosts))
    script = tmp_path / "fake_relevo.py"
    script.write_text(script_body)
    monkeypatch.setenv("RELEVO_HOSTS_FILE", str(hosts_path))
    monkeypatch.setenv("RELEVO_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(relevo_routes, "SCRIPT", script)
    app = FastAPI()
    app.include_router(relevo_routes.router)
    return TestClient(app)


SLOW = """import sys, time, json
assert sys.argv[1:] == ["ir", "batata", "--todo"], sys.argv
print("Cerrando 2 chat(s) activos por steering", file=sys.stderr, flush=True)
time.sleep(1.5)
print(json.dumps({"proyectos": [{"proyecto": "/p/app", "estado": "en batata: ok", "chat_destino": "abc"}]}))
"""


def _wait_done(client, run_id, limit=10):
    end = time.time() + limit
    while time.time() < end:
        view = client.get(f"/relevo/runs/{run_id}").json()
        if view["status"] != "running":
            return view
        time.sleep(0.2)
    raise AssertionError("no terminó")


def test_destinations_exclude_self_and_flag_disabled(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, SLOW)
    items = {d["name"]: d["enabled"] for d in client.get("/relevo/destinations").json()["destinations"]}
    assert items == {"batata": True, "mac": False}


def test_single_flight_progress_and_result(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, SLOW)
    first = client.post("/relevo/runs", json={"destination": "batata"})
    assert first.status_code == 202 and first.json()["already_running"] is False
    second = client.post("/relevo/runs", json={"destination": "batata"}).json()
    assert second["already_running"] is True and second["id"] == first.json()["id"]
    time.sleep(0.5)
    running = client.get("/relevo/runs/latest").json()
    assert running["status"] == "running"
    assert any("Cerrando 2 chat" in line for line in running["progress"])
    done = _wait_done(client, first.json()["id"])
    assert done["status"] == "finished" and done["exit_code"] == 0
    assert done["projects"][0]["chat_destino"] == "abc"
    # terminado el anterior, un nuevo pedido inicia otra ejecución
    third = client.post("/relevo/runs", json={"destination": "batata"}).json()
    assert third["already_running"] is False and third["id"] != first.json()["id"]
    _wait_done(client, third["id"])


def test_failure_and_disabled_destination(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, "import sys\nprint('No llego al Bridge de batata', file=sys.stderr)\nsys.exit(1)\n")
    assert client.post("/relevo/runs", json={"destination": "mac"}).status_code == 400
    run = client.post("/relevo/runs", json={"destination": "batata"}).json()
    done = _wait_done(client, run["id"])
    assert done["status"] == "failed" and "No llego" in done["error"]
    assert client.get("/relevo/runs/nada").status_code == 404


MESH = {"hosts": {
    "lenovo": {"label": "Lenovo", "match_hostnames": ["l"], "bridges": ["http://127.0.0.1:8000"],
               "tailnet_bridge": "http://10.0.0.1:8000"},
    "batata": {"label": "Batata", "match_hostnames": ["b"], "bridges": ["http://127.0.0.1:8000"],
               "tailnet_bridge": "http://10.0.0.2:8000"},
    "mac": {"label": "Mac", "match_hostnames": ["m"], "bridges": ["http://127.0.0.1:8000"],
            "tailnet_bridge": "http://10.0.0.3:8000"},
}}


def test_mesh_every_host_offers_the_other_two(tmp_path, monkeypatch):
    for me in ("lenovo", "batata", "mac"):
        hosts = json.loads(json.dumps(MESH))
        (tmp_path / me).mkdir()
        client = _client(tmp_path / me, monkeypatch, SLOW, self_name=me, hosts=hosts)
        body = client.get("/relevo/destinations").json()
        assert body["current"] == me
        names = {d["name"] for d in body["destinations"]}
        assert names == {"lenovo", "batata", "mac"} - {me}
        assert all(d["enabled"] and d["label"] for d in body["destinations"])


def test_unreachable_destination_is_flagged_and_probe_uses_tailnet_url(tmp_path, monkeypatch):
    probed = []

    def reach(url, socks5=None):
        probed.append(url)
        assert socks5 == "127.0.0.1:1055"
        return url != "http://10.0.0.3:8000"

    hosts = json.loads(json.dumps(MESH))
    hosts["hosts"]["batata"]["socks5"] = "127.0.0.1:1055"
    client = _client(tmp_path, monkeypatch, SLOW, self_name="batata", hosts=hosts, reachable=reach)
    items = {d["name"]: d for d in client.get("/relevo/destinations").json()["destinations"]}
    assert items["mac"]["enabled"] is False and items["mac"]["note"] == "No responde ahora"
    assert items["lenovo"]["enabled"] is True
    assert sorted(probed) == ["http://10.0.0.1:8000", "http://10.0.0.3:8000"]


class _FakeSession:
    def __init__(self, sid, psid):
        self.id, self.provider_session_id = sid, psid


class _FakeService:
    def __init__(self):
        self.calls = []

    def create_session_resuming_provider(self, **kw):
        self.calls.append(kw)
        return _FakeSession("new-chat", kw["provider_session_id"])


def _import_client(tmp_path, monkeypatch):
    from backend.app.api.routes import get_message_service

    service = _FakeService()
    monkeypatch.setenv("CLAUDE_PROJECTS_DIR", str(tmp_path / "claude"))
    app = FastAPI()
    app.include_router(relevo_routes.router)
    app.dependency_overrides[get_message_service] = lambda: service
    return TestClient(app), service


def _payload(ws, text, sid="d6380de0-feac-40f5-af6f-bd08fb15fa11"):
    import base64
    import gzip

    return {"workspace_path": str(ws), "title": "rd", "claude_session_id": sid, "model": "claude-opus-5-5",
            "transcript_gz_b64": base64.b64encode(gzip.compress(text.encode())).decode(),
            "path_from": "/home/u/Projects", "path_to": str(ws.parent)}


def test_import_session_writes_transcript_with_new_paths_and_resumes(tmp_path, monkeypatch):
    client, service = _import_client(tmp_path, monkeypatch)
    ws = tmp_path / "Projects" / "rd"
    ws.mkdir(parents=True)
    text = '{"cwd":"/home/u/Projects/rd","x":1}\n{"cwd":"/home/u/Projects/rd/tmp/wt"}\n'
    res = client.post("/relevo/import-session", json=_payload(ws, text))
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["session_id"] == "new-chat" and body["provider_session_id"].startswith("claude:d6380de0")
    saved = Path(body["transcript_path"])
    assert saved.parent.name == relevo_routes.claude_project_dir(str(ws)).name
    content = saved.read_text()
    assert "/home/u/Projects" not in content and f'"cwd":"{ws}"' in content
    assert service.calls[0]["provider_session_id"] == "claude:d6380de0-feac-40f5-af6f-bd08fb15fa11"
    # repetir con el mismo contenido es idempotente; con otro contenido no pisa
    assert client.post("/relevo/import-session", json=_payload(ws, text)).status_code == 201
    # la misma conversación, continuada en otro equipo, actualiza la copia local
    longer = text + '{"cwd":"/home/u/Projects/rd","turno":2}\n'
    assert client.post("/relevo/import-session", json=_payload(ws, longer)).status_code == 201
    updated = saved.read_text()
    assert updated.startswith(content) and '"turno":2' in updated
    # una conversación distinta con el mismo id no pisa nada
    assert client.post("/relevo/import-session", json=_payload(ws, '{"otra":1}\n')).status_code == 409
    assert saved.read_text() == updated


def test_import_session_rejects_missing_folder_and_bad_id(tmp_path, monkeypatch):
    client, service = _import_client(tmp_path, monkeypatch)
    assert client.post("/relevo/import-session", json=_payload(tmp_path / "nope", "{}")).status_code == 404
    bad = _payload(tmp_path, "{}", sid="../../etc")
    assert client.post("/relevo/import-session", json=bad).status_code == 422
    assert not service.calls
