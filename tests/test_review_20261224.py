"""Revisión del 24/12/2026: lo que se perdía, se repetía o salía sin el sí de Bruno. Cada prueba fallaba con lo instalado ese día."""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backend.app.api.owner_device import agent_behind
from backend.app.application.services.message_service import MessageService
from backend.app.application.services.voice_delegation_service import FAILED, FINISHED, STOPPED, WAITING, WORKING, is_explicit_order
from backend.app.budget.governor import PAUSED, READY, RUNNING
from backend.app.infrastructure.execution.execution_guard import forbidden
from backend.app.novelties.fixes import ASK, QUEUED
from backend.app.novelties.inbox import Inbox
from tests.test_budget import Desk
from tests.test_fixes import CLOSED, Shop
from tests.test_novelties_desk import NOW, give, row
from tests.test_voice_delegation import _setup

AT = datetime(2026, 12, 24, 15, tzinfo=timezone.utc)


@pytest.fixture
def shop(tmp_path):
    return Shop(tmp_path)


def boom(*_a, **_k):
    raise sqlite3.OperationalError("database is locked")


# -- avisos y órdenes que se perdían -------------------------------------------------------

def test_the_board_never_drops_what_is_still_open(tmp_path):
    clock = [AT]
    _, delegation, bridge = _setup(tmp_path, clock)
    decision = delegation.launch("patsa", "Cambiar el color del login", role="encargado")
    bridge.finish(decision.session_id, "DECISIÓN: ¿azul o verde?")
    running = delegation.launch("patsa", "Un trabajo muy largo de catálogo", role="encargado")
    waits = delegation.launch("patsa", "Encender el recordatorio", role="encargado")
    bridge.finish(waits.session_id, "ESPERA: meta.plantilla recordatorio | encenderlo en dev")
    for n in range(70):
        clock[0] += timedelta(minutes=1)
        done = delegation.launch("patsa", f"Trabajo corto número {n}", role="encargado")
        bridge.finish(done.session_id, CLOSED)
        delegation.refresh()
    board = {d["id"]: d["status"] for d in delegation.board()}
    assert (board.get(decision.delegation_id), board.get(running.delegation_id), board.get(waits.delegation_id)) == (WAITING, WORKING, STOPPED)
    assert len(board) <= 60
    bridge.finish(running.session_id, CLOSED)
    assert [n["delegation_id"] for n in delegation.refresh()] == [running.delegation_id]


def test_a_question_that_could_not_be_told_is_told_later(shop, monkeypatch):
    receive = shop.box.inbox.receive
    monkeypatch.setattr(shop.box.inbox, "receive", boom)
    with pytest.raises(sqlite3.OperationalError):
        shop.report(necesita=["plata"])
    shop.told.clear()
    monkeypatch.setattr(shop.box.inbox, "receive", receive)
    shop.step()
    shop.step()
    assert [t["topic"] for t in shop.told] == ["correcciones:pregunta"]


def test_something_serious_is_told_even_if_the_first_warning_failed(shop, monkeypatch):
    receive = shop.box.inbox.receive
    monkeypatch.setattr(shop.box.inbox, "receive", boom)
    with pytest.raises(sqlite3.OperationalError):
        shop.report(ambiente="produccion", gravedad="grave", impacto="datos_expuestos")
    monkeypatch.setattr(shop.box.inbox, "receive", receive)
    shop.step()
    shop.step()
    urgent = [i for i in shop.box.inbox.view(hours=48)["paso"] if i["nivel"] == "urgente"]
    assert len(urgent) == 1 and "Peloteo" in urgent[0]["que"]


def test_a_cut_while_queueing_a_fix_does_not_stop_every_other_one(shop, monkeypatch):
    real, calls = shop.fixes._set, []

    def cut(id, **values):
        if values.get("state") == QUEUED and not calls:
            calls.append(id)
            raise sqlite3.OperationalError("database is locked")
        return real(id, **values)

    monkeypatch.setattr(shop.fixes, "_set", cut)
    with pytest.raises(sqlite3.OperationalError):
        shop.report()
    shop.fixes.tick()
    id = calls[0]
    assert shop.row(id)["state"] == QUEUED and shop.row(id)["tries"] == 1
    assert len([i for i in shop.governor.titles() if "Peloteo" in i]) == 1


