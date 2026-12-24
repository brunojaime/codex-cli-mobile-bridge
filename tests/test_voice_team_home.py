"""Un solo Equipo: la casa trae los pendientes de otro Bridge y contesta allá."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.application.services import fleet_service as fs
from backend.app.application.services import voice_team_home as home
from backend.app.application.services.voice_delegation_service import DelegationService
from backend.app.application.services.voice_mode_service import VoiceModeService
from backend.app.infrastructure.config.settings import Settings
from backend.app.main import create_app
from tests.test_voice_delegation import WORKSPACES, FakeBridge

START = datetime(2026, 12, 22, 18, 0, tzinfo=timezone.utc)


# -- quién es la casa -----------------------------------------------------------

def _registry(tmp_path: Path, monkeypatch, me: str, **fleet) -> None:
    path = tmp_path / "flota.json"
    path.write_text(json.dumps({
        "hosts": {
            "mac": {"label": "Mac", "tailnet_bridge": "http://mac:8000"},
            "lenovo": {"label": "Lenovo", "tailnet_bridge": "http://lenovo:8000"},
        },
        "fleet": {"order": ["mac", "lenovo"], **fleet},
    }))
    monkeypatch.setenv("FLEET_REGISTRY", str(path))
    monkeypatch.setenv("FLEET_SELF_HOST", me)


def test_each_bridge_declares_whether_equipo_lives_there(tmp_path, monkeypatch) -> None:
    client = TestClient(create_app(Settings(
        chat_store_backend="memory", projects_root=str(tmp_path),
        voice_mode_state_path=str(tmp_path / "v.json"),
        voice_mode_delegation_state_path=str(tmp_path / "d.json"),
    )))
    _registry(tmp_path, monkeypatch, "mac", team_host="mac", team_sources=["lenovo", "mac"])
    assert client.get("/voice/team").json() == {
        "home": True, "host": "mac", "label": "Mac", "home_host": "mac", "home_label": "Mac"}
    assert [t.host for t in home.team_sources()] == ["lenovo"]
    monkeypatch.setenv("FLEET_SELF_HOST", "lenovo")
    other = client.get("/voice/team").json()
    assert (other["home"], other["label"], other["home_label"]) == (False, "Lenovo", "Mac")
    assert home.team_sources() == []  # Sólo la casa trae pendientes.
    # Un Bridge solo, sin flota, es su propia casa.
    monkeypatch.setenv("FLEET_REGISTRY", str(tmp_path / "no.json"))
    assert client.get("/voice/team").json()["home"] is True
    assert home.team_sources() == []


# -- el otro equipo, de mentira ---------------------------------------------------

class FakeTeam:
    host = "lenovo"
    label = "Lenovo"

    def __init__(self) -> None:
        self.items: list[dict] = []
        self.notices: list[dict] = []
        self.lines: dict[str, list[dict]] = {}
        self.sent: dict[str, dict] = {}
        self.jobs: dict[str, dict] = {}
        self.seen: list[str] = []
        self.down = False
        self.all_asked = 0

    def _up(self) -> None:
        if self.down:
            raise fs.FleetHttpError("timed out")

    def board(self):
        self._up()
        return [dict(i) for i in reversed(self.items)]

    def results(self, *, include_seen=False):
        self._up()
        self.all_asked += include_seen
        return [dict(n) for n in self.notices if include_seen or not n["seen_at"]]

    def chats(self):
        self._up()
        return self.lines

    def mark_seen(self, result_id):
        self._up()
        self.seen.append(result_id)
        for n in self.notices:
            if n["id"] == result_id:
                n["seen_at"] = "x"

    def deliver(self, key, session_id, text):
        self._up()
        if key not in self.sent:
            self.sent[key] = {"session": session_id, "text": text}
            self.jobs[f"job-{key}"] = {"status": "running", "response": None}
        return self.delivery(key)

    def delivery(self, key):
        self._up()
        return {"id": key, "state": "accepted", "error": None, "job": {"job_id": f"job-{key}"}}

    def job(self, job_id):
        self._up()
        return self.jobs[job_id]

    # armado
    def execution(self, eid, status, *, role="encargado", at="2026-12-22T17:00:00+00:00", question=None):
        self.items = [i for i in self.items if i["id"] != eid]
        self.items.append({
            "id": eid, "project": "sureste", "project_name": "Sureste", "kind": "project",
            "role": role, "request": "pedido", "session_id": f"s-{eid}", "status": status,
            "status_text": status, "done": status == "terminado", "summary": None,
            "question": question, "clients": [], "created_at": at, "updated_at": at})

    def notice(self, nid, eid, kind, content, *, role="encargado", seen=False,
               at="2026-12-22T17:00:00+00:00"):
        self.notices.append({
            "id": nid, "delegation_id": eid, "session_id": f"s-{eid}", "project_name": "Sureste",
            "role_id": role, "kind": kind, "done": kind == "finished", "speech": content,
            "summary": content, "request": "pedido", "content": content, "created_at": at,
            "announced_at": at, "seen_at": at if seen else None})


class Home:
    def __init__(self, tmp_path: Path, summary=None) -> None:
        self.clock = [START]
        self.bridge = FakeBridge(WORKSPACES)
        self.delegation = DelegationService(
            message_service=self.bridge, state_path=str(tmp_path / "d.json"),
            platform_workspace="/ws/nienfos-platform", now=lambda: self.clock[0])
        self.voice = VoiceModeService(
            message_service=self.bridge, transcribe=lambda *a, **k: "",
            state_path=str(tmp_path / "v.json"), now=lambda: self.clock[0],
            delegation=self.delegation, summary_model=summary)
        self.team = FakeTeam()
        self.adopted: list[dict] = []
        self.ticks = [0.0]
        self.sync = home.TeamSourceSync(
            delegation=self.delegation, voice=self.voice, sources=lambda: [self.team],
            adoptions=lambda: self.adopted, clock=lambda: self.ticks[0], sleep=lambda s: None)

    def run(self, minutes: float = 1) -> None:
        self.clock[0] += timedelta(minutes=minutes)
        self.ticks[0] += minutes * 60
        self.sync.run()


@pytest.fixture
def h(tmp_path: Path) -> Home:
    return Home(tmp_path)


def test_pending_from_the_other_machine_shows_once_with_its_origin(h: Home) -> None:
    h.team.execution("old", "terminado")
    h.team.notice("n-old", "old", "finished", "viejo", seen=True)
    h.team.execution("run", "trabajando", role="ingeniera")
    h.team.execution("fin", "terminado")
    h.team.notice("n-fin", "fin", "finished", "listo")
    # La decisión ya se la habían mostrado allá, pero sigue sin contestar.
    h.team.execution("dec", "esperando_decision", role="ingeniera", question="¿Sigo?")
    h.team.notice("n-dec", "dec", "decision", "DECISIÓN: ¿Sigo?", role="ingeniera", seen=True)
    for _ in range(3):
        h.run()
    results = h.delegation.results()
    assert {(r["id"], r["origin_label"]) for r in results} == {("n-fin", "Lenovo"), ("n-dec", "Lenovo")}
    assert {i["id"] for i in h.delegation.board()} == {"run", "fin", "dec"}
    # Sureste es un cliente: allá los tenía la Ingeniera y acá llegan al Encargado.
    assert h.delegation.pending_by_role() == {"encargado": 2, "vendedora": 0, "tesorero": 0, "ingeniera": 0}
    assert "corre en la Lenovo" in h.delegation.board_context("encargado")
    # Se anuncia sólo lo que Bruno no vio; lo otro queda en la lista.
    notice = h.delegation.next_notice()
    assert notice["id"] == "n-fin" and "de la Lenovo" in notice["speech"]
    h.delegation.ack_notice("n-fin")
    assert h.delegation.next_notice() is None
    assert h.team.all_asked == 1  # El historial completo se pide sólo cuando falta.
    assert h.team.sent == {}  # Traer no le escribe a ningún chat.
    assert h.bridge.submitted == []  # Ni lanza nada acá.


def test_decision_whose_text_is_gone_still_shows_the_question(h: Home) -> None:
    h.team.execution("dec", "esperando_decision", question="¿Sigo?")
    h.run()
    h.run()
    [result] = h.delegation.results()
    assert result["kind"] == "decision" and result["content"] == "¿Sigo?"


def test_the_answer_reaches_the_original_execution_and_its_result_comes_back(h: Home) -> None:
    h.team.execution("dec", "esperando_decision", question="¿Sigo?")
    h.team.notice("n-dec", "dec", "decision", "DECISIÓN: ¿Sigo?")
    h.run()
    turn = h.voice.open_result("n-dec", text="¿Qué opinás?")
    assert "corre en la Lenovo" in h.bridge.submitted[-1]["exec"]
    assert "/voice/executions/dec/message" in h.bridge.submitted[-1]["exec"]
    # La misma barrera de siempre: una pregunta no es una orden.
    with pytest.raises(PermissionError):
        h.voice.message_execution("dec", "seguí", role_id="encargado")
    assert h.team.sent == {}
    h.bridge.finish(turn.session_id, "¿Se lo mando?")
    h.voice.submit_text("Sí, mandalo", forced_role_id="encargado")
    out = h.voice.message_execution("dec", "seguí", role_id="encargado")
    assert "Lenovo" in out["speech"]
    [sent] = h.team.sent.values()
    assert sent["session"] == "s-dec" and "Bruno dice: seguí" in sent["text"]
    assert h.delegation.get("dec")["status"] == "trabajando"
    h.run()
    assert h.team.seen == ["n-dec"]  # Allá tampoco queda sin ver.
    assert h.delegation.get("dec")["status"] == "trabajando"
    # Termina: el resultado llega una vez, aunque allá también lo anoten.
    done = "Listo.\nPARA BRUNO: quedó.\nEJECUCIÓN: TERMINADA"
    [job] = h.team.jobs.values()
    job.update(status="completed", response=done)
    h.run()
    h.team.execution("dec", "terminado", at="2026-12-22T19:30:00+00:00")
    h.team.notice("n-2", "dec", "finished", done, at="2026-12-22T19:30:00+00:00")
    h.run()
    h.run()
    [result] = h.delegation.results()
    assert result["kind"] == "finished" and result["origin_label"] == "Lenovo"
    assert h.delegation.get("dec")["status"] == "terminado"
    h.delegation.mark_result_seen(result["id"])
    h.run()
    assert h.team.seen == ["n-dec", "n-2"]
    h.run()
    assert h.delegation.results() == []


def test_a_late_board_does_not_undo_a_result_already_here(h: Home) -> None:
    h.team.execution("dec", "esperando_decision", question="¿Sigo?")
    h.team.notice("n-dec", "dec", "decision", "DECISIÓN: ¿Sigo?")
    h.run()
    h.delegation.forward("dec", "dale")
    h.team.execution("dec", "trabajando", at=h.clock[0].isoformat())
    [job] = h.team.jobs.values()
    job.update(status="completed", response="PARA BRUNO: quedó.\nEJECUCIÓN: TERMINADA")
    h.run()
    assert h.delegation.get("dec")["status"] == "terminado"
    assert len(h.delegation.results()) == 1


def test_nothing_is_lost_nor_repeated_while_the_other_machine_is_off(h: Home) -> None:
    h.team.execution("dec", "esperando_decision", question="¿Sigo?")
    h.team.notice("n-dec", "dec", "decision", "DECISIÓN: ¿Sigo?")
    h.run()
    h.team.down = True
    h.run()
    assert len(h.delegation.results()) == 1
    with pytest.raises(ValueError, match="no responde"):
        h.delegation.forward("dec", "dale")
    # Sigue pendiente, y el reintento usa el mismo envío.
    assert h.delegation.get("dec")["status"] == "esperando_decision"
    assert len(h.delegation.results()) == 1
    h.team.down = False
    h.delegation.forward("dec", "dale")
    assert len(h.team.sent) == 1


def test_an_answer_given_on_the_other_machine_leaves_the_list(h: Home) -> None:
    h.team.execution("dec", "esperando_decision", question="¿Sigo?")
    h.team.notice("n-dec", "dec", "decision", "DECISIÓN: ¿Sigo?")
    h.run()
    h.team.execution("dec", "trabajando", at="2026-12-22T18:30:00+00:00")
    h.run()
    assert h.delegation.results() == []


def test_archived_here_never_comes_back(h: Home) -> None:
    h.team.execution("fin", "terminado")
    h.team.notice("n-fin", "fin", "finished", "listo")
    h.run()
    h.delegation.mark_result_seen("n-fin")
    data = h.delegation._load()
    data["notices"], data["delegations"] = [], []  # Lo barrió el tope de la lista.
    h.delegation._save(data)
    h.run()
    h.run()
    assert h.delegation.results() == []


def test_a_chat_adopted_here_becomes_local(h: Home) -> None:
    h.team.execution("run", "trabajando")
    h.run()
    session = h.bridge.create_session(title="x", workspace_path="/ws/sureste")
    h.adopted.append({"origin": "lenovo", "origin_session_id": "s-run", "session_id": session.id})
    h.team.down = True
    h.run()
    h.delegation.forward("run", "seguí")
    assert h.bridge.submitted[-1]["session_id"] == session.id


# -- la charla de cada rol ----------------------------------------------------------

def _line(bruno: bool, text: str, *, job="j1", options=(), at="2026-12-22T17:59:00+00:00") -> dict:
    return {"from_bruno": bruno, "text": text, "status": "completed", "job_id": job,
            "notice_id": None, "at": at, "options": list(options), "session_id": "rs"}


def test_each_role_knows_what_was_said_on_the_other_machine(tmp_path: Path) -> None:
    asked: list[str] = []

    def summary(system, prompt, timeout):
        asked.append(prompt)
        return "Hablaron: la reunión. Sin contestar: si la pide."

    h = Home(tmp_path, summary)
    h.team.lines = {"vendedora": [
        _line(True, "¿A quién se lo pido?"),
        _line(False, "Al asistente. ¿Lo mando?", options=["Sí, mandalo", "No"]),
    ]}
    h.run()
    h.run()
    assert len(asked) == 1 and "Sí, mandalo | No" in asked[0]
    h.voice.submit_text("hola", forced_role_id="vendedora")
    first = h.bridge.submitted[-1]
    assert "Lo que Bruno charló con vos en la Lenovo" in first["exec"]
    assert "Sin contestar: si la pide" in first["exec"]
    h.bridge.finish(first["session_id"], "hola")
    h.voice.submit_text("otra", forced_role_id="vendedora")
    assert "en la Lenovo, hasta" not in h.bridge.submitted[-1]["exec"]  # Una vez.
    h.voice.submit_text("hola", forced_role_id="tesorero")
    assert "en la Lenovo, hasta" not in h.bridge.submitted[-1]["exec"]
    # La pregunta sin contestar es un pendiente de ese rol.
    [pending] = h.delegation.results(role_id="vendedora")
    assert pending["kind"] == "question" and pending["origin_label"] == "Lenovo"
    h.voice.open_result(pending["id"], text="Sí, mandalo")
    opened = h.bridge.submitted[-1]["exec"]
    assert "No hay ninguna ejecución corriendo" in opened and "¿Lo mando?" in opened
    h.run()
    assert h.delegation.results() == []


def test_a_question_answered_there_is_withdrawn(h: Home) -> None:
    h.team.lines = {"vendedora": [_line(False, "¿Lo mando?", options=["Sí", "No"])]}
    h.run()
    assert len(h.delegation.results()) == 1
    h.team.lines["vendedora"].append(_line(True, "No", job="j2"))
    h.run()
    assert h.delegation.results() == []


def test_the_question_of_a_listed_result_is_not_listed_twice(h: Home) -> None:
    h.team.execution("dec", "esperando_decision", question="¿Sigo?")
    h.team.notice("n-dec", "dec", "decision", "DECISIÓN: ¿Sigo?", seen=True)
    h.team.lines = {"encargado": [
        _line(True, "Ver resultado de Sureste"), _line(False, "¿Sigue?", options=["Sí", "No"])]}
    h.run()
    assert [r["id"] for r in h.delegation.results()] == ["n-dec"]
