"""Falta lugar en la Mac: a dónde va cada ejecución, qué espera en cola y qué se borra al terminar."""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.app.application.services import fleet_service as fs
from backend.app.application.services.execution_space import Placement, close_copies
from backend.app.application.services.voice_delegation_service import EXECUTION_RULES, HELD_EVERY, DelegationService
from backend.app.application.services.voice_team_home import RemoteTeam, TeamSourceSync
from tests.test_voice_delegation import WORKSPACES, FakeBridge

START = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
BRIEF = "Agregar el filtro por fecha en la lista de turnos de Polo y probarlo en dev."
DONE = "PARA BRUNO: listo.\nEJECUCIÓN: TERMINADA"


class There:
    """Otra máquina, de mentira."""

    def __init__(self, host: str) -> None:
        self.host, self.label = host, host.capitalize()
        self.folders, self.chats, self.sent, self.jobs, self.denied = True, [], {}, {}, []
        self.state, self.fails, self.asks = "accepted", None, []

    def has_folder(self, path):
        return self.folders

    def open_chat(self, title, workspace):
        if self.fails == "chat":
            raise fs.FleetHttpError("no contesta")
        self.chats.append((title, workspace))
        return f"{self.host}-{len(self.chats)}"

    def deliver(self, key, session, text):
        if self.fails == "antes":
            raise fs.FleetHttpError("HTTP 422", 422)
        if key not in self.sent:
            self.sent[key] = (session, text)
            self.jobs[f"job-{key}"] = {"status": "running", "response": None}
        if self.fails == "después":  # Entró, pero la respuesta se perdió.
            raise fs.FleetHttpError("timed out")
        return self.delivery(key)

    retry = lambda self, key: self.delivery(key)

    def delivery(self, key):
        return {"id": key, "state": self.state, "error": None, "job": {"job_id": f"job-{key}"}}

    def job(self, job_id):
        return self.jobs[job_id]

    def waiting(self):
        return self.asks

    def answer(self, job, request, decision):
        self.denied.append((job, request, decision["action"]))
        return True


class Voice:
    def note_remote_chat(self, *a):
        pass


class Mac:
    def __init__(self, tmp: Path) -> None:
        self.clock, self.free = [START], 7.0
        self.home = tmp / "home"
        (self.home / "Projects/work-turnos").mkdir(parents=True)
        (self.home / "Projects/polo-barber").mkdir()
        (self.home / "BridgeProd").mkdir()
        self.readings_file = tmp / "estado.json"
        self.readings = {n: {"responde": True, "margen": True, "disco_libre_gb": 90} for n in ("lenovo", "batata")}
        self.there = {n: There(n) for n in ("lenovo", "batata")}
        self.config: dict = {"estado": str(self.readings_file)}
        self.hosts = {"mac": {"label": "Mac", "projects_root": "/ws"}, "lenovo": {"projects_root": "/home/l/P"}, "batata": {"projects_root": "/home/b/P"}}
        self.bridge = FakeBridge(WORKSPACES)
        self.board = self.open(tmp)
        self.tmp = tmp
        self.ticks = [0.0]
        self.sync = TeamSourceSync(delegation=self.board, voice=Voice(), sources=lambda: [], adoptions=lambda: [], other=self.there.get,
                                   clock=lambda: self.ticks[0], sleep=lambda _s: None)

    def open(self, tmp):
        board = DelegationService(message_service=self.bridge, state_path=str(tmp / "d.json"), platform_workspace="/ws/nienfos-platform", now=lambda: self.clock[0])
        board.placement = Placement(fleet=lambda: (self.hosts, {"order": ["mac", "lenovo", "batata"]}, "mac"), team=self.there.get,
                                    config=lambda: self.config, free_gb=lambda: self.free, now=lambda: self.clock[0], home=self.home)
        return board

    def measure(self):
        hour = self.clock[0].isoformat()
        self.readings_file.write_text(json.dumps({"equipos": {n: r | {"hora": r.get("hora", hour)} for n, r in self.readings.items()}}))

    def launch(self, brief=BRIEF, **k):
        return self.board.launch("polo-barber", brief, role="encargado", **k)

    def turn(self):
        self.clock[0] += HELD_EVERY
        self.measure()
        self.board.place_held()

    def item(self, i=0):
        return self.board.board()[i]


