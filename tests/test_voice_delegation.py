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
    is_done,
    is_explicit_order,
    marker_line,
    offer_answer,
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
        self.origin_role = None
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

    def list_recent_messages(self, session_id, *, limit):
        return getattr(self, "messages", {}).get(session_id, [])[-limit:]

    def _id(self, prefix: str) -> str:
        self._n += 1
        return f"{prefix}{self._n}"

    def list_workspaces(self):
        return self.workspaces

    def create_session(self, *, title: str, workspace_path: str | None = None, origin_role: str | None = None):
        session = _Session(self._id("s"), workspace_path or "/ws/nienfos-platform", title)
        session.origin_role = origin_role
        self.sessions[session.id] = session
        return session

    def rename_session(self, *, session_id: str, title: str):
        self.sessions[session_id].title = title
        return self.sessions[session_id]

    def get_session(self, session_id: str):
        return self.sessions.get(session_id)

    def submit_message(self, message, *, session_id, execution_message, codex_options=None):
        job = _Job(self._id("j"), session_id)
        self.jobs[job.id] = job
        self.submitted.append({"message": message, "session_id": session_id, "exec": execution_message, "job": job.id, "guarded": bool(codex_options and codex_options.guarded)})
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

def _launch(voice, bridge, project: str, brief: str, *, role: str = "Encargado", order: str = "listo, mandalo a ejecutar") -> str:
    """Bruno charla, da la orden y el rol lanza (como haría con curl)."""
    turn = voice.submit_text(f"{role}, {order}")
    bridge.finish(turn.session_id, "Lo lanzo.")
    out = voice.launch_execution(role_id=turn.role.id, project=project, brief=brief)
    return out["session_id"]


def _child_exec(bridge, session_id: str) -> str:
    return next(x["exec"] for x in bridge.submitted if x["session_id"] == session_id)


def test_text_helpers() -> None:
    assert project_display_name("patsa") == "PATSA"
    assert project_display_name("polo-barber") == "Polo Barber"
    assert marker_line("Hecho.\n**PARA BRUNO:** Quedó en dev.", "PARA BRUNO:") == "Quedó en dev."
    assert marker_line("DECISION: ¿azul o verde?", "DECISIÓN:") == "¿azul o verde?"
    assert is_done("Listo.\nPARA BRUNO: hecho\nEJECUCIÓN: TERMINADA")
    assert is_done("**EJECUCION:** terminada.")
    assert not is_done("Me frené porque falta la clave.")
    for order in (
        "listo, mandalo a ejecutar", "dale, hacelo", "sí", "ejecutalo", "pasalo a QA",
        "ok, lanzalo", "listo, mandá a ejecutar", "Sumale el viewport en esa misma ejecución, dale, mandalo.",
        "Fondo azul y texto blanco, y agregale lang es. Lo demás no. Listo, mandalo a ejecutar.",
        "sí, ¿por qué no?", "corregilo y seguí", "dale, la azul, mandásela",
    ):
        assert is_explicit_order(order), order
    for chat in (
        "¿cómo viene el login de PATSA?", "qué te parece el diseño", "contame qué encontraste",
        "¿qué opinás de hacer el commit de Polo?", "Bien. Que diga Bienvenido. ¿Cambiarías algo más?",
        "no lo hagas todavía", "no lo mandes", "¿lo mandamos?", "hay que ejecutar eso en algún momento",
    ):
        assert not is_explicit_order(chat), chat
    assert offer_answer("sí") == "yes" and offer_answer("dale, veamos") == "yes"
    assert offer_answer("no, después") == "no" and offer_answer("ahora no") == "no"
    assert offer_answer("che, ¿cómo va la facturación de A Las Brasas este mes?") is None


def test_push_wording_for_execution_chats() -> None:
    assert delegated_push_text("Voz · Encargado", "patsa", "x", "completed") is None
    done = delegated_push_text("Encargo · cambiar", "patsa", "PARA BRUNO: Quedó en dev.\nEJECUCIÓN: TERMINADA", "completed")
    assert done == ("Terminó lo de PATSA", "Quedó en dev.", "Trabajo finalizado")
    stopped = delegated_push_text("Encargo · cambiar", "patsa", "Falta la clave de Play.", "completed")
    assert stopped[0] == "Lo de PATSA se detuvo"
    decision = delegated_push_text("Encargo · cambiar", "patsa", "DECISIÓN: ¿azul o verde?", "completed")
    assert decision == ("PATSA necesita tu decisión", "¿azul o verde?", "Necesita tu decisión")
    failed = delegated_push_text("Encargo · cambiar", "patsa", "error", "failed")
    assert failed[2] == "Necesita atención"
    # Los chats nuevos se reconocen por el metadato, no por el título.
    by_origin = delegated_push_text("Login en azul", "patsa", "PARA BRUNO: Listo.\nEJECUCIÓN: TERMINADA", "completed", "ingeniera")
    assert by_origin == ("Terminó lo de PATSA", "Listo.", "Trabajo finalizado")
    assert delegated_push_text("Login en azul", "patsa", "x", "completed", None) is None


