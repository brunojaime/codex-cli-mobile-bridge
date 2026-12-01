import base64
import gzip
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api import fleet_routes
from backend.app.application.services import fleet_service as fs

HOSTS = {
    "lenovo": {"label": "Lenovo", "bridges": ["http://lenovo.local:8000"], "tailnet_bridge": "http://lenovo:8000",
               "projects_root": "/home/u/Documents/Projects", "app_url": "https://lenovo.ts.net"},
    "mac": {"label": "Mac", "bridges": ["http://127.0.0.1:8000"], "tailnet_bridge": "http://mac:8000",
            "projects_root": "/Users/u/Projects", "app_url": "https://mac.ts.net:8444"},
    "batata": {"label": "Batata", "bridges": ["http://127.0.0.1:8000"], "tailnet_bridge": "http://batata:8000",
               "projects_root": "/home/b/Projects", "app_url": "http://batata.ts.net:8000"},
}
ORDER = ["mac", "lenovo", "batata"]


def ok(**kw):
    return {"overloaded": False, **kw}


# ------------------------------------------------------------------ selector
def test_decide_prefers_mac_when_fine():
    d = fs.decide(ORDER, {"mac": ok(), "lenovo": ok(), "batata": ok()}, HOSTS, ["lenovo"], {}, 0)
    assert d.host == "mac" and d.ask is None
    assert d.reason == "Mac disponible"


def test_decide_asks_for_lenovo_when_mac_loaded_and_lenovo_online():
    d = fs.decide(ORDER, {"mac": {"overloaded": True}, "lenovo": ok(), "batata": ok()}, HOSTS, ["lenovo"], {}, 0)
    assert d.host is None and d.ask == "lenovo" and d.fallback == "batata"
    assert "Mac con poca memoria" in d.reason


def test_decide_goes_to_batata_when_lenovo_offline():
    d = fs.decide(ORDER, {"mac": {"overloaded": True}, "lenovo": None, "batata": ok()}, HOSTS, ["lenovo"], {}, 0)
    assert d.host == "batata" and d.ask is None
    assert "Lenovo no responde" in d.reason


def test_decide_uses_remembered_yes_without_asking():
    d = fs.decide(ORDER, {"mac": {"overloaded": True}, "lenovo": ok(), "batata": ok()}, HOSTS, ["lenovo"],
                  {"lenovo": 100}, 50)
    assert d.host == "lenovo" and d.ask is None
    expired = fs.decide(ORDER, {"mac": {"overloaded": True}, "lenovo": ok(), "batata": ok()}, HOSTS,
                        ["lenovo"], {"lenovo": 10}, 50)
    assert expired.ask == "lenovo"


def test_decide_when_everything_is_loaded_avoids_confirm_hosts():
    loaded = {"overloaded": True}
    d = fs.decide(ORDER, {"mac": loaded, "lenovo": loaded, "batata": loaded}, HOSTS, ["lenovo"], {}, 0)
    assert d.host == "mac"
    none = fs.decide(ORDER, {"mac": None, "lenovo": None, "batata": None}, HOSTS, ["lenovo"], {}, 0)
    assert none.host is None and "ningún equipo" in none.reason


def test_decide_excludes_hosts():
    d = fs.decide(ORDER, {"mac": ok(), "lenovo": ok(), "batata": ok()}, HOSTS, ["lenovo"], {}, 0,
                  exclude={"mac", "lenovo"})
    assert d.host == "batata"


# ------------------------------------------------------------------ carga sostenida
def test_load_tracker_needs_sustained_pressure():
    clock = [1000.0]
    samples = iter([{"available_pct": 5}] * 3 + [{"available_pct": 50}] + [{"available_pct": 5}] * 10)
    tracker = fs.LoadTracker({**fs.DEFAULT_FLEET}, sampler=lambda: next(samples), clock=lambda: clock[0])
    for _ in range(3):
        tracker.sample()
        clock[0] += 60
    # 120 s de presión desde la primera muestra
    assert tracker.sustained()[0] is True
    tracker.sample()  # se recupera
    assert tracker.sustained()[0] is False
    clock[0] += 20
    tracker.sample()
    assert tracker.sustained()[0] is False  # recién empieza
    clock[0] += 130
    assert tracker.sustained()[0] is True


