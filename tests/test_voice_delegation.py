from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.application.services.voice_delegation_service import (
    DelegationService,
    ProjectDirectory,
    Project,
    delegated_push_text,
    is_follow_up,
    is_overview_question,
    is_status_question,
    wants_new_chat,
    marker_line,
    project_display_name,
)
from backend.app.application.services.voice_mode_service import VoiceModeService
from backend.app.infrastructure.config.settings import Settings
from backend.app.main import create_app


# -- fakes ------------------------------------------------------------------

class _Session:
    def __init__(self, session_id: str, workspace: str, title: str) -> None:
        self.id = session_id
        self.workspace_path = workspace
        self.title = title
        self.active_agent_run_id = None
        self.archived_at = None


class _Job:
    def __init__(self, job_id: str, session_id: str) -> None:
        self.id = job_id
        self.session_id = session_id
        self.status = "running"
        self.response = None
        self.error = None
        self.latest_activity = None
        self.activities: list[dict] = []


class _Message:
    def __init__(self, message_id: str, role: str, content: str, status: str = "completed") -> None:
        self.id = message_id
        self.role = role
        self.content = content
        self.status = status


class _Workspace:
    def __init__(self, name: str) -> None:
        self.name = name
        self.path = f"/ws/{name}"


class FakeBridge:
    """Just enough of MessageService: sessions, jobs, messages, steering."""

    def __init__(self, workspaces: list[str]) -> None:
        self.workspaces = [_Workspace(n) for n in workspaces]
        self.sessions: dict[str, _Session] = {}
        self.jobs: dict[str, _Job] = {}
        self.messages: dict[str, list[_Message]] = {}
        self.submitted: list[dict] = []
        self.steered: list[tuple[str, str]] = []
        self._n = 0

    def _id(self, prefix: str) -> str:
        self._n += 1
        return f"{prefix}{self._n}"

    def list_workspaces(self):
        return self.workspaces

    def create_session(self, *, title: str, workspace_path: str | None = None):
        session = _Session(self._id("s"), workspace_path or "/ws/nienfos-platform", title)
        self.sessions[session.id] = session
        return session

    def get_session(self, session_id: str):
        return self.sessions.get(session_id)

    def submit_message(self, message, *, session_id, execution_message):
        job = _Job(self._id("j"), session_id)
        self.jobs[job.id] = job
        self.submitted.append({"message": message, "session_id": session_id, "exec": execution_message, "job": job.id})
        self.messages.setdefault(session_id, []).append(_Message(self._id("m"), "user", message))
        self.messages[session_id].append(_Message(self._id("m"), "assistant", "", status="pending"))
        self.sessions[session_id].active_agent_run_id = "run"
        return job

    def steer_job(self, job_id, message):
        self.steered.append((job_id, message))
        return _Message(self._id("m"), "user", message)

    def get_job(self, job_id):
        return self.jobs.get(job_id)

    def list_stored_jobs_for_session(self, session_id):
        return [j for j in self.jobs.values() if j.session_id == session_id]

    def list_messages(self, session_id):
        return self.messages.get(session_id, [])

    # helpers for the test --------------------------------------------------
    def finish(self, session_id: str, content: str, status: str = "completed") -> None:
        self.sessions[session_id].active_agent_run_id = None
        for job in self.jobs.values():
            if job.session_id == session_id and job.status == "running":
                job.status = status
                job.response = content
        last = self.messages[session_id][-1]
        last.content = content
        last.status = status
        self._n += 1
        last.updated_at = f"2026-12-18T10:00:{self._n:02d}"


WORKSPACES = ["nienfos-platform", "patsa", "polo-barber", "rd-gestion-hse", "sureste", "work-patsa-guia"]


def _setup(tmp_path: Path, clock: list[datetime], **kwargs):
    bridge = FakeBridge(WORKSPACES)
    delegation = DelegationService(
        message_service=bridge,
        state_path=str(tmp_path / "delegations.json"),
        platform_workspace="/ws/nienfos-platform",
        now=lambda: clock[0],
        project_aliases={"polo": "polo-barber"},
        **kwargs,
    )
    voice = VoiceModeService(
        message_service=bridge,
        transcribe=lambda path, **_: "",
        state_path=str(tmp_path / "voice.json"),
        role_workspaces={"encargado": "/ws/nienfos-platform", "ingeniera": "/ws/nienfos-platform"},
        now=lambda: clock[0],
        delegation=delegation,
        bridge_url="http://127.0.0.1:8001",
    )
    return voice, delegation, bridge