def test_execution_titles_are_short_and_real() -> None:
    from backend.app.domain.execution_origin import clean_request_title, parse_legacy_execution_title

    assert clean_request_title(
        "Pedido de Bruno (por voz): cambiar el login de PATSA a Bienvenido. Verificar en dev."
    ) == "Cambiar el login de PATSA a Bienvenido"
    assert clean_request_title("Bruno pide que: arreglar la caja de Polo") == "Arreglar la caja de Polo"
    assert clean_request_title("Pedido de Bruno: Pedido completo: subir la versión") == "Subir la versión"
    long = clean_request_title("Bridge (backend + app móvil y web): títulos de los chats que abren las ejecuciones de los roles")
    assert len(long) <= 48 and long.endswith("…") and "Pedido" not in long
    assert parse_legacy_execution_title("Encargo · Ingeniera · Pedido de Bruno (por voz): subir…") == ("Subir…", "ingeniera")
    assert parse_legacy_execution_title("Encargo · cambiar el login") == ("Cambiar el login", "encargado")
    assert parse_legacy_execution_title("Chat normal") is None


def test_model_title_replaces_the_clean_one_unless_renamed(tmp_path: Path) -> None:
    from backend.app.application.services.voice_delegation_service import model_title

    assert model_title("«Login en azul para PATSA».") == "Login en azul para PATSA"
    assert model_title("Pedido de Bruno sobre el login") is None
    assert model_title("") is None and model_title("x " * 30) is None
    bridge = FakeBridge(["patsa"])
    replies = iter(["Login en azul de PATSA", "Otro título"])
    delegation = DelegationService(
        message_service=bridge,
        state_path=str(tmp_path / "d.json"),
        quick_model=lambda system, prompt, timeout: next(replies),
    )
    delegation._refine_title_later = lambda *args: None  # sin hilos en la prueba
    out = delegation.launch("patsa", "Pedido de Bruno: cambiar el login a azul", role="ingeniera")
    session = bridge.sessions[out.session_id]
    assert session.title == "Cambiar el login a azul" and session.origin_role == "ingeniera"  # Se lo pidió a ella
    assert delegation._refine_title(session.id, session.title, "x") == "Login en azul de PATSA"
    assert session.title == "Login en azul de PATSA"
    # Si Bruno lo renombró, no se pisa.
    assert delegation._refine_title(session.id, "Cambiar el login a azul", "x") is None
    assert session.title == "Login en azul de PATSA"


# -- charlar sin delegar ------------------------------------------------------

