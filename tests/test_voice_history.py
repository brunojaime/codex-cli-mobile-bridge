"""Charla de cada rol: separada, limpia y completa aunque la sesión rote."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.app.application.services.voice_delegation_service import DelegationService
from backend.app.application.services.voice_mode_service import VoiceModeService
from tests.test_voice_delegation import WORKSPACES, FakeBridge
from tests.test_voice_mode import _client

START = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)


class Bridge(FakeBridge):
    """Messages with time and jobs tied to them, like the real store."""

    def __init__(self, clock: list[datetime]) -> None:
        super().__init__(WORKSPACES)
        self.clock = clock

    def create_session(self, **kwargs):
        session = super().create_session(**kwargs)
        session.created_at = self.clock[0]
        return session

    def submit_message(self, message, *, session_id, execution_message):
        self.clock[0] += timedelta(seconds=5)
        job = super().submit_message(
            message, session_id=session_id, execution_message=execution_message
        )
        said, reply = self.messages[session_id][-2:]
        said.created_at = self.clock[0]
        reply.created_at = self.clock[0] + timedelta(microseconds=20)
        said.job_id, reply.job_id = None, job.id
        job.user_message_id, job.assistant_message_id = said.id, reply.id
        return job

    def list_sessions(self):
        return list(self.sessions.values())

    def list_recent_messages(self, session_id, *, limit):
        return self.messages.get(session_id, [])[-limit:]

    def cancel_job(self, job_id):
        job = self.jobs[job_id]
        self.finish(job.session_id, "Cancelled by user.", status="cancelled")
        return job


@pytest.fixture
def setup(tmp_path: Path):
    clock = [START]
    bridge = Bridge(clock)
    delegation = DelegationService(
        message_service=bridge,
        state_path=str(tmp_path / "delegations.json"),
        platform_workspace="/ws/nienfos-platform",
        now=lambda: clock[0],
    )

    def service() -> VoiceModeService:
        return VoiceModeService(
            message_service=bridge,
            transcribe=lambda *_, **__: "",
            state_path=str(tmp_path / "voice.json"),
            now=lambda: clock[0],
            delegation=delegation,
        )

    return service, bridge, delegation, clock


def _lines(chat: list[dict]) -> list[str]:
    return [("Bruno: " if i["from_bruno"] else "Rol: ") + i["text"] for i in chat]


def test_each_role_has_its_own_clean_chat(setup) -> None:
    service, bridge, _, _ = setup
    voice = service()
    one = voice.submit_text("¿cómo va el SDK?", forced_role_id="ingeniera")
    bridge.finish(one.session_id, "Está listo. ¿Lo publico?\n\n[[opciones: Sí, publicalo | No]]")
    two = voice.submit_text("Tesorero, ¿cuánto nos deben?", forced_role_id="ingeniera")
    bridge.finish(two.session_id, "Dos facturas.")

    chats = voice.history()
    assert set(chats) == {"encargado", "vendedora", "tesorero", "ingeniera"}
    assert _lines(chats["ingeniera"]) == [
        "Bruno: ¿cómo va el SDK?", "Rol: Está listo. ¿Lo publico?",
    ]
    assert _lines(chats["tesorero"]) == ["Bruno: ¿cuánto nos deben?", "Rol: Dos facturas."]
    assert chats["encargado"] == [] and chats["vendedora"] == []
    # La pregunta abierta conserva los botones y cada línea dice su turno.
    assert chats["ingeniera"][-1]["options"] == ["Sí, publicalo", "No"]
    assert {i["job_id"] for i in chats["ingeniera"]} == {one.job_id}
    assert "[[" not in str(chats) and "Bruno dice" not in str(chats)

    voice.submit_text("Sí, publicalo", forced_role_id="ingeniera")
    chat = voice.history(role_id="ingeniera")["ingeniera"]
    assert [i["options"] for i in chat] == [[], [], [], []]
    assert chat[-1]["status"] == "pending" and chat[-1]["text"] == ""


def test_history_survives_rotation_and_restart(setup) -> None:
    service, bridge, _, clock = setup
    voice = service()
    first = voice.submit_text("lo de antes", forced_role_id="ingeniera")
    bridge.finish(first.session_id, "Quedó hecho.")
    clock[0] += timedelta(hours=3)
    assert voice.rotate_idle_sessions() == ["ingeniera"]
    assert next(r for r in voice.roles() if r["id"] == "ingeniera")["session_id"] is None
    expected = ["Bruno: lo de antes", "Rol: Quedó hecho."]
    assert _lines(voice.history()["ingeniera"]) == expected

    again = service()  # el Bridge se reinició
    assert _lines(again.history()["ingeniera"]) == expected
    second = again.submit_text("lo de ahora", forced_role_id="ingeniera")
    assert second.session_id != first.session_id
    bridge.finish(second.session_id, "Va.")
    assert _lines(again.history()["ingeniera"]) == [
        *expected, "Bruno: lo de ahora", "Rol: Va.",
    ]
    assert _lines(again.history(limit=2)["ingeniera"]) == ["Bruno: lo de ahora", "Rol: Va."]
    # Aunque Bruno le cambie el título, sigue siendo de ella.
    bridge.sessions[second.session_id].title = "Otra cosa"
    assert _lines(service().history()["ingeniera"])[-1] == "Rol: Va."


def test_sessions_from_before_the_record_are_found_by_title(setup) -> None:
    service, bridge, _, _ = setup
    old = bridge.create_session(title="Voz · Encargado")
    bridge.submit_message("hola", session_id=old.id, execution_message="PROMPT hola")
    bridge.finish(old.id, "Hola Bruno.")
    other = bridge.create_session(title="Arreglar la voz")
    bridge.submit_message("nada", session_id=other.id, execution_message="nada")
    chats = service().history()
    assert _lines(chats["encargado"]) == ["Bruno: hola", "Rol: Hola Bruno."]


def test_a_continued_turn_shows_once(setup) -> None:
    service, bridge, _, _ = setup
    voice = service()
    first = voice.submit_text("quería saber", forced_role_id="ingeniera")
    second = voice.submit_text("si sigue andando", continues=first.job_id)
    bridge.finish(second.session_id, "Sigue.")
    assert _lines(service().history()["ingeniera"]) == [
        "Bruno: quería saber si sigue andando", "Rol: Sigue.",
    ]


def test_failed_and_cancelled_turns_say_so(setup) -> None:
    service, bridge, _, _ = setup
    voice = service()
    one = voice.submit_text("uno", forced_role_id="ingeniera")
    bridge.finish(one.session_id, "sin red", status="failed")
    two = voice.submit_text("dos", forced_role_id="ingeniera")
    bridge.cancel_job(two.job_id)
    chat = voice.history()["ingeniera"]
    assert _lines(chat) == [
        "Bruno: uno", "Rol: No pude terminarlo. sin red",
        "Bruno: dos", "Rol: Se frenó antes de terminar.",
    ]


def _result(bridge, delegation, role: str) -> str:
    launched = delegation.launch("nienfos-platform", "Arreglá el ingreso de la app", role=role)
    bridge.submitted.clear()
    for message in bridge.messages[launched.session_id]:
        message.updated_at = "2026-12-22T10:00:00"
    bridge.finish(launched.session_id, "PARA BRUNO: quedó.\nEJECUCIÓN: TERMINADA")
    delegation.briefing.run = lambda job: job()
    return delegation.refresh()[0]["id"]


def test_notice_stays_in_the_chat_of_its_role_until_opened(setup) -> None:
    service, bridge, delegation, clock = setup
    voice = service()
    result = _result(bridge, delegation, "ingeniera")
    assert voice.history()["ingeniera"] == [], "todavía no se anunció"
    notice = delegation.next_notice()
    delegation.ack_notice(notice["id"])
    chat = voice.history()["ingeniera"]
    assert chat[-1]["notice_id"] == notice["id"] and chat[-1]["text"].endswith("¿Te cuento?")
    assert voice.history()["encargado"] == []

    voice.open_result(notice["id"], via="auto")
    # Automático: lo contó el Bridge solo, Bruno no dijo nada.
    [line] = _lines(voice.history()["ingeniera"])
    assert line.startswith("Rol: Tengo novedades de Nienfos.")
    assert result == delegation.results(told=True)[0]["id"]


def test_own_chat_words_do_not_answer_the_question_of_another_role(setup) -> None:
    service, bridge, delegation, clock = setup
    voice = service()
    _result(bridge, delegation, "ingeniera")
    delegation.ack_notice(delegation.next_notice()["id"])

    turn = voice.submit_text("dale", forced_role_id="encargado", own_chat=True)
    assert turn.role.id == "encargado" and turn.delegation_action is None
    assert delegation.pending_offer(timedelta(minutes=3)) is not None

    clock[0] += timedelta(seconds=1)
    assert delegation.pending_by_role()["ingeniera"] == 1


def test_declined_offer_is_kept_in_the_chat(setup) -> None:
    service, bridge, delegation, _ = setup
    voice = service()
    _result(bridge, delegation, "ingeniera")
    delegation.ack_notice(delegation.next_notice()["id"])
    turn = voice.submit_text("Ahora no", forced_role_id="ingeniera", own_chat=True)
    assert turn.delegation_action == "offer_declined"
    chat = service().history()["ingeniera"]
    assert _lines(chat)[-2] == "Bruno: Ahora no" and "queda en Pendientes" in chat[-1]["text"]
    assert chat[-1]["job_id"] == turn.job_id


def test_older_apps_still_answer_the_offer_from_any_role(setup) -> None:
    service, bridge, delegation, _ = setup
    voice = service()
    _result(bridge, delegation, "ingeniera")
    delegation.ack_notice(delegation.next_notice()["id"])
    turn = voice.submit_text("dale", forced_role_id="encargado")
    assert turn.role.id == "ingeniera" and turn.delegation_action == "briefing"


def test_history_api(tmp_path: Path) -> None:
    client = _client(tmp_path)
    assert client.get("/capabilities").json()["features"]["voice_history_v1"] is True
    sent = client.post(
        "/voice/turn/text",
        json={"text": "hola", "role_id": "tesorero", "own_chat": True},
    )
    assert sent.status_code == 202
    body = client.get("/voice/history").json()["roles"]
    assert body["tesorero"][0]["text"] == "hola"
    assert body["tesorero"][0]["job_id"] == sent.json()["job_id"]
    assert body["encargado"] == []
    assert set(client.get("/voice/history?role=tesorero").json()["roles"]) == {"tesorero"}
    assert client.get("/voice/history?role=nadie").status_code == 422