def test_pressure_rules():
    cfg = fs.DEFAULT_FLEET
    assert fs.is_pressured({"available_pct": 8}, cfg)
    assert fs.is_pressured({"available_pct": 60, "psi_some_avg60": 40}, cfg)
    assert fs.is_pressured({"macos_memory_level": 9, "available_pct": 9}, cfg)
    assert not fs.is_pressured({"available_pct": 40, "psi_some_avg60": 1}, cfg)


# ------------------------------------------------------------------ red simulada de tres equipos
class FakeService:
    def __init__(self, root):
        self.root = root
        self.created, self.resumed, self.messages = [], [], []

    def list_summary_jobs(self):
        return []

    def create_session(self, *, title=None, workspace_path=None, **_):
        s = SimpleNamespace(id=f"s{len(self.created) + len(self.resumed)}", title=title,
                            workspace_path=workspace_path)
        self.created.append(s)
        return s

    def create_session_resuming_provider(self, *, title, workspace_path, provider_session_id, model):
        s = SimpleNamespace(id=f"r{len(self.resumed)}", title=title, workspace_path=workspace_path,
                            provider_session_id=provider_session_id)
        self.resumed.append(s)
        return s

    def submit_message(self, message, session_id=None):
        self.messages.append((session_id, message))
        return SimpleNamespace(id=f"job-{len(self.messages)}")


class FakeNet:
    def __init__(self):
        self.status = {"lenovo": ok(host="lenovo"), "batata": ok(host="batata")}
        self.calls = []
        self.counter = 0
        self.no_folder = set()

    def __call__(self, method, url, body=None, *, socks5=None, timeout=10):
        self.calls.append((method, url, body))
        host = url.split("//", 1)[1].split(":", 1)[0]
        host = {"127.0.0.1": "mac"}.get(host, host)
        if host != "mac" and self.status.get(host) is None:
            raise fs.FleetHttpError(f"{url}: caído")
        if url.endswith("/fleet/status"):
            return self.status[host]
        if "/fleet/path?" in url:
            return {"exists": host not in self.no_folder}
        if method == "POST" and url.endswith("/sessions"):
            self.counter += 1
            return {"id": f"{host}-chat-{self.counter}", "workspace_path": body.get("workspace_path")}
        if method == "POST" and url.endswith("/messages"):
            return {"job_id": "job-x"}
        if url.endswith("/fleet/preferences") or url.endswith("/fleet/adoptions"):
            return {"ok": True}
        if "/sessions/page" in url:
            return {"items": [{"id": f"{host}-old", "title": "t", "updated_at": "2026-12-01T00:00:00Z",
                               "has_pending_messages": host == "lenovo"}]}
        if "/sessions?compact" in url:
            return [{"id": f"{host}-old", "title": "t", "updated_at": "2026-12-01T00:00:00Z",
                     "has_pending_messages": host == "lenovo"}]
        if "/fleet/placements" in url:
            return []
        raise AssertionError(f"llamada inesperada {method} {url}")


TEST_KEY = "clave-de-prueba-no-real"


@pytest.fixture()
def fleet_env(tmp_path, monkeypatch):
    hosts = json.loads(json.dumps(HOSTS))
    hosts["mac"]["projects_root"] = str(tmp_path / "mac")
    (tmp_path / "mac" / "patsa").mkdir(parents=True)
    cfg = {"hosts": hosts, "fleet": {"question_timeout_s": 180}, "fleet_key": TEST_KEY}
    path = tmp_path / "hosts.json"
    path.write_text(json.dumps(cfg))
    monkeypatch.setenv("FLEET_HOSTS_FILE", str(path))
    monkeypatch.setenv("FLEET_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FLEET_SELF_HOST", "mac")
    monkeypatch.setenv("CLAUDE_PROJECTS_DIR", str(tmp_path / "claude"))
    net = FakeNet()
    monkeypatch.setattr(fs, "http_json", net)
    service = FakeService(tmp_path)
    container = SimpleNamespace(message_service=service,
                                settings=SimpleNamespace(server_name="mac-prod", api_port=8000))
    app = FastAPI()
    fleet = fleet_routes.install_fleet(app, container)
    fleet.tracker.sample = lambda: {"available_pct": 50}
    return SimpleNamespace(client=TestClient(app, headers={fs.KEY_HEADER: TEST_KEY}),
                           anon=TestClient(app), app=app, fleet=fleet, net=net, service=service, tmp=tmp_path)