@pytest.fixture
def mac(tmp_path):
    return Mac(tmp_path)


def test_with_room_it_starts_here_as_always(mac):
    mac.free = 15.0
    mac.launch()
    assert len(mac.bridge.submitted) == 1 and not mac.item()["queued"]


def test_without_room_it_runs_in_the_other_machine_and_its_result_comes_back(mac):
    out = mac.launch(transcript=["Bruno: listo, mandalo"])
    assert mac.bridge.submitted == [] and "Todavía no arrancó" in out.speech and "7,0 GB" in out.speech
    mac.turn()
    lenovo, item = mac.there["lenovo"], mac.item()
    (key, (session, text)), = lenovo.sent.items()
    assert BRIEF in text and "mandalo" in text and "/home/l/P" in text and lenovo.chats[0][1] == "/home/l/P/polo-barber"
    assert (item["origin_host"], item["session_id"], item["status"], item["queued"]) == ("lenovo", session, "trabajando", False)
    mac.turn()
    assert len(lenovo.sent) == 1 and mac.there["batata"].sent == {} and mac.bridge.submitted == []
    lenovo.jobs[f"job-{key}"] = {"status": "completed", "response": DONE}
    mac.sync.run()
    assert mac.item()["status"] == "terminado" and mac.board.results()[0]["session_id"] == session


@pytest.mark.parametrize("brief", [
    "Compilar la app de iPhone de Polo y subirla a TestFlight.", "Revisar por qué el simulador queda colgado en la prueba de Polo.",
    "Instalar la versión nueva en la Mac con respaldo.", "Seguir lo que quedó en ~/Projects/work-turnos y subir la rama.",
    "Mirar el registro de ~/BridgeProd y corregir lo que falte."])
def test_what_needs_this_machine_stays_here(mac, brief):
    mac.launch(brief)
    assert len(mac.bridge.submitted) == 1 and not mac.item()["queued"]


def test_a_path_that_travels_with_the_projects_does_not_tie_it_here(mac):
    mac.hosts["mac"]["projects_root"] = str(mac.home / "Projects")
    mac.launch("Mejorar la lista de turnos siguiendo ~/Projects/polo-barber/docs/turnos.md y probar.")
    assert mac.item()["queued"]


@pytest.mark.parametrize(("change", "why"), [
    ({"margen": False}, "cargada"), ({"responde": False}, "no responde"), ({"disco_libre_gb": 10}, "poco lugar"),
    ({"hora": (START - timedelta(minutes=30)).isoformat()}, "no sé cómo está")])
def test_a_machine_that_cannot_take_it_is_skipped_and_if_none_can_it_waits_saying_why(mac, change, why):
    mac.readings["lenovo"] |= change
    mac.launch()
    mac.turn()
    assert mac.item()["origin_host"] == "batata"
    mac.readings["batata"] |= change
    mac.launch(BRIEF + " Otra.")
    mac.turn()
    assert mac.item()["queued"] and why in mac.item()["status_text"] and "7,0 GB" in mac.item()["status_text"]
    assert mac.bridge.submitted == []


def test_the_limit_of_each_machine_is_respected(mac):
    for n in range(4):
        mac.launch(f"{BRIEF} Número {n}.")
    mac.turn()
    assert [len(mac.there[n].sent) for n in ("lenovo", "batata")] == [2, 1]
    assert sum(i["queued"] for i in mac.board.board()) == 1