# -- órdenes que se repetían ------------------------------------------------------------------

def test_a_launch_that_could_not_be_noted_is_not_launched_twice(tmp_path, monkeypatch):
    d = Desk(tmp_path)
    id = d.add()["id"]
    real, cut = d.governor._set, []

    def fail(item, **values):
        if values.get("delegation") and not cut:
            cut.append(1)
            raise sqlite3.OperationalError("database is locked")
        return real(item, **values)

    monkeypatch.setattr(d.governor, "_set", fail)
    d.tick()
    for _ in range(30):
        d.tick()
    assert len(d.delegation.board()) == 1 and len(d.bridge.submitted) == 1
    assert d.item(id)["state"] == RUNNING and d.item(id)["delegation"] == d.delegation.board()[0]["id"]


def test_the_same_order_sent_again_is_the_same_execution(tmp_path):
    voice, delegation, bridge = _setup(tmp_path, [AT])
    voice.submit_text("Encargado, dale, mandalo")
    first = voice.launch_execution(role_id="encargado", project="patsa", brief="Cambiar el título del login")
    again = voice.launch_execution(role_id="encargado", project="patsa", brief="Cambiar  el título del login\n")
    other = voice.launch_execution(role_id="encargado", project="patsa", brief="Corregir el pie de página")  # «Mandá los dos».
    assert again["execution_id"] == first["execution_id"] != other["execution_id"]
    assert len(delegation.board()) == 2


def test_an_order_given_again_later_does_run_again(tmp_path):
    voice, delegation, bridge = _setup(tmp_path, [AT])
    turn = voice.submit_text("Encargado, dale, mandalo")
    first = voice.launch_execution(role_id="encargado", project="patsa", brief="Correr la revisión completa")
    bridge.finish(first["session_id"], CLOSED)
    bridge.finish(turn.session_id, "Listo.")
    voice.submit_text("Encargado, mandalo de nuevo")
    assert voice.launch_execution(role_id="encargado", project="patsa", brief="Correr la revisión completa")["execution_id"] != first["execution_id"]