def overload_mac(env):
    assert env.client.post("/fleet/overload", json={"minutes": 5, "reason": "prueba"}).status_code == 200
    env.fleet.invalidate()


def test_status_reports_forced_overload(fleet_env):
    st = fleet_env.client.get("/fleet/status").json()
    assert st["host"] == "mac" and st["overloaded"] is False
    overload_mac(fleet_env)
    st = fleet_env.client.get("/fleet/status").json()
    assert st["overloaded"] is True and "carga simulada" in st["overloaded_reasons"][0]
    fleet_env.client.delete("/fleet/overload")
    fleet_env.fleet.invalidate()
    assert fleet_env.client.get("/fleet/status").json()["overloaded"] is False


def test_placement_goes_to_mac_and_maps_workspace(fleet_env):
    res = fleet_env.client.post("/fleet/placements", json={
        "title": "x", "workspace_path": "/home/u/Documents/Projects/patsa", "origin_host": "lenovo",
        "message": "hola"}).json()
    assert res["status"] == "placed"
    assert res["result"]["host"] == "mac" and res["result"]["reason"] == "Mac disponible"
    posted = [c for c in fleet_env.net.calls if c[1].endswith("/sessions")]
    assert posted[-1][1] == "http://127.0.0.1:8000/sessions"
    assert posted[-1][2]["workspace_path"] == str(fleet_env.tmp / "mac" / "patsa")
    assert any(c[1].endswith("/messages") for c in fleet_env.net.calls)


def test_question_then_no_goes_to_batata(fleet_env):
    overload_mac(fleet_env)
    q = fleet_env.client.post("/fleet/placements", json={"title": "y"}).json()
    assert q["status"] == "question" and q["question"]["host"] == "lenovo"
    assert q["question"]["fallback"] == "batata" and 170 < q["question"]["seconds_left"] <= 180
    assert "¿Lo corro en la Lenovo?" in q["question"]["text"]
    listed = fleet_env.client.get("/fleet/placements?status=question").json()
    assert [p["id"] for p in listed] == [q["id"]]
    res = fleet_env.client.post(f"/fleet/placements/{q['id']}/answer", json={"choice": "no", "by": "agente"}).json()
    assert res["status"] == "placed" and res["result"]["host"] == "batata"
    assert "rechazada por agente" in res["result"]["reason"]
    # responder otra vez no vuelve a crear nada
    again = fleet_env.client.post(f"/fleet/placements/{q['id']}/answer", json={"choice": "yes"}).json()
    assert again["result"]["host"] == "batata"
    assert sum(1 for c in fleet_env.net.calls if c[1].endswith("/sessions")) == 1


def test_question_timeout_goes_to_batata(fleet_env):
    overload_mac(fleet_env)
    q = fleet_env.client.post("/fleet/placements", json={"title": "z"}).json()

    def expire(data):
        for p in data["items"]:
            p["question"]["deadline"] = time.time() - 1
    fleet_env.fleet.placements.update(expire)
    res = fleet_env.client.get(f"/fleet/placements/{q['id']}").json()
    assert res["status"] == "placed" and res["result"]["host"] == "batata"
    assert res["answer"]["choice"] == "timeout" and "sin respuesta en 3 min" in res["result"]["reason"]


def test_yes_for_4h_goes_to_lenovo_and_is_remembered(fleet_env):
    overload_mac(fleet_env)
    q = fleet_env.client.post("/fleet/placements", json={"title": "a"}).json()
    res = fleet_env.client.post(f"/fleet/placements/{q['id']}/answer", json={"choice": "yes_4h"}).json()
    assert res["result"]["host"] == "lenovo" and "por 4 h" in res["result"]["reason"]
    assert any(c[1].endswith("/fleet/preferences") for c in fleet_env.net.calls)
    nxt = fleet_env.client.post("/fleet/placements", json={"title": "b"}).json()
    assert nxt["status"] == "placed" and nxt["result"]["host"] == "lenovo"


def test_lenovo_offline_goes_straight_to_batata(fleet_env):
    overload_mac(fleet_env)
    fleet_env.net.status["lenovo"] = None
    res = fleet_env.client.post("/fleet/placements", json={"title": "c"}).json()
    assert res["status"] == "placed" and res["result"]["host"] == "batata"
    assert "Lenovo no responde" in res["result"]["reason"]