def test_without_the_folder_there_it_waits_and_starts_here_when_there_is_room(mac):
    for t in mac.there.values():
        t.folders = False
    mac.launch()
    mac.turn()
    assert "no tiene la carpeta" in mac.item()["status_text"]
    mac.clock[0] += timedelta(days=2)  # Días en cola: ni se pierde ni figura como fallada.
    assert mac.board.refresh() == [] and mac.item()["status"] == "trabajando"
    mac.free = 40
    mac.turn()
    assert len(mac.bridge.submitted) == 1 and BRIEF in mac.bridge.submitted[0]["exec"] and not mac.item()["queued"]
    mac.turn()
    assert len(mac.bridge.submitted) == 1


def test_a_lost_answer_repeats_to_the_same_machine_and_never_runs_twice(mac):
    mac.there["lenovo"].fails = "después"
    mac.launch()
    mac.turn()
    assert "todavía no confirmó" in mac.item()["status_text"]
    mac.readings["lenovo"]["margen"] = False
    mac.free = 50  # Aunque ahora entre acá, ya pudo haber arrancado allá.
    mac.turn()
    assert mac.bridge.submitted == [] and mac.there["batata"].sent == {}
    mac.there["lenovo"].fails = None
    mac.board = mac.open(mac.tmp)  # Un reinicio en el medio no cambia nada.
    mac.turn()
    assert len(mac.there["lenovo"].sent) == 1 and len(mac.there["lenovo"].chats) == 1 and mac.item()["origin_host"] == "lenovo"


@pytest.mark.parametrize("fails", ["chat", "antes"])
def test_if_it_surely_did_not_enter_another_machine_can_take_it(mac, fails):
    mac.there["lenovo"].fails = fails
    mac.launch()
    mac.turn()
    assert "no la tomó" in mac.item()["status_text"]
    mac.readings["lenovo"]["responde"] = False
    mac.turn()
    assert mac.item()["origin_host"] == "batata" and len(mac.there["batata"].sent) == 1


def test_a_long_request_arrives_whole(mac):
    brief = "\n".join(f"Punto {n}: " + "detalle " * 20 for n in range(120))
    mac.launch(brief)
    mac.turn()
    sent = list(mac.there["lenovo"].sent.items())
    assert len(sent) > 1 and all(len(t) <= 10000 for _, (_, t) in sent) and len({s for _, (s, _) in sent}) == 1
    assert all(any(f"Punto {n}:" in t for _, (_, t) in sent) for n in range(120))
    mac.there["lenovo"].jobs[f"job-{sent[0][0]}"] = {"status": "completed", "response": "listo"}
    mac.sync.run()
    assert mac.item()["status"] == "trabajando"  # Vale el final de la última parte.
    mac.there["lenovo"].jobs[f"job-{sent[-1][0]}"] = {"status": "completed", "response": DONE}
    mac.sync.run()
    assert mac.item()["status"] == "terminado"


def test_while_it_waits_bruno_can_add_repeat_or_cancel(mac):
    for r in mac.readings.values():
        r["margen"] = False
    first = mac.launch(key="orden-1")
    assert mac.launch(key="orden-1").delegation_id == first.delegation_id and len(mac.board.board()) == 1
    mac.board.forward(first.delegation_id, "sumale el filtro por barbero")
    mac.turn()
    assert mac.item()["queued"]
    mac.board.forward(first.delegation_id, "hacelo en la Mac igual")
    mac.turn()
    assert "por barbero" in mac.bridge.submitted[0]["exec"]
    other = mac.launch(BRIEF + " Otra.")
    assert mac.board.call_off(other.delegation_id)["status"] == "fallo"
    mac.free = 90
    mac.turn()
    assert len(mac.bridge.submitted) == 1


def test_the_automatic_ones_do_not_leave_on_their_own(mac):
    mac.launch(automatic="Corregir algo")
    assert len(mac.bridge.submitted) == 1  # Los reparte el regulador (test_budget_elsewhere.py).