def test_a_launch_that_cannot_be_written_does_not_leave_an_agent_nobody_follows(tmp_path, monkeypatch):
    _, delegation, bridge = _setup(tmp_path, [AT])

    def full(_data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(delegation, "_save", full)
    with pytest.raises(OSError):
        delegation.launch("patsa", "Cambiar el título del login", role="encargado")
    assert bridge.submitted == []


def test_an_execution_that_never_started_is_said(tmp_path, monkeypatch):
    """El Bridge murió entre anotarla y mandarla."""
    clock = [AT]
    _, delegation, bridge = _setup(tmp_path, clock)
    submit = bridge.submit_message
    monkeypatch.setattr(bridge, "submit_message", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        delegation.launch("patsa", "Cambiar el título del login", role="encargado", key="orden-1")
    monkeypatch.setattr(bridge, "submit_message", submit)
    clock[0] += timedelta(minutes=5)
    delegation.refresh()
    assert delegation.board()[0]["status"] == FAILED and "no llegó a arrancar" in delegation.board()[0]["summary"]
    again = delegation.launch("patsa", "Cambiar el título del login", role="encargado", key="orden-1")
    assert len(delegation.board()) == 1 and len(bridge.submitted) == 1 and delegation.get(again.delegation_id)["status"] == WORKING


# -- sin el sí de Bruno ---------------------------------------------------------------------------

def test_opening_a_result_is_not_an_order(tmp_path):
    voice, delegation, bridge = _setup(tmp_path, [AT])
    out = delegation.launch("patsa", "Revisar por qué la seña no se suma y se publica dos veces", role="encargado", automatic="La seña no se suma y el aviso se publica dos veces")
    bridge.finish(out.session_id, "PARA BRUNO: encontré la causa.\nEJECUCIÓN: TERMINADA")
    delegation.refresh()
    voice.open_result(delegation.results()[0]["id"])
    with pytest.raises(PermissionError):
        voice.launch_execution(role_id="encargado", project="patsa", brief="Corregir la seña en producción")


@pytest.mark.parametrize("words", [
    "Sí, pero todavía no", "Dale, pero esperá a mañana", "Listo, no hagas nada", "Bueno, no", "Bueno, después vemos", "Sí, no lo subas todavía",
    "Bueno, pará", "Listo, frená todo", "Dale, cancelalo", "Ok, por ahora no", "Perfecto, gracias", "Bueno, dejalo para mañana",
])
def test_words_that_hold_are_not_an_order(words):
    assert not is_explicit_order(words)


@pytest.mark.parametrize("words", [
    "Quiero que mande los 7", "Sí, mandá los siete", "Arreglalo y no toques producción", "Dale para adelante, no puede salir cualquier cosa", "Hacelo pero no lo publiques",
    "Dale, mandalo y no esperes", "Sí", "Dale", "No, mandalo a Polo", "Perfecto, hacelo", "Sí, gracias", "Bueno, dale", "No pares, seguí", "Sí, no hay problema, mandalo",
])
def test_real_orders_still_pass(words):
    assert is_explicit_order(words)


def test_a_correction_that_waited_for_something_goes_on_with_its_brake(shop):
    out = shop.report()
    shop.step()
    work = shop.row(out["id"])["delegation"]
    shop.done(work, "Falta que aprueben.\nESPERA: meta.plantilla aviso | encenderlo en dev")
    shop.delegation.resume_on_fact(work, "aprobada")
    assert shop.bridge.submitted[-1]["guarded"]


@pytest.mark.parametrize("command", [
    "npx wrangler --env production deploy", "npx wrangler -c wrangler.prod.jsonc deploy", "wrangler --config=wrangler.production.toml deploy", "PROD=1 npm run deploy",
    "git push origin :main", "git push origin --delete feat/x",
    "curl -X POST http://127.0.0.1:8000/jobs/1/interactions/2 -d '{\"action\":\"allow\"}'", "curl 127.0.0.1:8000/voice/turn/text -d '{\"text\":\"dale\"}'",
])
def test_the_guard_also_cuts(command):
    assert forbidden(command)


@pytest.mark.parametrize("command", [
    "npx wrangler --env dev deploy", "npx wrangler -c wrangler.dev.jsonc deploy", "git push origin feat/x:feat/x", "git push origin HEAD:main", "git log --oneline origin/main",
    "curl -s http://127.0.0.1:8000/voice/fallas/fabc", "curl -s -X POST http://127.0.0.1:8000/voice/fallas/fabc/cierre -d '{}'", "npm run build # producto",
])
def test_the_guard_still_lets_through(command):
    assert not forbidden(command)


# -- reinicio ---------------------------------------------------------------------------------------

def test_a_restart_does_not_pause_agents_that_survive_it(tmp_path):
    """Corren aparte del Bridge: frenarlos sólo pierde trabajo."""
    d = Desk(tmp_path)
    id = d.add()["id"]
    d.tick()
    d.bridge.job_survives_restart = lambda _job: True
    d.restarting = 1  # Lo que se espera es otra cosa.
    d.tick()
    assert d.item(id)["state"] == RUNNING and d.cancelled == []
    d.bridge.job_survives_restart = lambda _job: False
    d.tick()
    assert d.item(id)["state"] == PAUSED


# -- disco lleno, archivos rotos, avisos -------------------------------------------------------------

def test_an_agent_can_be_stopped_without_room_to_write(monkeypatch):
    stopped = []
    service = object.__new__(MessageService)
    service._execution_provider = SimpleNamespace(cancel_job=lambda id: stopped.append(id) or True)
    monkeypatch.setattr(service, "get_job", boom, raising=False)
    with pytest.raises(RuntimeError, match="Lo frené"):
        service.cancel_job("j1")
    assert stopped == ["j1"]


def test_a_damaged_board_is_kept_aside_before_starting_again(tmp_path):
    voice, delegation, _ = _setup(tmp_path, [AT])
    (tmp_path / "voice.json").write_text("{} }")
    voice.submit_text("Encargado, hola")
    assert [p.read_text() for p in tmp_path.glob("voice.json.danado-*")] == ["{} }"]
    (tmp_path / "delegations.json").write_text('{"delegations": [{"id": "abc"')
    delegation.launch("patsa", "Cambiar el título del login", role="encargado")
    assert [p.read_text() for p in tmp_path.glob("delegations.json.danado-*")] == ['{"delegations": [{"id": "abc"']


def test_the_warning_of_one_role_that_fails_does_not_silence_the_others(tmp_path):
    clock, sent = [NOW], []

    def notify(notice):
        if notice["role"] == "encargado" and not sent:
            raise RuntimeError("no se pudo")
        sent.append(notice)

    inbox = Inbox(tmp_path / "b.sqlite3", notify, now=lambda: clock[0])
    give(inbox, row("a", role="encargado", level="urgente", title="Uno"), row("b", role="tesorero", level="urgente", title="Dos"))
    with pytest.raises(RuntimeError):
        inbox.tick()
    inbox.tick()
    inbox.tick()
    assert sorted(n["summary"] for n in sent) == ["Dos", "Uno"]


def test_the_same_message_for_an_execution_is_sent_once(tmp_path):
    voice, delegation, bridge = _setup(tmp_path, [AT])
    out = delegation.launch("patsa", "Cambiar el color del login", role="encargado")
    bridge.finish(out.session_id, "DECISIÓN: ¿azul o verde?")
    delegation.refresh()
    voice.submit_text("Encargado, dale, mandale que azul")
    before = len(bridge.submitted)
    for _ in range(2):
        voice.message_execution(out.delegation_id, "Azul", role_id="encargado")
    assert len(bridge.submitted) + len(bridge.steered) == before + 1


@pytest.mark.parametrize("words", ["No hace falta", "No pasa nada", "Dale, no hace falta", "Bueno, dejalo", "Listo, gracias", "Dale, frenalo", "Ok, esperá"])
def test_more_words_that_hold(words):
    assert not is_explicit_order(words)


@pytest.mark.parametrize("words", ["Dale, no pasa nada", "Bueno, dejalo listo y publicalo", "Dale, esperá a que termine y después mandalo", "Sí, mandalo y no toques nada más", "Dale, para mañana lo quiero",
                                   "Listo, dejalo andando", "Sí, no hagas nada más que eso y publicalo"])
def test_more_orders_that_pass(words):
    assert is_explicit_order(words)


@pytest.mark.parametrize(("table", "agent"), [
    ({50: (40, "curl x"), 40: (30, "zsh"), 30: (1, "python agent_host.py /datos/agentes/j1 4")}, True),
    ({50: (40, "curl x"), 40: (30, "claude"), 30: (1, "python agent_host.py /otro/agentes/j1 4")}, False),   # De otro Bridge.
    ({50: (1, "tailscaled")}, False), ({50: (os.getpid(), "claude -p")}, True), ({}, False),
])
def test_who_is_an_agent(table, agent):
    scope = {"bridge_peer": ("127.0.0.1", 5000)}
    look = lambda _p: "p9\nn127.0.0.1:8000->127.0.0.1:5000\np50\nn127.0.0.1:5000->127.0.0.1:8000\n"  # noqa: E731
    assert agent_behind(scope, "/datos/agentes", look, lambda: table) is agent
    assert not agent_behind({"bridge_peer": ("100.64.0.7", 5000)}, "/datos/agentes", look, lambda: table)
