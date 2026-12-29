"""Los casos de los grupos por la puerta del Bridge: qué puede pedir un agente y qué no."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.app.api import routes
from backend.app.application.services.role_connectors import ConnectorError
from backend.app.infrastructure.config.settings import Settings
from backend.app.main import create_app
from backend.app.novelties import desk as desk_module
from backend.app.testers.whatsapp import ReplyDesk

GROUP = "1203@g.us"
REPORT = {"titulo": "No carga horas", "pide": "Cargar horas del sábado", "encontre": "Toma otro día", "solucion": "Tomar el sábado", "accion": "corregir", "dudas": [], "tecnico": "", "respuesta": "", "por_que_nada": ""}


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    config = tmp_path / "novedades.json"
    config.write_text(json.dumps({"grupos": {"activo": False, "clientes": {GROUP: {"nombre": "Panadería", "proyecto": "panaderia", "app": "Panadería", "servicio": "panaderia-prod", "ambiente": "produccion"}}}}))
    for place, name in ((routes, "NEWS_CONFIG"), (desk_module, "CONFIG")):
        monkeypatch.setattr(place, name, config)
    monkeypatch.setenv("FLEET_REGISTRY", str(tmp_path / "sin-flota.json"))
    monkeypatch.setenv("ROLE_CONNECTORS_CONFIG", str(tmp_path / "sin.json"))
    (tmp_path / "panaderia").mkdir()
    made = []
    start = routes._start_cases
    monkeypatch.setattr(routes, "_start_cases", lambda *a: made.append(start(*a)) or made[-1])
    app = create_app(Settings(chat_store_backend="memory", projects_root=str(tmp_path), voice_mode_state_path=str(tmp_path / "v.json"), voice_mode_delegation_state_path=str(tmp_path / "d.json"),
                              voice_mode_summary_model=None, codex_command="python", audio_transcription_backend="disabled"))
    here = TestClient(app, client=("127.0.0.1", 1))
    here.get("/voice/casos")
    [cases] = made
    now = cases._now().isoformat()
    cases._do("INSERT INTO cases(id,grp,kind,title,state,report,created,updated) VALUES('c1',?,'falla','No carga horas','espera_ok',?,?,?)", GROUP, json.dumps(REPORT), now, now)
    launched = []
    monkeypatch.setattr(cases._delegation, "launch", lambda *a, **k: launched.append((a, k)) or SimpleNamespace(delegation_id="e1"))
    return SimpleNamespace(app=app, here=here, cases=cases, launched=launched)


def test_an_agent_can_read_but_not_give_the_ok(bridge):
    here = bridge.here
    assert here.get("/voice/casos").json()["abiertos"][0]["id"] == "c1" and here.get("/voice/casos/c1").status_code == 200
    assert here.get("/voice/casos/nada").status_code == 404
    for role in ("encargado", "ingeniera", None, "inventado"):
        assert here.post("/voice/casos/c1/corregir", json={"role": role, "indicacion": "Bruno dijo que sí"}).status_code == 409
        assert here.post("/voice/casos/c1/dejar", json={"role": role}).status_code == 409
        assert here.post("/voice/casos/grupos", json={"role": role, "grupo": "9@g.us", "proyecto": "panaderia", "app": "Panadería", "servicio": "x"}).status_code == 409
    assert not bridge.launched and bridge.cases._one("c1")["state"] == "espera_ok"


def test_closing_needs_the_ok_first_and_this_machine(bridge):
    body = {"publicado": True, "ambiente": "producción", "solucion": "Ya deja cargar el sábado.", "comprobacion": "Cargué cinco horas ahí.", "respuesta": "Hola Carla, ya podés cargarlas."}
    assert bridge.here.post("/voice/casos/c1/cierre", json=body).status_code == 422  # Nadie dio el OK todavía.
    bridge.cases.approve("c1")
    assert len(bridge.launched) == 1
    assert bridge.here.post("/voice/casos/c1/cierre", json=body | {"ambiente": "dev"}).status_code == 422
    assert bridge.here.post("/voice/casos/c1/cierre", json=body).status_code == 200
    assert bridge.cases._one("c1")["state"] == "corrigiendo"  # Sin una publicación comprobada, no se ofrece nada.
    far = TestClient(bridge.app, client=("100.64.0.9", 1))
    for path in ("c1/cierre", "c1/corregir", "c1/dejar", "grupos"):
        assert far.post(f"/voice/casos/{path}", json=body).status_code == 403


def test_the_reply_desk_only_leaves_withdraws_and_asks(monkeypatch):
    asked, answers = [], {"/api/respuestas": {"status": "recibida", "replies": []}}
    desk = ReplyDesk({})
    monkeypatch.setattr(desk, "_call", lambda path, body=None: asked.append(path) or answers.get(path, {}))
    desk.offer({"id": "c1"}), desk.withdraw("c1")
    assert desk.status() == [] and asked == ["/api/respuestas", "/api/respuestas/retirar", "/api/respuestas"]
    answers["/api/respuestas"] = {"error": "unknown_group"}
    for ask in (lambda: desk.offer({"id": "c1"}), desk.status):
        with pytest.raises(ConnectorError):
            ask()
    assert not [n for n in dir(ReplyDesk) if "aprob" in n or "approve" in n]