def test_host_without_the_folder_is_skipped(fleet_env):
    ws = "/home/u/Documents/Projects/solo-lenovo"
    res = fleet_env.client.post("/fleet/placements", json={"workspace_path": ws, "origin_host": "lenovo"}).json()
    # la Mac no tiene la carpeta; Batata sí: la Lenovo no se pregunta porque Batata puede
    assert res["decision"]["ask"] == "lenovo" and res["question"]["fallback"] == "batata"
    fleet_env.net.no_folder.add("batata")
    only = fleet_env.client.post("/fleet/placements", json={"workspace_path": ws, "origin_host": "lenovo"}).json()
    assert only["status"] == "placed" and only["result"]["host"] == "lenovo"
    assert "sólo Lenovo tiene la carpeta" in only["result"]["reason"]
    assert fleet_env.client.get(f"/fleet/path?path={fleet_env.tmp}").json() == {"exists": True}


def test_overview_merges_sessions_and_marks_placement(fleet_env):
    res = fleet_env.client.post("/fleet/placements", json={"title": "x"}).json()
    fleet_env.fleet.invalidate()
    view = fleet_env.client.get("/fleet/overview").json()
    assert view["self"] == "mac" and [h["name"] for h in view["hosts"]] == ORDER
    hosts_seen = {s["host"] for s in view["sessions"]}
    assert hosts_seen == {"mac", "lenovo", "batata"}
    lenovo = next(s for s in view["sessions"] if s["host"] == "lenovo")
    assert lenovo["running"] is True and lenovo["app_url"] == "https://lenovo.ts.net"
    assert res["result"]["session_id"]


# ------------------------------------------------------------------ espejo y continuidad
def _mirror_payload(ws, text, active=True):
    return {"origin": "lenovo", "sessions": [{
        "id": "chat-1", "title": "Arreglo", "workspace_path": ws, "active": active,
        "provider_session_id": "claude:d6380de0-feac-40f5-af6f-bd08fb15fa11", "model": "claude-opus-5-5",
        "transcript_sha": fs.sha256(text), "transcript_gz_b64": fs.pack_text(text)}]}


def test_mirror_then_monitor_adopts_on_mac_once(fleet_env, monkeypatch):
    mac_root = fleet_env.tmp / "Users" / "u" / "Projects"
    (mac_root / "patsa").mkdir(parents=True)
    hosts = json.loads(json.dumps(HOSTS))
    hosts["mac"]["projects_root"] = str(mac_root)
    (fleet_env.tmp / "hosts.json").write_text(json.dumps({"hosts": hosts, "fleet_key": TEST_KEY}))
    src_ws = "/home/u/Documents/Projects/patsa"
    text = json.dumps({"cwd": src_ws, "msg": "hola"}) + "\n"
    r = fleet_env.client.post("/fleet/mirror", json=_mirror_payload(src_ws, text)).json()
    assert r["transcripts"] == 1
    assert fleet_env.client.get("/fleet/mirror/lenovo/hashes").json() == {
        "chat-1": {"sha": fs.sha256(text), "size": len(text.encode())}}
    # la Lenovo deja de responder: primera pasada marca el corte, sin adoptar
    fleet_env.net.status["lenovo"] = None
    first = fleet_env.fleet.monitor_pass()
    assert first["actions"] == []

    def backdate(data):
        data["hosts"]["lenovo"]["down_since"] = time.time() - 400
    fleet_env.fleet.seen.update(backdate)
    second = fleet_env.fleet.monitor_pass()
    result = second["actions"][0]["result"]["results"][0]
    assert result["status"] == "adopted" and result["mode"] == "claude_resume"
    assert result["workspace_path"] == str(mac_root / "patsa")
    resumed = fleet_env.service.resumed[0]
    assert resumed.provider_session_id.startswith("claude:") and "(desde Lenovo)" in resumed.title
    written = (fs.claude_project_dir(str(mac_root / "patsa")) / "d6380de0-feac-40f5-af6f-bd08fb15fa11.jsonl").read_text()
    assert str(mac_root / "patsa") in written and src_ws not in written
    assert "CONTINUIDAD AUTOMÁTICA" in fleet_env.service.messages[0][1]
    # tercera pasada: no vuelve a adoptar
    third = fleet_env.fleet.monitor_pass()
    assert third["actions"] == []
    assert fleet_env.client.get("/fleet/adoptions?origin=lenovo").json()[0]["origin_session_id"] == "chat-1"


