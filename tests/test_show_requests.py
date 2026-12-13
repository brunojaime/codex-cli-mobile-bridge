import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api import show_request_routes
from backend.app.application.services.show_request_service import (
    DeliveryResult,
    ShowRequestConflict,
    ShowRequestError,
    ShowRequestForbidden,
    ShowRequestService,
)


class FakeMessages:
    def __init__(self, workspace):
        self.workspace = workspace
        self.submitted = []

    def get_session(self, session_id):
        if session_id != "s1":
            return None
        return SimpleNamespace(workspace_path=str(self.workspace), workspace_name="patsa")

    def submit_message(self, message, **kwargs):
        self.submitted.append((message, kwargs))


class FakeWhatsApp:
    configured = True

    def __init__(self, groups=("patsa",)):
        self.sent = []
        self.groups = groups

    def targets(self):
        return {"projects": {g: {"subject": g} for g in self.groups}}

    def send(self, *, to, text, documents, key):
        self.sent.append({"to": to, "text": text, "documents": documents, "key": key})
        return DeliveryResult("whatsapp_bruno" if to == "bruno" else "whatsapp_group", "sent", "ok")


class FakeEmail:
    configured = True

    def __init__(self):
        self.sent = []

    def send(self, *, to, subject, text, files):
        self.sent.append({"to": to, "subject": subject, "files": [f[0] for f in files]})
        return DeliveryResult("email", "sent", "x")


@pytest.fixture()
def env(tmp_path):
    workspace = tmp_path / "patsa"
    (workspace / "docs/mostrar").mkdir(parents=True)
    (workspace / "docs/mostrar/guia.png").write_bytes(b"png")
    targets = tmp_path / "show-targets.json"
    targets.write_text(json.dumps({"projects": {"patsa": {"clientName": "PATSA", "emails": ["cliente@example.com"]}}}))
    messages = FakeMessages(workspace)
    whatsapp, email = FakeWhatsApp(), FakeEmail()
    svc = ShowRequestService(
        messages, tmp_path / "shows.sqlite3", targets_file=targets, whatsapp=whatsapp, email=email,
        api_base_url="http://127.0.0.1:8000",
    )
    return SimpleNamespace(svc=svc, messages=messages, whatsapp=whatsapp, email=email, tmp=tmp_path)


def token_of(env, request_id):
    instruction = env.messages.submitted[-1][1]["execution_message"]
    assert f"/show-requests/{request_id}/deliver" in instruction
    return instruction.split("x-show-token: ")[1].split("'")[0]


def test_mostrame_crea_pedido_sin_ia_y_al_entregar_va_a_bruno(env):
    r = env.svc.create(session_id="s1", audience="me", forms=["parte", "video"], note="lo de extras")
    assert r["status"] == "working"
    display, kwargs = env.messages.submitted[0]
    assert display == "Mostrame · Parte, Video\nlo de extras"
    assert "Parte de tarea" in kwargs["execution_message"]
    done = env.svc.deliver(r["id"], token_of(env, r["id"]), summary="Listo", files=["docs/mostrar/guia.png"], links=[])
    assert done["status"] == "delivered"
    assert env.whatsapp.sent[0]["to"] == "bruno"
    assert env.whatsapp.sent[0]["documents"][0]["filename"] == "guia.png"
    assert env.email.sent == []
    with pytest.raises(ShowRequestConflict):
        env.svc.approve(r["id"], 1)