def _spoken(voice: VoiceModeService, turn) -> str:
    view = voice.job_view(turn.job_id)
    assert view is not None and view["status"] == "completed"
    return view["response"]


# -- helpers ----------------------------------------------------------------

def test_text_helpers() -> None:
    assert project_display_name("patsa") == "PATSA"
    assert project_display_name("polo-barber") == "Polo Barber"
    assert project_display_name("rd-gestion-hse") == "RD Gestion HSE"
    assert marker_line("Hecho.\n**PARA BRUNO:** Quedó en dev.", "PARA BRUNO:") == "Quedó en dev."
    assert marker_line("DECISION: ¿azul o verde?", "DECISIÓN:") == "¿azul o verde?"
    assert is_status_question("¿Cómo va PATSA?")
    assert is_status_question("en qué anda lo de Polo")
    assert not is_status_question("modificá el login de PATSA")
    assert is_follow_up("perfecto, pasalo a QA")
    assert is_follow_up("dale")
    assert not is_follow_up("qué tenemos mañana")


def test_project_directory_matches_spoken_names() -> None:
    directory = ProjectDirectory(
        [Project(n, f"/ws/{n}") for n in WORKSPACES], aliases={"polo": "polo-barber"}
    )
    assert directory.match("modificá el login en Patsa").name == "patsa"
    assert directory.match("en Patza falla el login").name == "patsa"  # Whisper
    assert directory.match("lo de Polo Barber").name == "polo-barber"
    assert directory.match("lo de polo").name == "polo-barber"
    assert directory.match("lo de RD").name == "rd-gestion-hse"
    assert directory.match("cómo vamos") is None
    # work-* clones are never a delegation target.
    assert all(not p.name.startswith("work-") for p in directory.projects)


# -- flujo completo ----------------------------------------------------------

def test_delegates_waits_notifies_and_follows_up_in_the_same_chat(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)

    # 1. Pedido: el Encargado no trabaja, abre un chat en PATSA.
    turn = voice.submit_text("Encargado, modificá el título del login en PATSA para que diga Bienvenido")
    assert turn.role.id == "encargado" and turn.delegation_action == "delegated"
    child = bridge.sessions[turn.session_id]
    assert child.workspace_path == "/ws/patsa"
    assert child.title.startswith("Encargo · modificá el título")
    assert len(bridge.submitted) == 1  # sólo el hijo; ningún turno del Encargado
    sent = bridge.submitted[0]
    assert sent["message"].startswith("modificá el título del login en PATSA")
    assert "producción sólo con el OK explícito de Bruno" in sent["exec"]
    assert "DECISIÓN:" in sent["exec"] and "PARA BRUNO:" in sent["exec"]
    assert "chat de PATSA" in _spoken(voice, turn)

    # 2. «¿Cómo va?» desde el tablero, sin despertar al hijo.
    bridge.jobs[sent["job"]].activities = [{"kind": "commentary", "title": "Cambié el título, corro las pruebas."}]
    clock[0] += timedelta(minutes=3)
    status = voice.submit_text("¿Cómo va PATSA?")
    assert status.delegation_action == "status"
    assert "sigue trabajando" in _spoken(voice, status)
    assert "corro las pruebas" in _spoken(voice, status)
    assert len(bridge.submitted) == 1 and bridge.steered == []

    # 3. Termina el hijo: aviso con resumen hablado, de a uno.
    assert delegation.next_notice() is None
    bridge.finish(turn.session_id, "Listo, cambié el título y publiqué en dev.\nPARA BRUNO: El login ya dice Bienvenido en dev.")
    created = delegation.refresh()
    assert [n["kind"] for n in created] == ["finished"]
    notice = delegation.next_notice()
    assert notice["speech"] == "Terminó lo de PATSA. El login ya dice Bienvenido en dev."
    assert delegation.refresh() == []  # no se repite
    assert delegation.ack_notice(notice["id"]) is True
    assert delegation.next_notice() is None
    board = delegation.board()
    assert board[0]["status"] == "terminado" and board[0]["summary"].startswith("El login")

    # 4. «Perfecto, pasalo a QA» va al MISMO chat hijo.
    clock[0] += timedelta(minutes=5)
    follow = voice.submit_text("Perfecto, pasalo a QA")
    assert follow.delegation_action == "forwarded"
    assert follow.session_id == turn.session_id
    assert bridge.submitted[-1]["session_id"] == turn.session_id
    assert bridge.submitted[-1]["message"] == "Perfecto, pasalo a QA"
    assert "Bruno responde por voz" in bridge.submitted[-1]["exec"]
    assert delegation.board()[0]["status"] == "trabajando"