def test_simulated_outage_only_adopts_the_chosen_chats(fleet_env):
    mac_root = fleet_env.tmp / "mac"
    hosts = json.loads((fleet_env.tmp / "hosts.json").read_text())
    text = "{}\n"
    payload = _mirror_payload("/home/u/Documents/Projects/patsa", text)
    payload["sessions"].append({**payload["sessions"][0], "id": "chat-real",
                                "provider_session_id": None, "transcript_gz_b64": None, "transcript_sha": None})
    fleet_env.client.post("/fleet/mirror", json=payload)
    fleet_env.client.post("/fleet/simulate-down", json={"host": "lenovo", "minutes": 10, "only_sessions": ["chat-1"]})
    assert fleet_env.fleet.peer_status("lenovo") is None
    fleet_env.fleet.monitor_pass()
    # un espejo durante el corte simulado no borra el comienzo del corte
    fleet_env.client.post("/fleet/mirror", json={"origin": "lenovo", "sessions": []})

    def backdate(data):
        data["hosts"]["lenovo"]["down_since"] = time.time() - 400
    fleet_env.fleet.seen.update(backdate)
    res = fleet_env.fleet.monitor_pass()
    adopted = [r["origin_session_id"] for r in res["actions"][0]["result"]["results"]]
    assert adopted == ["chat-1"]
    assert str(mac_root / "patsa") == res["actions"][0]["result"]["results"][0]["workspace_path"]
    fleet_env.client.delete("/fleet/simulate-down/lenovo")
    assert fleet_env.fleet.peer_status("lenovo", fresh=True) is not None


def test_adopt_skips_missing_folder_and_idle_chats(fleet_env):
    text = "{}\n"
    fleet_env.client.post("/fleet/mirror", json=_mirror_payload("/home/u/Documents/Projects/nada", text))
    res = fleet_env.client.post("/fleet/adopt", json={"origin": "lenovo"}).json()
    assert res["results"][0]["status"] == "failed" and "no existe" in res["results"][0]["error"]
    fleet_env.client.post("/fleet/mirror", json=_mirror_payload("/x", text, active=False))
    assert fleet_env.client.post("/fleet/adopt", json={"origin": "lenovo"}).json()["results"] == []


def test_mirror_appends_only_the_new_tail(fleet_env):
    first = "uno\n"
    fleet_env.client.post("/fleet/mirror", json=_mirror_payload("/x", first))
    full = first + "dos\n"
    tail = {"origin": "lenovo", "sessions": [{
        "id": "chat-1", "active": True, "transcript_sha": fs.sha256(full), "transcript_offset": len(first),
        "transcript_append_gz_b64": fs.pack_text("dos\n")}]}
    assert fleet_env.client.post("/fleet/mirror", json=tail).json()["transcripts"] == 1
    stored = fs.mirror_dir("lenovo") / "chat-1.jsonl"
    assert stored.read_text() == full
    meta = json.loads((fs.mirror_dir("lenovo") / "chat-1.json").read_text())
    assert meta["title"] == "Arreglo" and meta["transcript_size"] == len(full)
    # un desfase se rechaza sin tocar lo guardado
    tail["sessions"][0]["transcript_offset"] = 1
    assert fleet_env.client.post("/fleet/mirror", json=tail).status_code == 409
    # un agregado con hash incorrecto se deshace
    bad = {"origin": "lenovo", "sessions": [{"id": "chat-1", "transcript_sha": "x" * 64,
           "transcript_offset": len(full), "transcript_append_gz_b64": fs.pack_text("tres\n")}]}
    assert fleet_env.client.post("/fleet/mirror", json=bad).status_code == 422
    assert stored.read_text() == full


def test_mirror_rejects_tampered_transcript(fleet_env):
    payload = _mirror_payload("/x", "uno\n")
    payload["sessions"][0]["transcript_sha"] = fs.sha256("otro")
    assert fleet_env.client.post("/fleet/mirror", json=payload).status_code == 422


def test_pack_roundtrip():
    assert fs.unpack_text(fs.pack_text("ñandú")) == "ñandú"
    assert gzip.decompress(base64.b64decode(fs.pack_text("a"))) == b"a"