def test_mostrale_espera_aprobar_cada_iteracion_y_solo_entonces_va_al_cliente(env):
    r = env.svc.create(session_id="s1", audience="client", forms=["guia"])
    token = token_of(env, r["id"])
    v1 = env.svc.deliver(r["id"], token, summary="Versión 1", files=["docs/mostrar/guia.png"], links=[])
    assert v1["needsApproval"] and v1["latest"]["version"] == 1
    assert "para aprobar" in env.whatsapp.sent[-1]["text"]
    assert env.email.sent == []
    # Bruno sigue iterando: el siguiente mensaje recuerda volver a entregar.
    assert r["id"] in env.svc.pending_reminder("s1")
    v2 = env.svc.deliver(r["id"], token, summary="Versión 2", files=[], links=["https://patsa-dev.example.com/x"])
    assert [v["status"] for v in v2["versions"]] == ["superseded", "pending"]
    with pytest.raises(ShowRequestConflict):
        env.svc.approve(r["id"], 1)
    sent = env.svc.approve(r["id"], 2)
    assert sent["status"] == "sent"
    assert env.email.sent[0]["to"] == ["cliente@example.com"]
    assert env.whatsapp.sent[-1]["to"] == {"project": "patsa"}
    assert "Versión 2" in env.whatsapp.sent[-1]["text"]
    assert env.svc.approve(r["id"], 2)["status"] == "sent"  # idempotente
    assert len(env.email.sent) == 1
    assert env.svc.pending_reminder("s1") is None


def test_sin_grupo_ni_correos_no_envia_al_cliente_y_queda_fallido(env):
    env.whatsapp.groups = ()
    (env.tmp / "show-targets.json").write_text("{}")
    r = env.svc.create(session_id="s1", audience="both", forms=["video"])
    env.svc.deliver(r["id"], token_of(env, r["id"]), summary="x", files=[], links=[])
    out = env.svc.approve(r["id"], 1)
    assert out["status"] == "send_failed"
    assert {d["channel"]: d["status"] for d in out["latest"]["clientDelivery"]} == {"email": "skipped", "whatsapp_group": "skipped"}
    options = env.svc.options("s1")
    assert options["channels"]["client"]["whatsappGroup"] is False
    assert any("grupo" in m for m in options["channels"]["missing"])
    again = env.svc.retry_after_failure(r["id"])
    assert again["needsApproval"]


def test_validaciones(env):
    with pytest.raises(ShowRequestError):
        env.svc.create(session_id="s1", audience="client", forms=["parte"])  # parte es sólo para Bruno
    with pytest.raises(ShowRequestError):
        env.svc.create(session_id="s1", audience="otro", forms=["video"])
    r = env.svc.create(session_id="s1", audience="me", forms=["video"])
    with pytest.raises(ShowRequestForbidden):
        env.svc.deliver(r["id"], "malo", summary="x", files=[], links=[])
    token = token_of(env, r["id"])
    with pytest.raises(ShowRequestError):
        env.svc.deliver(r["id"], token, summary="x", files=["../../etc/passwd"], links=[])
    with pytest.raises(ShowRequestError):
        env.svc.deliver(r["id"], token, summary="x", files=[], links=["http://inseguro"])


def test_rutas(env, monkeypatch):
    app = FastAPI()
    app.include_router(show_request_routes.router)
    app.dependency_overrides[show_request_routes.service] = lambda: env.svc
    client = TestClient(app)
    opts = client.get("/show-requests/options", params={"session_id": "s1"}).json()
    assert [a["id"] for a in opts["audiences"]] == ["me", "both", "client"]
    assert opts["channels"]["client"]["whatsappGroup"] is True
    created = client.post("/show-requests", json={"session_id": "s1", "audience": "client", "forms": ["guia"]})
    assert created.status_code == 201
    rid = created.json()["id"]
    bad = client.post(f"/show-requests/{rid}/deliver", json={"summary": "x"}, headers={"x-show-token": "no"})
    assert bad.status_code == 403
    ok = client.post(f"/show-requests/{rid}/deliver", json={"summary": "x"}, headers={"x-show-token": token_of(env, rid)})
    assert ok.json()["needsApproval"] is True
    assert client.get("/show-requests", params={"session_id": "s1"}).json()["items"][0]["id"] == rid
    assert client.post(f"/show-requests/{rid}/approve", json={"version": 1}).json()["status"] == "sent"
