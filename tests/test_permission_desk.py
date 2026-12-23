"""Permisos que esperan a Bruno: avisan en el momento, se contestan desde Pendientes y nadie los concede por él."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backend.app.application.services.permission_desk import PermissionDesk, ask_for_push, marks
from backend.app.application.services.voice_delegation_service import is_quiet
from backend.app.novelties.desk import permission_push, permission_push_off


def card(job="j1", request="r1", *, kind="permission", tool="Bash", command="rm -f $D/*.tmp", session="s1"):
    data = {"command": command, "description": "Borrar temporales"} if tool == "Bash" else {"questions": [{"question": "¿Azul?"}]}
    return {"job_id": job, "session_id": session, "session_title": "Arreglo", "workspace_name": "polo",
            "pending": [{"request_id": request, "kind": kind, "title": "Bash", "detail": "$ " + command, "tool_name": tool, "input": data, "suggestions": []}]}


class Team(SimpleNamespace):
    host, label = "lenovo", "Lenovo"

    def waiting(self):
        if self.down:
            raise OSError("sin conexión")
        return self.cards

    def answer(self, job, request, decision):
        self.sent.append((job, request, decision))
        return self.ok


def desk(tmp_path, *, automatic=False, at=datetime(2026, 12, 23, 15, tzinfo=timezone.utc)):
    d = SimpleNamespace(cards=[], sent=[], told=[], off=[], clock=[at], ok=True, team=Team(cards=[], down=False, sent=[], ok=True))
    d.desk = PermissionDesk(path=tmp_path / "permisos.sqlite3", waiting=lambda: d.cards, respond=lambda *a: d.sent.append(a) or d.ok,
                            about=lambda s: {"project": "Polo", "role_id": "ingeniera", "automatic": automatic}, sources=lambda: [d.team],
                            notify=d.told.append, forget=d.off.append, quiet=is_quiet, now=lambda: d.clock[0])
    return d


def test_it_tells_once_at_the_moment_and_the_tap_reaches_the_job(tmp_path):
    d = desk(tmp_path)
    d.cards = [card()]
    d.desk.tick()
    d.clock[0] += timedelta(minutes=4)
    d.desk.tick()
    assert len(d.told) == 1
    (item,) = d.desk.view()["esperan"]
    assert (item["project"], item["role"], item["waiting_seconds"], item["marks"], item["description"]) == ("Polo", "ingeniera", 240, ["borra archivos"], "Borrar temporales")
    assert d.desk.answer(item["id"], {"action": "allow"}) and d.sent == [("j1", "r1", {"action": "allow"})]
    assert d.desk.view()["esperan"] == [] and d.off == [item["id"]]
    assert d.desk.answer(item["id"], {"action": "allow"}) is False and len(d.sent) == 1  # Un segundo toque no llega dos veces.


def test_nothing_is_ever_granted_without_a_tap(tmp_path):
    d = desk(tmp_path)
    d.cards = [card(command="rm -f /Users/b/Projects/work-x/a.tmp"), card("j2", "r2", kind="question", tool="AskUserQuestion")]
    for _ in range(200):
        d.desk.tick()
        d.clock[0] += timedelta(minutes=5)
    assert d.sent == [] and len(d.desk.view()["esperan"]) == 2


def test_what_no_longer_waits_is_not_shown_nor_answered(tmp_path):
    d = desk(tmp_path)
    d.cards = [card()]
    d.desk.tick()
    key = d.desk.view()["esperan"][0]["id"]
    d.cards = []  # Se contestó en otro lado, o el trabajo terminó.
    d.desk.tick()
    assert d.desk.view() == {"esperan": [], "informados": []} and d.desk.answer(key, {"action": "allow"}) is False and d.sent == []
    with pytest.raises(KeyError):
        d.desk.answer("nada", {"action": "allow"})


def test_going_on_without_an_answer_is_informed_for_a_day(tmp_path):
    d = desk(tmp_path)
    d.cards = [card()]
    d.desk.tick()
    d.desk.skipped("j1", "r1")
    d.cards = []
    d.desk.tick()
    view = d.desk.view()
    assert view["esperan"] == [] and view["informados"][0]["description"] == "Borrar temporales" and view["informados"][0]["interaction"]["detail"].startswith("$ rm")
    d.clock[0] += timedelta(hours=25)
    assert d.desk.view()["informados"] == []


def test_another_machine_shows_here_and_its_answer_goes_there(tmp_path):
    d = desk(tmp_path)
    d.team.cards = [card("jl", "rl")]
    d.desk.tick()
    (item,) = d.desk.view()["esperan"]
    assert item["origin_label"] == "Lenovo" and item["local"] is False and d.told[0]["label"] == "Lenovo"
    d.team.down = True
    d.desk.tick()
    assert len(d.desk.view()["esperan"]) == 1  # Sin conexión no se sabe: sigue ahí.
    d.team.down = False
    d.team.ok = False
    assert d.desk.answer(item["id"], {"action": "deny"}) is False and d.team.sent == [("jl", "rl", {"action": "deny"})] and d.sent == []
    assert d.desk.view()["esperan"] == []


def test_automatic_work_does_not_ring_at_night_but_bruno_s_does(tmp_path):
    night = datetime(2026, 12, 24, 4, tzinfo=timezone.utc)  # 1 de la mañana acá.
    for automatic in (True, False):
        d = desk(tmp_path / str(automatic), automatic=automatic, at=night)
        d.cards = [card()]
        d.desk.tick()
        assert len(d.told) == (not automatic) and len(d.desk.view()["esperan"]) == 1


@pytest.mark.parametrize("command,want", [
    ("D=x; rm -rf $D/*", ["borra archivos"]), ("find . -name a -delete", ["borra archivos"]), ("npx wrangler deploy --env production", ["publica", "producción"]),
    ("git push origin main", ["publica"]), ("wrangler d1 execute x --command 'DELETE FROM clientes'", ["borra datos"]), ("curl -X POST https://x", ["manda algo afuera"]),
    ("sudo launchctl kickstart x", ["cambia accesos"]), ("cat reproducir.md", []), ("npm test", []), ("echo confirmar", [])])
def test_the_mark_comes_from_fixed_rules(command, want):
    assert marks("Bash", {"command": command}) == want


def test_the_phone_gets_an_id_it_accepts_and_an_answered_one_is_withdrawn(tmp_path):
    base = tmp_path / "chat.sqlite3"
    with sqlite3.connect(base) as db:
        db.execute("CREATE TABLE bridge_push_events(id TEXT PRIMARY KEY,event_key TEXT UNIQUE,session_id TEXT,message_id TEXT,job_id TEXT,kind TEXT,created_at INT,ready_at INT,cancelled_at INT)")
    send, forget = permission_push(str(base), lambda: "sesion-del-rol"), permission_push_off(str(base))
    d = desk(tmp_path)
    d.desk._notify, d.desk._forget = send, forget
    d.cards, d.team.cards = [card()], [card("jl", "rl")]
    d.desk.tick()
    rows = sqlite3.connect(base).execute("SELECT id,session_id,message_id,cancelled_at FROM bridge_push_events ORDER BY session_id").fetchall()
    assert [r[1] for r in rows] == ["s1", "sesion-del-rol"] and all(len(r[0]) == 32 and int(r[0], 16) >= 0 and r[3] is None for r in rows)
    state = str(tmp_path / "voz.json")
    assert ask_for_push(state, rows[0][2])["project"] == "Polo"
    d.desk.answer(rows[0][2], {"action": "deny"})
    assert ask_for_push(state, rows[0][2]) is None
    assert sqlite3.connect(base).execute("SELECT cancelled_at FROM bridge_push_events WHERE session_id='s1'").fetchone()[0]


def test_a_warning_that_fails_is_tried_again_and_the_night_s_rings_in_the_morning(tmp_path):
    night = datetime(2026, 12, 24, 4, tzinfo=timezone.utc)
    d = desk(tmp_path, automatic=True, at=night)
    d.cards = [card(kind="question", tool="AskUserQuestion")]
    d.desk.tick()
    assert d.told == []
    d.clock[0] = night + timedelta(hours=8)
    ring, d.desk._notify = d.desk._notify, lambda a: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked"))
    d.desk.tick()
    d.desk._notify = ring
    d.desk.tick(), d.desk.tick()
    assert len(d.told) == 1


def test_what_the_other_machine_went_on_without_is_informed_here(tmp_path):
    d, there = desk(tmp_path / "mac"), desk(tmp_path / "lenovo")
    there.desk._sources = list
    there.cards = d.team.cards = [card("jl", "rl"), card("jl", "r2")]
    there.desk.tick(), d.desk.tick()
    d.team.informed = lambda: there.desk.view()["informados"]
    there.desk.skipped("jl", "rl")
    there.cards = d.team.cards = []
    there.desk.tick(), d.desk.tick()
    view = d.desk.view()
    assert view["esperan"] == [] and [i["interaction"]["request_id"] for i in view["informados"]] == ["rl"]
    assert view["informados"][0]["origin_label"] == "Lenovo"