# ------------------------------------------------------------------ registro local y clave
def test_peer_endpoints_require_the_fleet_key(fleet_env):
    anon, wrong = fleet_env.anon, TestClient(fleet_env.app, headers={fs.KEY_HEADER: "otra"})
    for method, path, body in [("get", "/fleet/status", None), ("get", "/fleet/peers", None),
                               ("get", "/fleet/path?path=/tmp", None),
                               ("get", "/fleet/placements?status=question", None),
                               ("post", "/fleet/mirror", {"origin": "lenovo", "sessions": []}),
                               ("get", "/fleet/mirror/lenovo/hashes", None),
                               ("post", "/fleet/adopt", {"origin": "lenovo"}),
                               ("get", "/fleet/adoptions", None),
                               ("post", "/fleet/preferences", {"remember": {"lenovo": 1}}),
                               ("post", "/fleet/overload", {"minutes": 1}),
                               ("post", "/fleet/simulate-down", {"host": "lenovo", "minutes": 1}),
                               ("post", "/fleet/monitor/pass", None)]:
        for client in (anon, wrong):
            res = getattr(client, method)(path, **({"json": body} if body is not None else {}))
            assert res.status_code == 403, (path, res.status_code)
    # lo que usa el front sigue abierto como el resto del Bridge
    assert anon.get("/fleet/overview?sessions=false").status_code == 200
    placed = anon.post("/fleet/placements", json={"title": "abierto"})
    assert placed.status_code == 201
    assert anon.get(f"/fleet/placements/{placed.json()['id']}").status_code == 200


def test_without_registry_the_bridge_works_alone(tmp_path, monkeypatch):
    for var in ("FLEET_HOSTS_FILE", "RELEVO_HOSTS_FILE", "FLEET_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("FLEET_REGISTRY", str(tmp_path / "no-existe" / "flota.json"))
    monkeypatch.setenv("HOME", str(tmp_path))
    app = FastAPI()
    assert fleet_routes.install_fleet(app, SimpleNamespace()) is None
    client = TestClient(app)
    assert client.get("/fleet/status").status_code == 404
    assert client.get("/fleet/overview").status_code == 404
    assert fs.registry_file() == tmp_path / "no-existe" / "flota.json"
    monkeypatch.delenv("FLEET_REGISTRY")
    assert fs.registry_file() == tmp_path / ".config" / "codex-bridge" / "flota.json"


def test_registry_without_key_disables_the_fleet(tmp_path, monkeypatch):
    path = tmp_path / "flota.json"
    path.write_text(json.dumps({"hosts": HOSTS}))
    monkeypatch.delenv("FLEET_KEY", raising=False)
    monkeypatch.setenv("FLEET_REGISTRY", str(path))
    monkeypatch.setenv("FLEET_STATE_DIR", str(tmp_path / "state"))
    assert fleet_routes.install_fleet(FastAPI(), SimpleNamespace()) is None


def test_http_json_sends_key_without_exposing_it_on_the_command_line(tmp_path, monkeypatch):
    path = tmp_path / "flota.json"
    path.write_text(json.dumps({"hosts": {}, "fleet_key": TEST_KEY}))
    monkeypatch.setenv("FLEET_REGISTRY", str(path))
    seen = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"ok": true}'

    def fake_urlopen(req, timeout):
        seen["header"] = req.get_header(fs.KEY_HEADER.capitalize())
        return Resp()

    monkeypatch.setattr(fs.urllib.request, "urlopen", fake_urlopen)
    real = fs.http_json
    assert real("GET", "http://peer/fleet/status") == {"ok": True}
    assert seen["header"] == TEST_KEY

    def fake_run(cmd, **kw):
        seen["argv"] = list(cmd)
        conf = cmd[cmd.index("-K") + 1]
        seen["conf"] = Path(conf).read_text()
        seen["conf_mode"] = Path(conf).stat().st_mode & 0o777
        return SimpleNamespace(returncode=0, stdout='{"ok": 1}\n200', stderr="")

    monkeypatch.setattr(fs.subprocess, "run", fake_run)
    assert real("GET", "http://peer/fleet/status", socks5="127.0.0.1:1055") == {"ok": 1}
    assert TEST_KEY not in " ".join(seen["argv"])
    assert TEST_KEY in seen["conf"] and seen["conf_mode"] == 0o600
    assert not Path(seen["argv"][seen["argv"].index("-K") + 1]).exists()