def test_talking_about_a_project_never_opens_another_chat(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    turn = voice.submit_text("Encargado, modificá el título del login en PATSA para que diga Bienvenido")
    # Es un turno normal del Encargado: investiga y responde él, nada se delega.
    assert turn.role.id == "encargado" and turn.delegation_action is None
    assert len(bridge.sessions) == 1
    session = bridge.sessions[turn.session_id]
    assert session.title == "Voz · Encargado" and session.workspace_path == "/ws/nienfos-platform"
    first = bridge.submitted[-1]["exec"]
    assert "investigalo vos mismo" in first
    assert "patsa: /ws/patsa" in first and "polo-barber: /ws/polo-barber" in first
    assert "work-patsa-guia" not in first  # clones de trabajo no son proyectos
    assert "/voice/executions" in first and "orden explícita" in first
    assert first.endswith("Bruno dice: modificá el título del login en PATSA para que diga Bienvenido")
    assert delegation.board() == []
    # El segundo turno de la misma sesión no repite el manual, sí el tablero.
    bridge.finish(turn.session_id, "Miré el login: el título está en el layout. ¿Lo mando a ejecutar?")
    clock[0] += timedelta(minutes=1)
    again = voice.submit_text("¿y qué color tiene el botón?")
    assert again.session_id == turn.session_id and again.role_source == "continued"
    second = bridge.submitted[-1]["exec"]
    assert "investigalo vos mismo" not in second
    assert "ejecutás sólo con su orden explícita" in second and "No hay ejecuciones lanzadas." in second
    assert len(bridge.sessions) == 1


def test_launch_needs_brunos_explicit_order(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    turn = voice.submit_text("Encargado, ¿cómo viene el login de PATSA?")
    bridge.finish(turn.session_id, "Revisé: falta el título.")
    try:
        voice.launch_execution(role_id="encargado", project="patsa", brief="Cambiar el título del login")
    except PermissionError as exc:
        assert "orden" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("must refuse without an order")
    assert delegation.board() == []
    clock[0] += timedelta(minutes=1)
    voice.submit_text("listo, mandalo a ejecutar")
    out = voice.launch_execution(role_id="encargado", project="patsa", brief="Cambiar el título del login a Bienvenido")
    assert out["action"] == "launched" and out["speech"].startswith("Lancé la ejecución en PATSA")


def test_execution_gets_the_whole_context_and_the_pin_waits(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    t1 = voice.submit_text("Encargado, en PATSA quiero que el login diga Bienvenido")
    bridge.finish(t1.session_id, "Encontré el título en el layout del login. ¿En azul?")
    clock[0] += timedelta(minutes=1)
    t2 = voice.submit_text("sí, en azul, y mandalo a ejecutar")
    out = voice.launch_execution(
        role_id="encargado", project="patsa",
        brief="Cambiar el título del login de PATSA a «Bienvenido» en azul; verificar en dev.",
    )
    child = bridge.sessions[out["session_id"]]
    assert child.workspace_path == "/ws/patsa" and child.title.startswith("Cambiar el título") and child.origin_role == "encargado"
    sent = _child_exec(bridge, child.id)
    assert "orden explícita de ejecutarlo" in sent
    assert "Cambiar el título del login de PATSA a «Bienvenido» en azul" in sent
    # La charla textual viaja sola.
    assert "Bruno: en PATSA quiero que el login diga Bienvenido" in sent
    assert "Agente: Encontré el título en el layout del login. ¿En azul?" in sent
    assert "EJECUCIÓN: TERMINADA" in sent and "DECISIÓN:" in sent
    board = delegation.board()
    assert board[0]["status"] == "trabajando" and board[0]["role"] == "encargado"
    # El pin espera: mientras el hijo trabaja no hay resultado.
    assert delegation.refresh() == [] and delegation.results() == []
    # La charla sigue con el Encargado, que ve el pin en su tablero.
    bridge.finish(t2.session_id, "Listo, lo lancé.")
    clock[0] += timedelta(minutes=1)
    voice.submit_text("¿qué más tenemos hoy?")
    assert "Tus ejecuciones en curso" in bridge.submitted[-1]["exec"]
    assert f"id {board[0]['id']} · PATSA · ejecutando" in bridge.submitted[-1]["exec"]


def test_session_is_compacted_in_background_after_launching(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    prompts: list[tuple[str, str]] = []

    def summary(system: str, prompt: str, timeout: float) -> str:
        prompts.append((system, prompt))
        return "Se lanzó el título de PATSA y espera resultado. Queda abierto: precios de Polo."

    bridge = FakeBridge(WORKSPACES)
    delegation = DelegationService(
        message_service=bridge, state_path=str(tmp_path / "d.json"),
        platform_workspace="/ws/nienfos-platform", now=lambda: clock[0],
    )
    voice = VoiceModeService(
        message_service=bridge, transcribe=lambda p, **_: "", state_path=str(tmp_path / "v.json"),
        role_workspaces={"encargado": "/ws/nienfos-platform"}, now=lambda: clock[0],
        delegation=delegation, summary_model=summary,
    )
    t1 = voice.submit_text("Encargado, hablemos de los precios de Polo y del login de PATSA")
    bridge.finish(t1.session_id, "Dale. El login de PATSA tiene el título viejo.")
    clock[0] += timedelta(minutes=1)
    t2 = voice.submit_text("listo, mandá a ejecutar lo de PATSA")
    voice.launch_execution(role_id="encargado", project="patsa", brief="Cambiar el título del login de PATSA")
    # Todavía está respondiendo: no se compacta a mitad del turno.
    assert voice.compact_pending_sessions() == []
    bridge.finish(t2.session_id, "Lancé la ejecución en PATSA.")
    assert voice.compact_pending_sessions() == ["encargado"]
    assert "Recién se lanzaron ejecuciones" in prompts[-1][0]
    assert "PATSA" in prompts[-1][1] and "Cambiar el título del login de PATSA" in prompts[-1][1]
    clock[0] += timedelta(minutes=1)
    t3 = voice.submit_text("¿y los precios de Polo?")
    assert t3.session_id != t1.session_id and t3.role.id == "encargado"
    fresh = bridge.submitted[-1]["exec"]
    assert "Se lanzó el título de PATSA y espera resultado" in fresh
    assert "investigalo vos mismo" in fresh  # sesión nueva: el manual vuelve
    assert "Tus ejecuciones en curso" in fresh
    assert voice.compact_pending_sessions() == []


def test_compaction_waits_if_bruno_keeps_talking(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    holder: dict = {}

    def summary(system: str, prompt: str, timeout: float) -> str:
        # Bruno habla mientras el resumen se calcula.
        if not holder.get("talked"):
            holder["talked"] = True
            turn = holder["voice"].submit_text("y otra cosa más")
            holder["bridge"].finish(turn.session_id, "Te escucho.")
        return "resumen"

    voice, delegation, bridge = _setup(tmp_path, clock)
    voice._summary_model = summary
    holder.update(voice=voice, bridge=bridge)
    _launch(voice, bridge, "patsa", "Cambiar el título del login de PATSA")
    session_before = voice._load_state()["sessions"]["encargado"]
    assert voice.compact_pending_sessions() == []  # la charla siguió: no se pierde
    assert voice._load_state()["sessions"]["encargado"] == session_before
    assert voice.compact_pending_sessions() == ["encargado"]


# -- resultados y modos ----------------------------------------------------------

def test_child_flag_decides_finished_stopped_decision_failed(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    a = _launch(voice, bridge, "patsa", "Cambiar el título del login de PATSA")
    b = _launch(voice, bridge, "polo-barber", "Agregar el horario de verano en Polo")
    c = _launch(voice, bridge, "sureste", "Subir las fotos nuevas de Sureste")
    d = _launch(voice, bridge, "rd-gestion-hse", "Revisar el informe de RD")
    bridge.finish(a, "Hecho.\nPARA BRUNO: Quedó en dev.\nEJECUCIÓN: TERMINADA")
    bridge.finish(b, "Probé el horario pero falta la clave del calendario.")
    bridge.finish(c, "Tengo dos fotos de portada.\nDECISIÓN: ¿la roja o la azul?")
    bridge.finish(d, "se cortó", status="failed")
    created = delegation.refresh()
    kinds = {r["project_name"]: (r["kind"], r["done"]) for r in created}
    assert kinds == {
        "PATSA": ("finished", True),
        "Polo Barber": ("stopped", False),
        "Sureste": ("decision", False),
        "RD Gestion HSE": ("failed", False),
    }
    statuses = {d["project_name"]: d["status"] for d in delegation.board()}
    assert statuses == {
        "PATSA": "terminado", "Polo Barber": "detenido",
        "Sureste": "esperando_decision", "RD Gestion HSE": "fallo",
    }
    done = {d["project_name"]: d["done"] for d in delegation.board()}
    assert done["PATSA"] is True and done["Polo Barber"] is False
    pending = delegation.results()
    assert len(pending) == 4 and all(not r["seen_at"] for r in pending)
    assert "falta la clave del calendario" in next(r for r in pending if r["project_name"] == "Polo Barber")["content"]
    assert delegation.refresh() == []  # el pin se dispara una sola vez


def test_semi_mode_asks_and_yes_opens_it_with_the_owner_role(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    assert delegation.notice_mode() == "semi"
    child = _launch(voice, bridge, "patsa", "Cambiar el título del login de PATSA", role="Tesorero")
    tesorero_session = voice._load_state()["sessions"]["tesorero"]
    clock[0] += timedelta(minutes=1)
    talk = voice.submit_text("Vendedora, ¿qué prospectos respondieron?")
    bridge.finish(talk.session_id, "Dos.")
    bridge.finish(child, "Cambié el título.\nPARA BRUNO: Quedó en dev, falta QA.\nEJECUCIÓN: TERMINADA")
    delegation.refresh()
    notice = delegation.next_notice()
    assert notice["mode"] == "semi" and notice["role_id"] == "tesorero"
    assert notice["speech"] == "Tengo novedades de lo que me pediste: Cambiar el título del login de PATSA. ¿Te cuento?"
    assert notice["role_label"] == "Tesorero" and notice["pending"] == 1
    clock[0] += timedelta(seconds=30)
    assert delegation.ack_notice(notice["id"])
    assert delegation.next_notice() is None  # no se repite la pregunta
    clock[0] += timedelta(seconds=10)
    told = voice.submit_text("sí, dale")  # Lo cuenta el Bridge, sin gastar un turno del rol.
    assert told.role.id == "tesorero" and "Quedó en dev, falta QA." in _spoken(voice, told)
    clock[0] += timedelta(seconds=30)
    turn = voice.submit_text("contame más del título del login")
    # Lo abre el Tesorero, que lanzó la ejecución, en su propia sesión.
    assert turn.role.id == "tesorero" and turn.role_source == "result"
    assert turn.session_id == tesorero_session
    sent = bridge.submitted[-1]["exec"]
    assert "Ahora quiere saber más y el tema es tuyo" in sent and "Me llegó lo de" not in sent
    assert "Cambié el título." in sent and "EJECUCIÓN: TERMINADA" in sent
    assert delegation.results() == []
    assert delegation.results(include_seen=True)[0]["seen_at"]
    # Lo próximo que diga sigue con el Tesorero.
    bridge.finish(turn.session_id, "Me llegó lo de PATSA: quedó en dev.")
    clock[0] += timedelta(minutes=1)
    follow = voice.submit_text("perfecto, ¿y qué falta?")
    assert follow.role.id == "tesorero"


def test_semi_mode_no_keeps_it_pending(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    child = _launch(voice, bridge, "patsa", "Cambiar el título del login de PATSA")
    bridge.finish(child, "Listo.\nEJECUCIÓN: TERMINADA")
    delegation.refresh()
    clock[0] += timedelta(minutes=1)
    notice = delegation.next_notice()
    delegation.ack_notice(notice["id"])
    count = len(bridge.submitted)
    turn = voice.submit_text("no, después")
    assert turn.delegation_action == "offer_declined"
    assert voice.job_view(turn.job_id)["spoken_text"] == "Dale, queda en Pendientes."
    assert len(bridge.submitted) == count  # ningún agente gastó un turno
    pending = delegation.results()
    assert [r["project_name"] for r in pending] == ["PATSA"]
    # Un «sí» más tarde ya no abre nada: la pregunta se cerró.
    clock[0] += timedelta(seconds=20)
    later = voice.submit_text("sí")
    assert later.role_source != "result"
    # Sigue en pendientes hasta abrirlo desde la lista.
    opened = voice.open_result(pending[0]["id"], text="mirá esto y pensalo en corto")
    assert opened.role_source == "result" and opened.message == "mirá esto y pensalo en corto"
    assert "Bruno abrió desde la lista de pendientes" in bridge.submitted[-1]["exec"]
    assert bridge.submitted[-1]["exec"].endswith("Bruno dice: mirá esto y pensalo en corto")
    assert delegation.results() == []


def test_semi_mode_other_topic_leaves_it_pending_and_talks_normally(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    child = _launch(voice, bridge, "patsa", "Cambiar el título del login de PATSA")
    bridge.finish(child, "Listo.\nEJECUCIÓN: TERMINADA")
    delegation.refresh()
    clock[0] += timedelta(minutes=1)
    delegation.ack_notice(delegation.next_notice()["id"])
    turn = voice.submit_text("Tesorero, ¿cuánto nos debe A Las Brasas este mes?")
    assert turn.role.id == "tesorero" and turn.role_source == "named"
    assert delegation.pending_offer(timedelta(minutes=5)) is None
    assert len(delegation.results()) == 1


def test_auto_mode_opens_right_away_whatever_the_topic(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    delegation.set_notice_mode("auto")
    child = _launch(voice, bridge, "patsa", "Cambiar el título del login de PATSA")
    bridge.finish(child, "Listo.\nPARA BRUNO: Quedó el título en dev.\nEJECUCIÓN: TERMINADA")
    delegation.refresh()
    notice = delegation.next_notice()
    assert notice["mode"] == "auto" and notice["speech"].startswith("Tengo novedades de lo que me pediste: ")
    delegation.ack_notice(notice["id"])
    assert delegation.pending_offer(timedelta(minutes=5)) is None  # no pregunta
    turn = voice.open_result(notice["id"], via="auto")
    assert turn.role.id == "encargado" and "Quedó el título en dev." in _spoken(voice, turn)
    clock[0] += timedelta(minutes=1)
    assert delegation.next_notice() is None and delegation.results() == []


def test_manual_mode_only_lists(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    delegation.set_notice_mode("manual")
    child = _launch(voice, bridge, "patsa", "Cambiar el título del login de PATSA")
    bridge.finish(child, "Listo.\nEJECUCIÓN: TERMINADA")
    delegation.refresh()
    assert delegation.next_notice() is None
    items = delegation.results()
    assert len(items) == 1 and items[0]["done"] is True
    archived = delegation.mark_result_seen(items[0]["id"])
    assert archived["seen_at"] and delegation.results() == []
    try:
        delegation.set_notice_mode("loco")
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError


def test_follow_up_goes_to_the_same_execution_chat_with_an_order(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    child = _launch(voice, bridge, "sureste", "Subir la portada de Sureste")
    bridge.finish(child, "DECISIÓN: ¿la roja o la azul?")
    delegation.refresh()
    result = delegation.results()[0]
    turn = voice.open_result(result["id"], via="manual")
    bridge.finish(turn.session_id, "Pregunta si la roja o la azul.")
    clock[0] += timedelta(minutes=1)
    voice.submit_text("¿cuál te parece mejor?")
    bridge.finish(voice._load_state()["sessions"]["encargado"], "La azul.")
    try:
        voice.message_execution(result["delegation_id"], "La azul.")
    except PermissionError:
        pass
    else:  # pragma: no cover
        raise AssertionError("an opinion is not an order")
    clock[0] += timedelta(minutes=1)
    voice.submit_text("dale, la azul, mandásela")
    out = voice.message_execution(result["delegation_id"], "Bruno elige la azul.")
    assert out["session_id"] == child and out["action"] == "forwarded"
    assert bridge.submitted[-1]["session_id"] == child
    assert delegation.board()[0]["status"] == "trabajando"
    bridge.finish(child, "Subí la azul.\nEJECUCIÓN: TERMINADA")
    assert [r["kind"] for r in delegation.refresh()] == ["finished"]


def test_board_survives_a_restart(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    child = _launch(voice, bridge, "patsa", "Cambiar el título del login de PATSA")
    again = DelegationService(
        message_service=bridge, state_path=str(tmp_path / "delegations.json"),
        platform_workspace="/ws/nienfos-platform", now=lambda: clock[0],
    )
    bridge.finish(child, "Listo.\nEJECUCIÓN: TERMINADA")
    assert [r["kind"] for r in again.refresh()] == ["finished"]


def test_old_notices_count_as_seen(tmp_path: Path) -> None:
    import json as _json

    path = tmp_path / "delegations.json"
    path.write_text(_json.dumps({"delegations": [], "notices": [
        {"id": "a", "delegation_id": "x", "speech": "viejo", "created_at": "2026-12-18T10:00:00+00:00", "delivered_at": "2026-12-18T10:01:00+00:00"},
        {"id": "b", "delegation_id": "y", "speech": "sin decir", "created_at": "2026-12-18T11:00:00+00:00", "delivered_at": None},
    ]}))
    delegation = DelegationService(message_service=FakeBridge(WORKSPACES), state_path=str(path))
    assert [r["id"] for r in delegation.results()] == ["b"]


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


def test_finished_job_summary_runs_outside_the_lock(tmp_path: Path) -> None:
    """Sonnet summaries take seconds: turns and notices must not wait for them."""
    import threading

    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    seen: list[bool] = []
    holder: dict = {}

    def summary_model(system: str, prompt: str, timeout: float) -> str:
        if system.startswith("Ponés títulos"):
            return "Título del login de PATSA"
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
    child = _launch(voice, bridge, "patsa", "Cambiar el título del login de PATSA a Bienvenido")
    bridge.finish(child, "Cambié el título del login y publiqué en dev. Corrí las pruebas.\nEJECUCIÓN: TERMINADA")

    # The phone asking for notices does not settle it with a lesser summary.
    assert delegation.next_notice() is None
    created = delegation.refresh()
    assert [n["kind"] for n in created] == ["finished"]
    assert seen == [True]  # the model ran with the lock free
    [result] = delegation.results()
    assert result["speech"].endswith("Quedó el título nuevo en dev; falta pasarlo a QA.")
    assert delegation.refresh() == []



# -- API ----------------------------------------------------------------------

def test_execution_api_against_the_app(tmp_path: Path) -> None:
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
    features = client.get("/capabilities").json()["features"]
    assert features["voice_executions_v1"] is True
    assert client.get("/voice/board").json()["items"] == []
    assert client.get("/voice/settings").json() == {"notice_mode": "semi"}
    assert client.put("/voice/settings", json={"notice_mode": "nope"}).status_code == 422
    assert client.put("/voice/settings", json={"notice_mode": "auto"}).json() == {"notice_mode": "auto"}

    def wait_job(job_id: str) -> dict:
        deadline = time.time() + 10
        while time.time() < deadline:
            view = client.get(f"/voice/jobs/{job_id}").json()
            if view["status"] in {"completed", "failed"}:
                return view
            time.sleep(0.05)
        raise AssertionError("job did not finish")

    turn = client.post(
        "/voice/turn/text",
        json={"text": "Encargado, ¿qué tiene el README de demo encargo?"},
    ).json()
    assert turn["delegation_action"] is None
    wait_job(turn["job_id"])
    assert client.get("/voice/board").json()["items"] == []
    refused = client.post(
        "/voice/executions",
        json={"role": "encargado", "project": "demo-encargo", "brief": "Agregar una línea al README"},
    )
    assert refused.status_code == 409
    # Pasárselo a otro rol, sólo si Bruno lo dijo. Y nunca lanza nada.
    handoff = {"role": "encargado", "to": "ingeniera", "project": "demo-encargo", "text": "Agregar una línea al README"}
    assert client.post("/voice/handoffs", json=handoff).status_code == 409
    wait_job(client.post("/voice/turn/text", json={"text": "pasáselo a la Ingeniera"}).json()["job_id"])
    assert client.post("/voice/handoffs", json=handoff | {"to": "nadie"}).status_code == 422
    passed = client.post("/voice/handoffs", json=handoff)
    assert passed.status_code == 201 and passed.json()["role"] == "ingeniera"
    assert client.get("/voice/board").json()["items"] == []
    assert client.post(f"/voice/results/{passed.json()['id']}/seen").status_code < 300

    order = client.post("/voice/turn/text", json={"text": "listo, mandalo a ejecutar"}).json()
    wait_job(order["job_id"])
    launched = client.post(
        "/voice/executions",
        json={"role": "encargado", "project": "demo-encargo", "brief": "Agregar una línea al README"},
    )
    assert launched.status_code == 200, launched.text
    body = launched.json()
    session = client.get(f"/sessions/{body['session_id']}").json()
    assert session["workspace_path"].endswith("demo-encargo")
    assert session["title"].startswith("Agregar una línea") and session["origin_role"] == "encargado"
    card = next(c for c in client.get("/sessions/page").json()["items"] if c["id"] == body["session_id"])
    assert card["origin_role"] == "encargado" and not card["title"].startswith("Encargo")

    deadline = time.time() + 15
    notice = None
    while time.time() < deadline:
        response = client.get("/voice/notices/next")
        if response.status_code == 200:
            notice = response.json()
            break
        time.sleep(0.1)
    assert notice is not None and notice["mode"] == "auto"
    assert notice["kind"] == "resumen"
    assert client.post(f"/voice/notices/{notice['id']}/ack").json() == {"acknowledged": True}
    listing = client.get("/voice/results").json()
    assert listing["pending"] == 1 and listing["items"][0]["project_name"] == "Demo Encargo"
    result = listing["items"][0]["id"]
    assert listing["pending_by_role"] == {"encargado": 1, "vendedora": 0, "tesorero": 0, "ingeniera": 0}
    assert listing["role"] is None
    mine = client.get("/voice/results?role=encargado").json()
    assert mine["pending"] == 1 and mine["role"] == "encargado"
    other = client.get("/voice/results?role=ingeniera").json()
    assert other["pending"] == 0 and other["items"] == []
    assert other["pending_by_role"]["encargado"] == 1
    assert client.get("/voice/results?role=nadie").status_code == 422

    opened = client.post(f"/voice/results/{notice['id']}/open", json={"via": "auto"})
    assert opened.status_code == 202, opened.text
    assert opened.json()["role_id"] == "encargado" and opened.json()["role_source"] == "notice"
    wait_job(opened.json()["job_id"])
    said = client.get(f"/voice/jobs/{opened.json()['job_id']}").json()
    assert said["track_heard"] and said["spoken_text"].startswith("Tengo novedades de Nienfos.")
    letters = sum(c.isalnum() for c in said["spoken_text"])
    assert client.post(f"/voice/jobs/{opened.json()['job_id']}/heard", json={"letters": letters, "done": True}).status_code == 204
    assert client.post(f"/voice/results/{result}/open", json={}).status_code == 202
    assert client.get("/voice/results").json()["pending"] == 0
    assert client.get("/voice/results?told=true").json()["items"][0]["told_at"]
    assert client.get("/voice/results?all=true").json()["items"][0]["seen_at"]
    assert client.post("/voice/results/nope/open", json={}).status_code == 404
    assert client.post("/voice/results/nope/seen").status_code == 404

    follow = client.post(
        f"/voice/executions/{body['execution_id']}/message", json={"text": "pasalo a QA"}
    )
    assert follow.status_code == 409  # lo último que dijo Bruno no es una orden
    order = client.post("/voice/turn/text", json={"text": "dale, pasalo a QA"}).json()
    wait_job(order["job_id"])
    follow = client.post(
        f"/voice/executions/{body['execution_id']}/message", json={"text": "pasalo a QA"}
    )
    assert follow.status_code == 200 and follow.json()["session_id"] == body["session_id"]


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
    # Real voice (the Bridge checks there is a human voice before sending).
    import wave

    with wave.open("frontend/mobile_app/test/fixtures/voice_vad/speech_silence.wav") as wav:
        speech = wav.readframes(wav.getnframes())
    assert client.post(f"/voice/stream/{sid}/audio", content=speech[:64000]).status_code == 200
    turn = client.post(f"/voice/stream/{sid}/finish", content=speech[64000:])
    assert turn.status_code == 202, turn.text
    assert turn.json()["role_id"] == "tesorero" and turn.json()["message"] == "hola"
    assert client.post(f"/voice/stream/{sid}/audio", content=b"\x00").status_code == 404
    assert client.post("/voice/stream/nope/finish", content=b"\x00").status_code == 404


def test_pending_results_are_kept_per_role(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    delegation.set_notice_mode("manual")
    patsa = _launch(voice, bridge, "patsa", "Cambiar el título del login de PATSA", role="Encargado")
    clock[0] += timedelta(minutes=1)
    sdk = _launch(voice, bridge, "nienfos-platform", "Separar los pendientes por rol", role="Ingeniera")
    clock[0] += timedelta(minutes=1)
    sureste = _launch(voice, bridge, "nienfos-platform", "Ordenar los avisos del Bridge", role="Ingeniera")
    for child in (patsa, sdk, sureste):
        bridge.finish(child, "Listo.\nEJECUCIÓN: TERMINADA")
    delegation.refresh()
    assert delegation.pending_by_role() == {"encargado": 1, "vendedora": 0, "tesorero": 0, "ingeniera": 2}
    assert [r["project_name"] for r in delegation.results(role_id="encargado")] == ["PATSA"]
    ingeniera = delegation.results(role_id="ingeniera")
    assert {r["role_id"] for r in ingeniera} == {"ingeniera"} and len(ingeniera) == 2
    assert delegation.results(role_id="vendedora") == []
    assert len(delegation.results()) == 3  # sin filtro: como antes, todos

    # Abrir uno de la Ingeniera sigue la charla con ella y no toca los del Encargado.
    turn = voice.open_result(ingeniera[0]["id"])
    assert turn.role.id == "ingeniera"
    assert delegation.pending_by_role()["ingeniera"] == 1
    assert delegation.pending_by_role()["encargado"] == 1
    # Charlar con otro rol tampoco los marca vistos.
    clock[0] += timedelta(minutes=1)
    talk = voice.submit_text("Vendedora, ¿qué prospectos respondieron?")
    bridge.finish(talk.session_id, "Dos.")
    assert delegation.pending_by_role() == {"encargado": 1, "vendedora": 0, "tesorero": 0, "ingeniera": 1}


def test_forward_from_another_role_keeps_the_owner_pending(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    delegation.set_notice_mode("manual")
    child = _launch(voice, bridge, "sureste", "Subir la portada de Sureste", role="Encargado")
    bridge.finish(child, "DECISIÓN: ¿la roja o la azul?")
    delegation.refresh()
    execution = delegation.results(role_id="encargado")[0]["delegation_id"]
    # Otro rol le manda algo a esa ejecución: el pendiente del Encargado queda.
    delegation.forward(execution, "Dato de la Vendedora: el cliente prefiere azul.", by_role="vendedora")
    assert delegation.pending_by_role()["encargado"] == 1
    # Si lo manda el propio Encargado, el resultado viejo queda superado.
    delegation.forward(execution, "Bruno elige la azul.", by_role="encargado")
    assert delegation.pending_by_role()["encargado"] == 0


def test_notices_say_the_role_and_can_be_filtered(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    voice, delegation, bridge = _setup(tmp_path, clock)
    a = _launch(voice, bridge, "patsa", "Cambiar el título del login de PATSA", role="Encargado")
    clock[0] += timedelta(minutes=1)
    b = _launch(voice, bridge, "nienfos-platform", "Separar los pendientes por rol", role="Ingeniera")
    bridge.finish(a, "Listo.\nEJECUCIÓN: TERMINADA")
    bridge.finish(b, "Listo.\nEJECUCIÓN: TERMINADA")
    delegation.refresh()
    only = delegation.next_notice(role_id="ingeniera")
    # Un solo aviso para los dos roles: filtrar sólo pregunta si ese rol tiene algo.
    assert only["kind"] == "resumen" and only["pending_all"] == 2
    assert delegation.next_notice(role_id="tesorero") is None
    assert delegation.next_notice()["id"] == only["id"]

