"""La cola automática en las otras computadoras: qué sale, a dónde, cuánto gasta y cómo se frena (docs/presupuesto.md)."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from backend.app.application.services import fleet_service as fs
from backend.app.application.services.execution_space import Placement
from backend.app.application.services.voice_team_home import RemoteTeam, TeamSourceSync
from backend.app.budget.governor import AWAY_REST, DONE, PAUSED, READY, RUNNING, STUCK
from tests.test_budget import Desk
from tests.test_execution_space import There, Voice

DONE_TEXT = "PARA BRUNO: quedó en dev.\nEJECUCIÓN: TERMINADA"
HOSTS = {"mac": {"label": "Mac", "projects_root": "/ws", "tailnet_bridge": "http://100.1.1.1:8000"}, "lenovo": {"label": "Lenovo", "projects_root": "/home/l/P"},
         "batata": {"label": "Batata", "projects_root": "/home/b/P", "socks5": "127.0.0.1:1055"}}


class Machine(There):
    def __init__(self, host):
        super().__init__(host)
        self.cancelled, self.lost_cancel = [], False

    def deliver(self, key, session, text):
        out = super().deliver(key, session, text)
        self.jobs[f"job-{key}"].setdefault("provider_session_id", f"claude:agente-{session}")
        return out

    def delivery(self, key):
        if self.fails == "caída":
            raise fs.FleetHttpError("no contesta")
        if key not in self.sent:
            raise fs.FleetHttpError("HTTP 404", 404)
        return super().delivery(key)

    def cancel(self, job):
        if self.jobs[job]["status"] == "running":
            self.cancelled.append(job)
            self.jobs[job] |= {"status": "cancelled", "response": "Iba por la mitad."}
        if self.lost_cancel:
            raise fs.FleetHttpError("timed out")
        return self.jobs[job]["status"]

    def end(self, text=DONE_TEXT, status="completed"):
        for job in self.jobs.values():
            if job["status"] == "running":
                job |= {"status": status, "response": text}


class Fleet(Desk):
    def __init__(self, tmp_path, on=True, **kw):
        super().__init__(tmp_path, **kw)
        self.config["presupuesto"] |= {"otras_maquinas": on, "equipos": ["lenovo", "batata"]}
        self.file, self.space = tmp_path / "estado.json", {"estado": str(tmp_path / "estado.json")}
        self.seen = {n: {"responde": True, "margen": True, "disco_libre_gb": 90} for n in ("lenovo", "batata")}
        self.there = {n: Machine(n) for n in ("lenovo", "batata")}
        self.far, self.unread = [], set()
        self.governor._remote = lambda host: None if host in self.unread else [r for h, r in self.far if h == host]
        self.delegation.placement = Placement(fleet=lambda: (HOSTS, {"order": ["mac", "lenovo", "batata"]}, "mac"), team=self.there.get, config=lambda: self.space,
                                              free_gb=lambda: self.free_gb, now=lambda: self.clock[0], home=tmp_path)
        self.sync = TeamSourceSync(delegation=self.delegation, voice=Voice(), sources=lambda: [], adoptions=lambda: [], other=self.there.get, sleep=lambda _s: None)

    def tick(self, minutes=5, used=None):
        hour = (self.clock[0] + timedelta(minutes=minutes)).isoformat()
        self.file.write_text(json.dumps({"equipos": {n: r | {"hora": hour} for n, r in self.seen.items()}}))
        super().tick(minutes, used)
        self.delegation.place_held()
        self.sync.run()

    def spend_far(self, host, session, usd):
        self.far.append((host, [session, int(self.clock[0].timestamp()) // 600 * 600, "m", usd]))

    def states(self, *items):
        return [self.item(i["id"])["state"] for i in items]


def test_off_nothing_leaves(tmp_path):
    d = Fleet(tmp_path, on=False)
    d.add()
    d.tick()
    assert len(d.bridge.submitted) == 1 and not any(t.sent for t in d.there.values())


def test_it_goes_out_once_counts_what_it_spends_and_its_result_comes_back(tmp_path):
    d = Fleet(tmp_path)
    item = d.governor.add(title="Medidor en el SDK", why="Se corta", evidence="Informe", size="chico", done="Pruebas en verde")
    d.governor.guides["equipo"] = "\nMirá curl -s http://127.0.0.1:8000/voice/radar"
    for _ in range(3):
        d.tick()
    lenovo = d.there["lenovo"]
    (_, (session, text)), = lenovo.sent.items()
    assert d.bridge.submitted == [] and d.there["batata"].sent == {} and d.states(item) == [RUNNING]
    assert "http://100.1.1.1:8000/voice/radar" in text and "127.0.0.1:8000" not in text and "nada de producción" in text and "falta lugar" not in text
    assert d.governor.view()["corriendo"][0]["en"] == "Lenovo"
    d.spend_far("lenovo", f"agente-{session}", 200)
    d.tick(used=d.used + 2)
    assert d.item(item["id"])["points"] == pytest.approx(2, abs=.5) and d.governor.view()["automatico"]["usado"] == pytest.approx(2, abs=.2)
    lenovo.end()
    d.tick()
    d.tick()
    assert d.states(item) == [DONE] and d.delegation.results()[0]["session_id"] == session and len(lenovo.sent) == 1


def test_batata_is_told_how_to_reach_the_bridge(tmp_path):
    d = Fleet(tmp_path)
    d.seen["lenovo"]["margen"] = False
    d.add()
    d.tick()
    (_, text), = d.there["batata"].sent.values()
    assert "--socks5-hostname 127.0.0.1:1055" in text and "pesado" in text


def test_the_limits_of_each_machine_and_of_this_one_are_kept(tmp_path):
    d = Fleet(tmp_path)
    items = [d.add(f"Arreglo número {n} de la plataforma", "chico") for n in range(6)]
    for _ in range(8):
        d.tick()
    # En la Lenovo entran dos y queda un lugar para lo que mande Bruno.
    assert [len(d.there[n].sent) for n in ("lenovo", "batata")] == [1, 1] and len(d.bridge.submitted) == 2
    assert d.states(*items).count(RUNNING) == 4


@pytest.mark.parametrize("kw", [{"title": "Probar en el simulador de iPhone"}, {"source": "correccion"}, {"source": "idea"}])
def test_what_needs_this_machine_or_its_guard_stays(tmp_path, kw):
    d = Fleet(tmp_path)
    d.governor.guarded = {"correccion"}
    d.config["presupuesto"]["viajan"] = ["equipo", "motor", "radar", "correccion"]
    d.add(**kw)
    d.tick()
    assert len(d.bridge.submitted) == 1 and not any(t.sent for t in d.there.values())


def test_without_disk_here_only_what_can_leave_goes(tmp_path):
    d = Fleet(tmp_path)
    d.free_gb = 5
    here, away = d.add("Compilar la app de iPhone"), d.add("Revisar el paquete de agenda")
    d.tick()
    d.tick()
    assert d.states(here, away) == [READY, RUNNING] and d.bridge.submitted == []


def test_where_the_spending_cannot_be_read_nothing_goes(tmp_path):
    d = Fleet(tmp_path)
    d.unread = {"lenovo", "batata"}
    d.add()
    d.tick()
    assert len(d.bridge.submitted) == 1 and not any(t.sent for t in d.there.values())


def test_what_bruno_sent_goes_first(tmp_path):
    d = Fleet(tmp_path)
    d.free_gb = 5
    for r in d.seen.values():
        r["margen"] = False
    d.delegation.launch("polo-barber", "Agregar el filtro por fecha en la lista de turnos.", role="encargado")
    d.add()
    d.tick()
    for r in d.seen.values():
        r["margen"] = True
    d.governor.tick()
    assert not any(t.sent for t in d.there.values()) and d.delegation.elsewhere("plataforma", {"lenovo"})[1] == "primero sale lo que mandó Bruno"


def test_a_lost_answer_is_not_run_again_anywhere(tmp_path):
    d = Fleet(tmp_path)
    d.there["lenovo"].fails = "después"
    item = d.add()
    for _ in range(4):
        d.tick()
    assert d.states(item) == [RUNNING] and d.there["batata"].sent == {} and d.bridge.submitted == [] and len(d.there["lenovo"].sent) == 1
    d.there["lenovo"].fails = None
    d.tick()
    d.there["lenovo"].end()
    d.tick()
    d.tick()
    assert d.states(item) == [DONE] and len(d.there["lenovo"].sent) == 1


@pytest.mark.parametrize("fails", ["chat", "antes"])
def test_if_no_other_takes_it_it_runs_here_once(tmp_path, fails):
    d = Fleet(tmp_path)
    for t in d.there.values():
        t.fails = fails
    item = d.add()
    d.tick()
    d.tick()
    assert d.states(item) == [RUNNING] and len(d.bridge.submitted) == 1 and len(d.delegation.board()) == 1
    d.bridge.finish(d.item(item["id"])["chat"], DONE_TEXT)
    d.delegation.refresh()
    d.tick()
    assert d.states(item) == [DONE]


@pytest.mark.parametrize("lost", [False, True])
def test_it_is_stopped_there_and_continues_in_the_same_chat(tmp_path, lost):
    d = Fleet(tmp_path)
    item, lenovo = d.add(), d.there["lenovo"]
    d.tick()
    lenovo.lost_cancel = lost  # Frenó, pero la respuesta se perdió.
    d.governor.pause(stop=True)
    d.tick()
    d.tick()
    assert d.states(item) == [PAUSED] and len(lenovo.cancelled) == 1 and d.delegation.results() == []
    d.governor.resume()
    d.tick()
    d.tick()
    chats = {s for s, _ in lenovo.sent.values()}
    assert d.states(item) == [RUNNING] and len(lenovo.sent) == 2 and len(chats) == 1 and d.bridge.submitted == []
    lenovo.end()
    d.tick()
    d.tick()
    assert d.states(item) == [DONE]


def test_a_machine_that_does_not_answer_is_stopped_when_it_comes_back(tmp_path):
    d = Fleet(tmp_path)
    item, lenovo = d.add(), d.there["lenovo"]
    d.tick()
    lenovo.fails = "caída"
    d.governor.pause(stop=True)
    assert d.states(item) == [RUNNING]
    with pytest.raises(ValueError, match="Lenovo"):
        d.governor.change(item["id"], "sacar")
    lenovo.fails = None
    d.tick()
    assert d.states(item) == [PAUSED] and len(lenovo.cancelled) == 1


def test_without_quota_one_that_cannot_be_reached_does_not_save_the_others(tmp_path):
    d = Fleet(tmp_path)
    items = [d.add(f"Arreglo número {n} de la plataforma", "chico") for n in range(2)]
    d.tick()
    d.tick()
    assert [len(t.sent) for t in d.there.values()] == [1, 1]
    d.there["batata"].fails = "caída"
    d.state["creditos"] = "on"
    d.tick()
    assert sorted(d.states(*items)) == [RUNNING, PAUSED] or sorted(d.states(*items)) == [PAUSED, RUNNING]
    assert len(d.there["lenovo"].cancelled) == 1


def test_a_sick_machine_rests_without_stopping_the_queue(tmp_path):
    d = Fleet(tmp_path)
    d.seen["batata"]["margen"] = False
    first, lenovo = d.add("Primero que se manda allá"), d.there["lenovo"]
    d.tick(1)
    lenovo.end("Please run /login", "failed")
    d.tick(1)
    d.tick(1)
    second = d.add("Segundo que sale en ésta")
    d.tick(1)
    assert d.states(first, second) == [PAUSED, RUNNING] and len(d.bridge.submitted) == 1 and "Lenovo" in d.item(first["id"])["note"]
    d.clock[0] += AWAY_REST
    d.tick(1)
    assert d.states(first) == [RUNNING] and len(lenovo.sent) == 2


def test_its_question_waits_for_bruno_and_his_answer_counts_again(tmp_path):
    d = Fleet(tmp_path)
    item, lenovo = d.add(), d.there["lenovo"]
    d.tick()
    lenovo.end("DECISIÓN: ¿sigo por este camino?")
    d.tick()
    d.tick()
    assert d.states(item) == [STUCK] and "camino" in d.item(item["id"])["note"]
    d.delegation.forward(d.item(item["id"])["delegation"], "sí, seguí")
    d.tick()
    assert d.states(item) == [RUNNING]


def test_turning_it_off_stops_sending_and_what_is_there_finishes(tmp_path):
    d = Fleet(tmp_path)
    first = d.add("Primero que se manda allá")
    d.tick()
    d.config["presupuesto"]["otras_maquinas"] = False
    second = d.add("Segundo que sale en ésta")
    d.tick()
    assert [len(t.sent) for t in d.there.values()] == [1, 0] and len(d.bridge.submitted) == 1 and d.states(first, second) == [RUNNING, RUNNING]
    d.there["lenovo"].end()
    d.tick()
    d.tick()
    assert d.states(first) == [DONE]


def test_a_restart_here_does_not_cut_it(tmp_path):
    d = Fleet(tmp_path)
    item = d.add()
    d.tick()
    d.restarting = 0
    d.tick()
    assert d.states(item) == [RUNNING] and d.there["lenovo"].cancelled == []


def test_the_other_machine_is_stopped_through_its_api(monkeypatch):
    team, asked = RemoteTeam("lenovo", "Lenovo", "http://l:8000"), []
    monkeypatch.setattr(team, "_call", lambda method, path, form=None, payload=None: asked.append((method, path)) or {"status": "cancelled"})
    assert team.cancel("a/b") == "cancelled" and asked == [("POST", "/jobs/a%2Fb/cancel")]


def test_only_the_machine_running_the_radar_can_deliver_it_from_outside(tmp_path):
    """Mac, 30/12/2026: el radar podía salir a la Lenovo y su entrega se rechazaba por no venir de la Mac."""
    d = Fleet(tmp_path)
    lenovo, batata = "100.2.2.2", "100.3.3.3"
    other = "100.4.4.4"  # La Lenovo de verdad contesta en una dirección y llama desde otra.
    hosts = {n: c | {"tailnet_bridge": f"http://{ip}:8000"} for (n, c), ip in zip(HOSTS.items(), ("100.1.1.1", lenovo, batata))}
    hosts["lenovo"]["llama_desde"] = [other]
    d.delegation.placement._fleet = lambda: (hosts, {"order": ["mac", "lenovo", "batata"]}, "mac")
    may = lambda ip: d.governor.runs_from("radar", ip)  # noqa: E731
    d.add("Revisar el paquete de agenda")
    d.tick()
    assert len(d.there["lenovo"].sent) == 1 and not may(lenovo) and not may(other)  # Corre otra cosa.
    d.there["lenovo"].end()
    for _ in range(2):
        d.tick()
    d.add("Radar: evaluar novedades", source="radar")
    d.tick()
    assert may(other)
    assert len(d.there["lenovo"].sent) == 2 and may(lenovo) and not may(batata) and not may("100.9.9.9") and not may("")
    d.there["lenovo"].end()
    for _ in range(2):
        d.tick()
    assert not may(lenovo)
