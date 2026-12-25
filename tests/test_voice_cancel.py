"""Bruno cancela en la charla algo que esperaba su decisión: se cierra, no lanza nada y no vuelve a salir (falla f8e93161f75)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.app.application.services.voice_delegation_service import is_bare_cancellation, is_cancellation, is_explicit_order
from backend.app.api.routes import _voice_mode_service, get_container
from backend.app.main import create_app
from backend.app.infrastructure.config.settings import Settings
from fastapi.testclient import TestClient
from backend.app.application.services.role_connectors import BridgeConnector
from backend.app.budget.governor import STUCK
from backend.app.novelties.fixes import ASK, LEFT
from tests.test_fixes import Shop
from tests.test_voice_delegation import _launch, _setup

# Lo que dijo Bruno el 25/12/2026, textual.
REAL = "cancelar en esas dos apps eso. no esta pendiente y no preguntes mas sobre estas. ya esta completo el tema y lo dejamos como esta"


@pytest.fixture
def team(tmp_path: Path):
    clock = [datetime(2026, 12, 25, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    children = [_launch(voice, bridge, p, f"Cambiar el administrador en {p}") for p in ("rd-gestion-hse", "sureste")]
    for child in children:
        bridge.finish(child, "DECISIÓN: ¿Saco el acceso viejo?")
    delegation.refresh()
    ids = [next(d["id"] for d in delegation.board() if d["session_id"] == c) for c in children]

    def say(text: str, role: str = "Encargado") -> None:
        clock[0] += timedelta(minutes=1)
        turn = voice.submit_text(f"{role}, {text}")
        bridge.finish(turn.session_id, "Entendido.")
    return SimpleNamespace(voice=voice, delegation=delegation, bridge=bridge, clock=clock, ids=ids, say=say)


def _state(team, id: str) -> dict:
    return next(d for d in team.delegation.board() if d["id"] == id)


def test_the_real_case_closes_both_from_another_role_and_launches_nothing(team) -> None:
    team.say(REAL, "Ingeniera")
    sent = len(team.bridge.submitted)
    # Lo que pasaba: el único camino pedía una orden de ejecutar.
    with pytest.raises(PermissionError):
        team.voice.message_execution(team.ids[0], "Bruno canceló.", role_id="ingeniera")
    for id in team.ids:
        out = team.voice.cancel_execution(id, role_id="ingeniera")
        assert out["cancelled"] and out["called_off"] and out["status_text"] == "cancelado por Bruno" and out["question"] is None
        assert team.voice.cancel_execution(id, role_id="ingeniera")["called_off"]  # Repetirlo no cambia nada.
    assert len(team.bridge.submitted) == sent and not team.bridge.steered
    for _ in range(3):  # Ni la vuelta siguiente ni un reinicio la vuelven a abrir.
        team.clock[0] += timedelta(hours=1)
        assert team.delegation.refresh() == []
        assert team.delegation.results() == [] and sum(team.delegation.pending_by_role().values()) == 0
        data = team.delegation._load()
        assert team.delegation.briefing.items(data) == []


def test_bruno_can_take_it_up_again(team) -> None:
    team.say("cancelá lo de RD")
    team.voice.cancel_execution(team.ids[0])
    team.say("dale, retomá lo de RD, mandalo")
    team.voice.message_execution(team.ids[0], "Seguí.")
    assert _state(team, team.ids[0])["status"] == "trabajando"
    team.bridge.finish(_state(team, team.ids[0])["session_id"], "DECISIÓN: ¿Uso la cuenta nueva?")
    assert [r["kind"] for r in team.delegation.refresh()] == ["decision"]
    assert not _state(team, team.ids[0])["called_off"]


def test_without_a_cancellation_nothing_closes(team) -> None:
    for said in ("¿qué falta en RD?", "no, dejalo para después", "no lo canceles", "dale, mandalo", "que el cliente pueda cancelar el turno"):
        team.say(said)
        with pytest.raises(PermissionError):
            team.voice.cancel_execution(team.ids[0])
        assert _state(team, team.ids[0])["status"] == "esperando_decision"
    # La canceló hablando con otro rol: no vale para el que no la escuchó.
    team.say("cancelá lo de RD", "Ingeniera")
    with pytest.raises(PermissionError):
        team.voice.cancel_execution(team.ids[0], role_id="encargado")


def test_a_bare_cancel_needs_to_know_which(team) -> None:
    team.say("cancelalo")
    with pytest.raises(PermissionError, match="no dice cuál"):
        team.voice.cancel_execution(team.ids[0])
    result = next(r for r in team.delegation.results() if r["delegation_id"] == team.ids[0])
    turn = team.voice.open_result(result["id"], via="manual")
    team.bridge.finish(turn.session_id, "¿Saco el acceso viejo de RD?")
    team.say("no, cancelalo")
    with pytest.raises(PermissionError, match="no dice cuál"):
        team.voice.cancel_execution(team.ids[1])
    assert team.voice.cancel_execution(team.ids[0])["called_off"]
    with pytest.raises(PermissionError, match="no dice cuál"):  # El mismo «cancelalo» no cierra otra.
        team.voice.cancel_execution(team.ids[1])


def test_only_what_waits_for_a_decision(team) -> None:
    child = _launch(team.voice, team.bridge, "patsa", "Subir la portada de PATSA")
    running = next(d["id"] for d in team.delegation.board() if d["session_id"] == child)
    team.say("cancelá lo de PATSA")
    with pytest.raises(ValueError, match="no espera una decisión"):
        team.voice.cancel_execution(running)
    assert _state(team, running)["status"] == "trabajando"
    with pytest.raises(ValueError):
        team.voice.cancel_execution("nohay")


def test_one_from_another_computer_stays_closed(team) -> None:
    at = team.clock[0].isoformat()
    board = [{"id": "r1", "project": "patsa", "project_name": "PATSA", "kind": "project", "role": "encargado", "request": "Cambiar algo", "session_id": "x",
              "status": "esperando_decision", "question": "¿Lo paso?", "summary": None, "clients": [], "created_at": at, "updated_at": at}]
    results = [{"id": "n1", "delegation_id": "r1", "session_id": "x", "project_name": "PATSA", "role_id": "encargado", "kind": "decision",
                "summary": "¿Lo paso?", "content": "¿Lo paso?", "created_at": at, "seen_at": None}]
    team.delegation.import_remote("lenovo", "Lenovo", board=board, results=results)
    team.say("cancelá lo de PATSA")
    team.voice.cancel_execution("r1")
    # Allá se marca vista y acá no vuelve.
    assert team.delegation.import_remote("lenovo", "Lenovo", board=board, results=results) == ["n1"]
    assert _state(team, "r1")["called_off"] and all(r["delegation_id"] != "r1" for r in team.delegation.results())


def test_the_connector_stops_listing_it(team) -> None:
    team.say("cancelá lo de RD")
    team.voice.cancel_execution(team.ids[0])
    read = BridgeConnector(team.delegation).read({}).data
    assert [e["id"] for e in read["esperan_decision"]] == [team.ids[1]]
    assert all(e["id"] != team.ids[0] for e in read["detenidas"] + read["otros_resultados_sin_ver"])


def test_a_fault_whose_question_was_cancelled_stops_asking(tmp_path: Path) -> None:
    shop = Shop(tmp_path)
    id = shop.report()["id"]
    shop.step()
    work = shop.row(id)["delegation"]
    shop.done(work, "DECISIÓN: ¿Lo dejo como está?")
    shop.step()
    shop.step()
    assert shop.row(id)["state"] == ASK
    shop.delegation.call_off(work)
    shop.step()
    assert shop.row(id)["state"] == LEFT and shop.governor.state(shop.row(id)["work"]) == STUCK


def test_words() -> None:
    for said in (REAL, "cancelá eso", "Cancelalo.", "no, cancelalas", "ok, cancelá lo del catálogo", "No me preguntes más por eso", "esas dos cancelalas",
                 "Bueno, descartalo", "ya lo hice yo, cancelalo"):
        assert is_cancellation(said), said
    for said in ("", "sí", "no", "dejalo para mañana", "¿lo cancelo?", "no lo canceles", "todavía no canceles nada", "agregá un botón para cancelar turnos",
                 "el cliente canceló el turno", "mandalo"):
        assert not is_cancellation(said), said
    assert is_bare_cancellation("no, cancelalo") and is_bare_cancellation("cancelá eso")
    assert not is_bare_cancellation(REAL) and not is_bare_cancellation("cancelá lo de RD") and not is_bare_cancellation("cancelá las dos")
    assert not is_explicit_order(REAL)  # El control de las órdenes sigue igual.


def test_api(tmp_path: Path) -> None:
    (tmp_path / "projects" / "nienfos-platform").mkdir(parents=True)
    app = create_app(Settings(
        projects_root=str(tmp_path / "projects"), codex_workdir=str(tmp_path / "projects" / "nienfos-platform"), chat_store_backend="memory",
        bridge_environment="dev", audio_transcription_backend="disabled", voice_mode_state_path=str(tmp_path / "voice.json"),
        voice_mode_delegation_state_path=str(tmp_path / "delegations.json"), voice_mode_summary_model=None))
    client, voice = TestClient(app), _voice_mode_service(app.dependency_overrides[get_container]())
    delegation = voice.delegation
    at = datetime.now(timezone.utc).isoformat()
    delegation.import_remote("lenovo", "Lenovo", results=[], board=[{
        "id": "r1", "project": "rd", "project_name": "RD", "kind": "project", "role": "encargado", "request": "Cambiar algo", "session_id": "x",
        "status": "esperando_decision", "question": "¿Lo paso?", "summary": None, "clients": [], "created_at": at, "updated_at": at}])
    assert client.post("/voice/executions/r1/cancel", json={"role": "encargado"}).status_code == 409  # Nadie lo canceló.
    assert client.post("/voice/executions/r1/cancel", json={"role": "nadie"}).status_code == 422
    assert client.post("/voice/executions/nohay/cancel", json={}).status_code == 422
    voice._last_bruno_words = lambda _s: "cancelá lo de RD"
    voice._role_session_for = lambda _r: (SimpleNamespace(id="encargado"), "s")
    out = client.post("/voice/executions/r1/cancel", json={"role": "encargado"})
    assert out.status_code == 200 and out.json()["called_off"]
    assert client.get("/voice/results").json()["pending"] == 0
    assert client.get("/voice/board").json()["items"][0]["status_text"] == "cancelado por Bruno"