def test_board_survives_restart_and_voice_rotation(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, _, bridge = _setup(tmp_path, clock)
    turn = voice.submit_text("Encargado, en Polo agregá el turno de los sábados")
    clock[0] += timedelta(hours=3)
    voice.rotate_idle_sessions()
    again = DelegationService(
        message_service=bridge,
        state_path=str(tmp_path / "delegations.json"),
        now=lambda: clock[0],
    )
    items = again.board()
    assert items[0]["project"] == "polo-barber" and items[0]["session_id"] == turn.session_id


def test_child_decision_reaches_bruno_and_the_answer_goes_back(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    turn = voice.submit_text("Encargado, en PATSA cambiá el color del botón de guardar")
    bridge.finish(turn.session_id, "Hay dos tonos posibles.\nDECISIÓN: ¿uso el azul de la marca o el verde?")
    notice = delegation.next_notice()
    assert notice["kind"] == "decision"
    assert notice["speech"] == "PATSA necesita que decidas: ¿uso el azul de la marca o el verde?"
    delegation.ack_notice(notice["id"])
    assert delegation.board()[0]["status"] == "esperando_decision"

    clock[0] += timedelta(minutes=1)
    answer = voice.submit_text("el azul de la marca")
    assert answer.delegation_action == "forwarded"
    assert bridge.submitted[-1]["session_id"] == turn.session_id
    assert bridge.submitted[-1]["message"] == "el azul de la marca"


def test_parallel_jobs_notify_one_at_a_time_without_mixing(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    patsa = voice.submit_text("Encargado, en PATSA agregá la exportación a Excel")
    clock[0] += timedelta(seconds=30)
    polo = voice.submit_text("Encargado, en Polo Barber sacá el banner de navidad")
    assert patsa.session_id != polo.session_id
    assert bridge.sessions[polo.session_id].workspace_path == "/ws/polo-barber"

    clock[0] += timedelta(minutes=1)
    overview = voice.submit_text("¿cómo van los trabajos?")
    assert "PATSA" in _spoken(voice, overview) and "Polo Barber" in _spoken(voice, overview)

    bridge.finish(polo.session_id, "PARA BRUNO: Saqué el banner en dev.")
    clock[0] += timedelta(seconds=5)
    bridge.finish(patsa.session_id, "PARA BRUNO: Ya exporta a Excel en dev.")
    first = delegation.next_notice()
    assert first["pending"] == 2
    assert first["speech"] == "Terminó lo de Polo Barber. Saqué el banner en dev."
    delegation.ack_notice(first["id"])
    second = delegation.next_notice()
    assert second["speech"] == "Terminó lo de PATSA. Ya exporta a Excel en dev."
    delegation.ack_notice(second["id"])

    # «Pasalo a QA» sin nombre va al último que escuchó (PATSA); con nombre, a ése.
    voice.submit_text("pasalo a QA")
    assert bridge.submitted[-1]["session_id"] == patsa.session_id
    voice.submit_text("lo de Polo Barber pasalo a QA también")
    assert bridge.submitted[-1]["session_id"] == polo.session_id


def test_new_request_on_a_busy_project_reuses_its_chat(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, _, bridge = _setup(tmp_path, clock)
    first = voice.submit_text("Encargado, en PATSA agregá la exportación a Excel")
    second = voice.submit_text("en PATSA también agregá la exportación a PDF")
    assert second.session_id == first.session_id
    assert bridge.steered and bridge.steered[-1][1].startswith("en PATSA también")
    assert len([s for s in bridge.sessions.values() if s.workspace_path == "/ws/patsa"]) == 1


def test_project_named_goes_to_the_encargado_even_with_money_words(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, _, bridge = _setup(tmp_path, clock)
    turn = voice.submit_text("modificá la pantalla de cobros de PATSA")
    assert turn.role.id == "encargado" and turn.role_source == "project"
    assert turn.delegation_action == "delegated"
    named = voice.submit_text("Tesorero, cuánto nos debe PATSA")
    assert named.role.id == "tesorero" and named.delegation_action is None


def test_platform_work_goes_to_the_ingeniera_then_to_the_clients(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    turn = voice.submit_text("Encargado, en el SDK de pagos agregá el cobro con QR de MODO")
    assert turn.delegation_action == "delegated"
    child = bridge.sessions[turn.session_id]
    assert child.workspace_path == "/ws/nienfos-platform"
    assert child.title.startswith("Encargo · Ingeniera · ")
    assert "CLIENTES:" in bridge.submitted[-1]["exec"]
    assert "Ingeniera" in _spoken(voice, turn)

    bridge.finish(turn.session_id, "Publiqué payments dev.5.\nCLIENTES: patsa, polo-barber\nPARA BRUNO: El SDK ya cobra con QR.")
    notice = delegation.next_notice()
    assert notice["speech"] == "Terminó lo de la Ingeniera. El SDK ya cobra con QR. ¿Lo paso a PATSA, Polo Barber?"
    delegation.ack_notice(notice["id"])

    fan = voice.submit_text("sí, pasalo a los clientes")
    assert fan.delegation_action == "fanout"
    children = [s for s in bridge.sessions.values() if s.workspace_path in {"/ws/patsa", "/ws/polo-barber"}]
    assert len(children) == 2
    assert all("cambio de plataforma" in bridge.submitted[-1]["message"] for _ in children)


def test_other_sentences_go_to_the_encargado_agent_with_the_board(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, _, bridge = _setup(tmp_path, clock)
    voice.submit_text("Encargado, en PATSA agregá la exportación a Excel")
    clock[0] += timedelta(hours=3)
    turn = voice.submit_text("Encargado, qué tenemos para mañana")
    assert turn.delegation_action is None
    exec_message = bridge.submitted[-1]["exec"]
    assert "http://127.0.0.1:8001/voice/delegations" in exec_message
    assert "PATSA (trabajando)" in exec_message


def test_failed_child_is_reported(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    turn = voice.submit_text("Encargado, en PATSA corré las pruebas")
    bridge.finish(turn.session_id, "Se cortó la sesión del agente.", status="failed")
    notice = delegation.next_notice()
    assert notice["kind"] == "failed" and notice["speech"].startswith("Lo de PATSA falló")


def test_push_wording_for_delegated_chats() -> None:
    title, body, status = delegated_push_text(
        "Encargo · modificá el login", "patsa", "Listo.\nPARA BRUNO: Quedó en dev.", "completed"
    )
    assert (title, body) == ("Terminó lo de PATSA", "Quedó en dev.")
    title, body, status = delegated_push_text(
        "Encargo · color", "polo-barber", "DECISIÓN: ¿azul o verde?", "completed"
    )
    assert title == "Polo Barber necesita tu decisión" and body == "¿azul o verde?"
    assert delegated_push_text("Chat normal", "patsa", "hola", "completed") is None


# -- ambigüedad, chat nuevo, resumen y otros roles -----------------------------

def test_intent_helpers_for_new_chat_and_overview() -> None:
    assert wants_new_chat("en PATSA, en un chat nuevo, armá el reporte")
    assert wants_new_chat("en Polo hacelo aparte")
    assert wants_new_chat("arrancá de cero lo de PATSA")
    assert not wants_new_chat("aparte de eso, en PATSA cambiá el botón")
    assert not wants_new_chat("en PATSA cambiá el botón")
    assert is_overview_question("¿Qué quedó pendiente?")
    assert is_overview_question("che, ¿qué hay?")
    assert is_overview_question("¿Cómo van las cosas?")
    assert not is_overview_question("qué hay que hacer en PATSA mañana")
    assert not is_overview_question("Tesorero, cobrá los pendientes de PATSA")


def _two_finished(voice, delegation, bridge, clock):
    patsa = voice.submit_text("Encargado, en PATSA agregá la exportación a Excel")
    clock[0] += timedelta(seconds=30)
    polo = voice.submit_text("Encargado, en Polo Barber sacá el banner de navidad")
    bridge.finish(patsa.session_id, "PARA BRUNO: Ya exporta a Excel en dev.")
    bridge.finish(polo.session_id, "PARA BRUNO: Saqué el banner en dev.")
    delegation.refresh()
    return patsa, polo


def test_ambiguous_follow_up_asks_which_and_forwards_the_saved_sentence(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    patsa, polo = _two_finished(voice, delegation, bridge, clock)
    # Pasaron 20 minutos sin hablar de ninguno y no escuchó los avisos.
    clock[0] += timedelta(minutes=20)
    sent = len(bridge.submitted)
    ask = voice.submit_text("pasalo a QA")
    assert ask.delegation_action == "ask"
    spoken = _spoken(voice, ask)
    assert spoken.startswith("¿Cuál,") and "PATSA" in spoken and "Polo Barber" in spoken
    assert len(bridge.submitted) == sent  # nada se mandó todavía

    clock[0] += timedelta(seconds=20)
    answer = voice.submit_text("Polo Barber")
    assert answer.delegation_action == "forwarded"
    assert answer.session_id == polo.session_id
    assert bridge.submitted[-1]["session_id"] == polo.session_id
    assert bridge.submitted[-1]["message"] == "pasalo a QA"  # la frase original

    # Con foco claro (acaba de hablar de Polo) ya no pregunta.
    clock[0] += timedelta(minutes=1)
    again = voice.submit_text("dale, y después avisame")
    assert again.delegation_action == "forwarded" and again.session_id == polo.session_id


def test_two_jobs_waiting_for_a_decision_always_ask(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    patsa = voice.submit_text("Encargado, en PATSA cambiá el color del botón")
    polo = voice.submit_text("Encargado, en Polo Barber cambiá el logo")
    bridge.finish(patsa.session_id, "DECISIÓN: ¿azul o verde?")
    bridge.finish(polo.session_id, "DECISIÓN: ¿lo paso a QA?")
    for _ in range(2):
        notice = delegation.next_notice()
        delegation.ack_notice(notice["id"])
    ask = voice.submit_text("sí")
    assert ask.delegation_action == "ask"
    assert "PATSA" in _spoken(voice, ask) and "Polo Barber" in _spoken(voice, ask)
    pick = voice.submit_text("el de PATSA")
    assert pick.delegation_action == "forwarded" and pick.session_id == patsa.session_id
    assert bridge.submitted[-1]["message"] == "sí"


def test_unrelated_sentence_drops_the_pending_question(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    _two_finished(voice, delegation, bridge, clock)
    clock[0] += timedelta(minutes=20)
    assert voice.submit_text("pasalo a QA").delegation_action == "ask"
    other = voice.submit_text("Encargado, qué tenemos para mañana en la agenda")
    assert other.delegation_action is None
    assert "clarify" not in delegation._load()


def test_new_chat_phrase_opens_a_fresh_child_even_with_a_reusable_one(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    first = voice.submit_text("Encargado, en PATSA agregá la exportación a Excel")
    bridge.finish(first.session_id, "PARA BRUNO: Listo.")
    delegation.refresh()
    clock[0] += timedelta(minutes=2)
    second = voice.submit_text("en PATSA, en un chat nuevo, revisá los permisos de los usuarios")
    assert second.delegation_action == "delegated"
    assert second.session_id != first.session_id
    assert bridge.sessions[second.session_id].workspace_path == "/ws/patsa"
    assert "chat nuevo" in _spoken(voice, second)
    third = voice.submit_text("en PATSA arrancá de cero el instructivo")
    assert third.session_id not in {first.session_id, second.session_id}
    # Sin la frase, reutiliza el último chat abierto.
    fourth = voice.submit_text("en PATSA agregá también el PDF")
    assert fourth.session_id == third.session_id


def test_overview_lists_decisions_then_unheard_then_working_then_failed(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    working = voice.submit_text("Encargado, en RD agregá el reporte mensual")
    failed = voice.submit_text("Encargado, en Polo Barber corré las pruebas")
    done = voice.submit_text("Encargado, en PATSA agregá la exportación a Excel")
    waiting = voice.submit_text("Vendedora, en Sureste armá la propuesta comercial nueva")
    assert waiting.role.id == "vendedora"
    bridge.finish(failed.session_id, "Se cortó.", status="failed")
    bridge.finish(done.session_id, "PARA BRUNO: Ya exporta a Excel en dev.")
    bridge.finish(waiting.session_id, "DECISIÓN: ¿la mando a los tres prospectos?")
    delegation.refresh()
    sent = len(bridge.submitted)
    clock[0] += timedelta(minutes=30)
    turn = voice.submit_text("¿Qué quedó pendiente?")
    assert turn.delegation_action == "overview"
    speech = _spoken(voice, turn)
    order = [speech.index(s) for s in ("espera tu decisión", "no lo escuchaste", "En curso", "Fallaron")]
    assert order == sorted(order), speech
    assert "RD Gestion HSE" in speech.split("En curso")[1]
    assert "Polo Barber" in speech.split("Fallaron")[1]
    assert "Ya exporta a Excel" in speech and ".." not in speech
    assert "Sureste espera tu decisión" in speech
    assert len(bridge.submitted) == sent  # sin despertar a nadie
    # Lo que dijo el resumen no se repite como aviso.
    assert delegation.next_notice() is None
    assert working.session_id in {d["session_id"] for d in delegation.board()}

    voice.submit_text("en RD, en un chat nuevo, revisá los permisos")
    again = _spoken(voice, voice.submit_text("¿cómo van las cosas?"))
    assert "dos en RD Gestion HSE" in again


def test_vendedora_delegates_long_work_and_asks_before_sending(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    turn = voice.submit_text("Vendedora, en PATSA prepará el mensaje de seguimiento para los prospectos de la feria")
    assert turn.role.id == "vendedora" and turn.delegation_action == "delegated"
    child = bridge.sessions[turn.session_id]
    assert child.workspace_path == "/ws/patsa"
    assert child.title.startswith("Encargo · Vendedora · ")
    brief = bridge.submitted[-1]["exec"]
    assert "a la Vendedora" in brief and "Nunca envíes nada a terceros" in brief and "DECISIÓN:" in brief
    assert delegation.board()[0]["role"] == "vendedora"

    bridge.finish(turn.session_id, "Dejé el borrador.\nDECISIÓN: ¿Se lo mando por WhatsApp a los tres?")
    notice = delegation.next_notice()
    assert notice["kind"] == "decision" and notice["role_id"] == "vendedora"
    delegation.ack_notice(notice["id"])

    # La respuesta sin nombrar a nadie sigue con la Vendedora y vuelve al hijo.
    clock[0] += timedelta(seconds=30)
    answer = voice.submit_text("no, esperá a mañana")
    assert answer.role.id == "vendedora" and answer.delegation_action == "forwarded"
    assert bridge.submitted[-1]["session_id"] == turn.session_id
    assert "Nunca envíes nada a terceros" in bridge.submitted[-1]["exec"]

    # Preguntas cortas siguen en el chat de la Vendedora.
    question = voice.submit_text("Vendedora, ¿cuántos prospectos respondieron hoy?")
    assert question.delegation_action is None
    assert bridge.sessions[question.session_id].title == "Voz · Vendedora"


def test_a_role_does_not_take_over_another_roles_open_chat(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    enc = voice.submit_text("Encargado, en Polo Barber agregá la línea al README")
    bridge.finish(enc.session_id, "DECISIÓN: ¿lo commiteo?")
    delegation.refresh()
    sale = voice.submit_text("Vendedora, en Polo Barber prepará un mensaje de WhatsApp para los clientes y mandáselo")
    assert sale.delegation_action == "delegated"
    assert sale.session_id != enc.session_id
    assert bridge.sessions[sale.session_id].title.startswith("Encargo · Vendedora · ")
    roles = {d["session_id"]: d["role"] for d in delegation.board()}
    assert roles == {enc.session_id: "encargado", sale.session_id: "vendedora"}
    # El Encargado sigue viendo los dos y «¿cómo va?» de cualquier rol responde.
    status = voice.submit_text("Tesorero, ¿cómo va lo de Polo Barber?")
    assert status.delegation_action == "status"


def test_tesorero_and_ingeniera_delegate_with_their_rules(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    money = voice.submit_text("Tesorero, en PATSA prepará las facturas de diciembre de todos los clientes")
    assert money.delegation_action == "delegated"
    brief = bridge.submitted[-1]["exec"]
    assert "al Tesorero" in brief and "ni cobres, factures con CAE" in brief
    assert delegation.board()[0]["role"] == "tesorero"

    eng = voice.submit_text("Ingeniera, en el SDK de pagos agregá el reintento de webhooks")
    assert eng.delegation_action == "delegated"
    assert bridge.sessions[eng.session_id].title.startswith("Encargo · Ingeniera · ")
    assert "CLIENTES:" in bridge.submitted[-1]["exec"]
    assert delegation.board()[0]["role"] == "ingeniera"

    chat = voice.submit_text("Tesorero, cuánto nos debe PATSA")
    assert chat.delegation_action is None

    # «¿Cómo va?» funciona desde cualquier rol.
    status = voice.submit_text("Tesorero, ¿cómo va lo de PATSA?")
    assert status.delegation_action == "status" and "PATSA" in _spoken(voice, status)


def test_platform_jobs_of_the_encargado_speak_with_the_ingeniera(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    turn = voice.submit_text("Encargado, en el SDK de pagos agregá el cobro con QR de MODO")
    bridge.finish(turn.session_id, "PARA BRUNO: Listo.")
    assert delegation.next_notice()["role_id"] == "ingeniera"


# -- API ----------------------------------------------------------------------

def test_delegation_api_against_the_app(tmp_path: Path) -> None:
    projects = tmp_path / "projects"
    (projects / "nienfos-platform").mkdir(parents=True)
    (projects / "demo-encargo").mkdir()
    settings = Settings(
        codex_command=f"python3 {Path('tests/fixtures/fake_codex.py').resolve()}",
        codex_use_exec=False,
        ai_provider="codex",
        agent_default_model=None,
        projects_root=str(projects),
        codex_workdir=str(projects / "nienfos-platform"),
        chat_store_backend="memory",
        bridge_environment="dev",
        execution_timeout_seconds=10,
        poll_interval_seconds=0,
        audio_transcription_backend="disabled",
        voice_mode_state_path=str(tmp_path / "voice.json"),
        voice_mode_delegation_state_path=str(tmp_path / "delegations.json"),
        voice_mode_summary_model=None,
    )
    client = TestClient(create_app(settings))
    assert client.get("/capabilities").json()["features"]["voice_delegation_v1"] is True
    assert client.get("/voice/board").json() == {"items": []}
    assert client.get("/voice/notices/next").status_code == 204

    turn = client.post(
        "/voice/turn/text",
        json={"text": "Encargado, en demo encargo agregá una línea al README"},
    ).json()
    assert turn["delegation_action"] == "delegated"
    assert client.get(f"/voice/jobs/{turn['job_id']}").json()["status"] == "completed"
    session = client.get(f"/sessions/{turn['session_id']}").json()
    assert session["workspace_path"].endswith("demo-encargo")

    deadline = time.time() + 10
    notice = None
    while time.time() < deadline:
        response = client.get("/voice/notices/next")
        if response.status_code == 200:
            notice = response.json()
            break
        time.sleep(0.1)
    assert notice is not None and notice["speech"].startswith("Terminó lo de Demo Encargo")
    assert client.post(f"/voice/notices/{notice['id']}/ack").json() == {"acknowledged": True}

    board = client.get("/voice/board").json()["items"]
    assert board[0]["status"] == "terminado"
    forwarded = client.post(
        f"/voice/delegations/{board[0]['id']}/message", json={"text": "pasalo a QA"}
    ).json()
    assert forwarded["session_id"] == turn["session_id"]
    direct = client.post(
        "/voice/delegations", json={"project": "nada-que-ver", "request": "x"}
    )
    assert direct.status_code == 422


# -- «o sea» no es SEA ---------------------------------------------------------

def test_o_sea_is_not_the_sea_project() -> None:
    directory = ProjectDirectory(
        [Project(n, f"/ws/{n}") for n in WORKSPACES + ["sea", "leif"]]
    )
    assert directory.match("quiero un mcp, o sea tendría que ser administrador") is None
    assert directory.match("que sea rápido, ya sea por correo") is None
    assert directory.match("pasale esto a SEA") .name == "sea"
    assert directory.match("en sea falla el login").name == "sea"
    assert directory.match("el proyecto sea tiene un error").name == "sea"
    assert directory.match("o sea, en Leif quiero el conector").name == "leif"
    assert [p.name for p in directory.match_all("No se lo mandes a SEA, mandáselo a LEIF")] == ["sea", "leif"]


def test_correction_resends_the_whole_request_to_the_right_project(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 19, 21, tzinfo=timezone.utc)]
    bridge = FakeBridge(WORKSPACES + ["sea", "leif"])
    delegation = DelegationService(
        message_service=bridge,
        state_path=str(tmp_path / "delegations.json"),
        platform_workspace="/ws/nienfos-platform",
        now=lambda: clock[0],
    )
    first = delegation.handle_turn("Quiero el conector de Claude con OAuth para el administrador de SEA")
    assert first.action == "delegated"
    assert "con esto: Quiero el conector de Claude" in first.speech
    clock[0] += timedelta(seconds=30)
    fixed = delegation.handle_turn("No se lo mandes a SEA, mandáselo al proyecto que veníamos hablando, el proyecto es LEIF.")
    assert fixed.action == "delegated"
    assert fixed.speech.startswith("Perdón, lo había mandado a SEA. Le pasé el pedido completo a LEIF")
    assert bridge.sessions[fixed.session_id].workspace_path == "/ws/leif"
    sent = bridge.submitted[-1]["message"]
    assert sent.startswith("Quiero el conector de Claude con OAuth") and "Aclaración de Bruno" in sent
    assert bridge.steered and "no era para este proyecto" in bridge.steered[-1][1]
    # Sin un segundo pedido sin contexto: LEIF recibe una sola tarea.
    assert sum(1 for m in bridge.submitted if m["session_id"] == fixed.session_id) == 1


def test_finished_job_summary_runs_outside_the_lock(tmp_path: Path) -> None:
    """Sonnet summaries take seconds: turns and notices must not wait for them."""
    import threading

    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    seen: list[bool] = []
    holder: dict = {}

    def summary_model(system: str, prompt: str, timeout: float) -> str:
        result: list[bool] = []

        def probe_lock() -> None:
            got = holder["d"]._lock.acquire(blocking=False)
            if got:
                holder["d"]._lock.release()
            result.append(got)

        probe = threading.Thread(target=probe_lock)
        probe.start()
        probe.join()
        seen.append(result[0])
        assert "PATSA" in system and timeout >= 30
        return "Quedó el título nuevo en dev; falta pasarlo a QA."

    voice, delegation, bridge = _setup(tmp_path, clock, quick_model=summary_model)
    holder["d"] = delegation
    turn = voice.submit_text("Encargado, modificá el título del login en PATSA")
    bridge.finish(turn.session_id, "Cambié el título del login y publiqué en dev. Corrí las pruebas.")

    # The phone asking for notices does not settle it with a lesser summary.
    assert delegation.next_notice() is None
    created = delegation.refresh()
    assert [n["kind"] for n in created] == ["finished"]
    assert seen == [True]  # the model ran with the lock free
    notice = delegation.next_notice()
    assert notice["speech"].endswith("Quedó el título nuevo en dev; falta pasarlo a QA.")
    assert delegation.refresh() == []


def test_voice_stream_service_partials_and_final(tmp_path: Path) -> None:
    from backend.app.application.services.voice_stream_service import (
        BYTES_PER_SECOND,
        VoiceStreamService,
    )
    import wave

    transcribed: list[float] = []

    def transcribe(path, **kwargs):
        with wave.open(str(path)) as wav:
            seconds = wav.getnframes() / wav.getframerate()
        assert kwargs["content_type"] == "audio/wav" and kwargs["language"] == "es"
        transcribed.append(seconds)
        return f"texto de {seconds:.1f} segundos"

    service = VoiceStreamService(transcribe=transcribe, run_in_background=lambda fn: fn())
    sid = service.open()
    second = b"\x00\x01" * (BYTES_PER_SECOND // 2)
    assert service.append(sid, second[: BYTES_PER_SECOND // 2])["partial"] is None
    view = service.append(sid, second[: BYTES_PER_SECOND // 2])
    assert transcribed == [1.0]
    assert service.append(sid, b"")["partial"] == "texto de 1.0 segundos"
    final = service.finish(sid, second)
    assert final == "texto de 2.0 segundos"
    try:
        service.append(sid, second)
    except KeyError:
        pass
    else:  # pragma: no cover
        raise AssertionError("finished stream must be closed")


def test_voice_stream_api_submits_the_turn(tmp_path: Path, monkeypatch) -> None:
    from backend.app.api import routes

    settings = Settings(
        codex_command=f"python3 {Path('tests/fixtures/fake_codex.py').resolve()}",
        codex_use_exec=False,
        projects_root="..",
        chat_store_backend="memory",
        bridge_environment="dev",
        execution_timeout_seconds=10,
        poll_interval_seconds=0,
        audio_transcription_backend="disabled",
        voice_mode_state_path=str(tmp_path / "voice.json"),
        voice_mode_delegation_enabled=False,
        voice_mode_summary_model=None,
    )
    app = create_app(settings)
    client = TestClient(app)
    assert client.get("/capabilities").json()["features"]["voice_stream_v1"] is True
    opened = client.post("/voice/stream")
    assert opened.status_code == 201 and opened.json()["sample_rate"] == 16000
    sid = opened.json()["stream_id"]
    service = next(iter(routes._VOICE_STREAMS.values()))
    monkeypatch.setattr(service, "_transcribe", lambda path, **_: "Tesorero, hola")
    assert client.post(f"/voice/stream/{sid}/audio", content=b"\x00" * 3200).status_code == 200
    turn = client.post(f"/voice/stream/{sid}/finish", content=b"\x00" * 3200)
    assert turn.status_code == 202, turn.text
    assert turn.json()["role_id"] == "tesorero" and turn.json()["message"] == "hola"
    assert client.post(f"/voice/stream/{sid}/audio", content=b"\x00").status_code == 404
    assert client.post("/voice/stream/nope/finish", content=b"\x00").status_code == 404