def test_the_automatic_ones_go_first_where_more_fit(mac):
    mac.measure()
    both, choose = {"lenovo", "batata"}, mac.board.placement.choose
    assert choose("/ws/polo-barber", {}, automatic=both)[0] == "lenovo"  # De fábrica entran más en la Lenovo.
    mac.config["equipos"] = {"lenovo": 2, "batata": 3}
    assert [choose("/ws/polo-barber", {"batata": n}, automatic=both)[0] for n in range(3)] == ["batata", "batata", "lenovo"]
    assert choose("/ws/polo-barber", {})[0] == "lenovo"  # Lo de Bruno sigue el orden de siempre.


def test_off_it_is_as_before(mac):
    mac.config["activo"] = False
    mac.launch()
    assert len(mac.bridge.submitted) == 1


def test_an_unanswered_permission_there_is_refused_never_granted(mac):
    mac.launch()
    mac.turn()
    chat, lenovo = mac.item()["session_id"], mac.there["lenovo"]
    lenovo.asks = [{"session_id": s, "job_id": "j", "pending": [{"request_id": s + k, "kind": k} for k in ("permission", "question")]} for s in (chat, "ajeno")]
    mac.sync.run()
    assert [c["session_id"] for c in mac.sync.asking()[0].waiting()] == [chat] and lenovo.denied == []
    mac.ticks[0] = 601
    mac.sync.run()
    assert lenovo.denied == [("j", chat + "permission", "deny")]


# -- al terminar -------------------------------------------------------------------

def test_only_a_finished_execution_closes_its_copies(mac):
    closed = []
    mac.free = 90
    mac.board.on_finished = lambda r: closed.append(r["session_id"])
    ends = {"DECISIÓN: ¿lo paso a producción?": "esperando_decision", "Falta algo.": "detenido", DONE: "terminado"}
    for text, status in ends.items():
        out = mac.launch(f"{BRIEF} {status}")
        mac.bridge.finish(out.session_id, text)
        mac.board.refresh()
        assert mac.item()["status"] == status
    import threading
    for t in threading.enumerate():
        if t.name.startswith("execution-space-"):
            t.join(5)
    assert closed == [out.session_id]
    assert "nienfos-respaldo terminar" in EXECUTION_RULES


def _program(tmp_path):
    p = tmp_path / "nienfos-respaldo"
    p.write_text("")
    return str(p)


def test_a_copy_still_in_use_is_tried_again_and_then_left_for_the_night(tmp_path):
    calls, slept = [], []

    def run(cmd, **k):
        calls.append(cmd[1:])
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"copias": ["work-a"], "borradas": [], "quedan": {"work-a": "en uso ahora"}}), "")

    assert close_copies("abc", run=run, sleep=slept.append, command=_program(tmp_path))["quedan"]
    assert calls == [["terminar", "--chat", "abc"]] * 2 and slept == [60, 600]


def test_nothing_is_asked_without_a_chat_nor_repeated_to_an_old_version(tmp_path):
    calls = []

    def old(cmd, **k):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 2, "", "invalid choice")

    assert close_copies("", run=old, sleep=lambda _s: None, command=_program(tmp_path)) is None and calls == []
    assert close_copies("abc", run=old, sleep=lambda _s: None, command=str(tmp_path / "no")) is None and calls == []
    assert close_copies("abc", run=old, sleep=lambda _s: None, command=_program(tmp_path)) is None and len(calls) == 1


def test_the_other_machine_is_asked_through_its_api(monkeypatch):
    asked = []
    monkeypatch.setattr(fs, "http_json", lambda method, url, **k: asked.append((method, url)) or {"exists": True})
    team = RemoteTeam("lenovo", "Lenovo", "http://l:8000")
    assert team.has_folder("/home/l/P/polo barber") and asked == [("GET", "http://l:8000/fleet/path?path=/home/l/P/polo%20barber")]
    monkeypatch.setattr(team, "_call", lambda method, path, form=None, payload=None: {"id": payload["title"] + path})
    assert team.open_chat("t", "/w") == "t/sessions"
