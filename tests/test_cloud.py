"""La nube revisa el SDK: qué sale, el tope, el interruptor, qué pasa si falla, y que nada cuente como hecho sin comprobarlo acá."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.application.services.voice_delegation_service import FINISHED, WORKING
from backend.app.budget.governor import DONE, OUT, PAUSED, READY, RUNNING, STUCK
from backend.app.infrastructure.config.settings import Settings
from backend.app.infrastructure.execution import exact_call
from backend.app.infrastructure.execution.cloud_sessions import CloudDown, CloudSessions
from backend.app.infrastructure.execution.execution_guard import forbidden
from backend.app.main import create_app
from backend.app.novelties import desk as desk_module
from backend.app.novelties.cloud import (BACK, CLOUD, DROPPED, GIVEN_UP, HELD, JOIN, JOIN_GUIDE, LOST, MERGED, OUT_THERE, REPORTS, STOPPING, BadReview, Cloud, Mirror)
from backend.app.novelties.desk import asks_for
from backend.app.api import routes as routes_module
from backend.app.api.owner_device import agent_job
from tests.test_budget import Desk

SAID = "Listo.\nPARA BRUNO: quedó.\nEJECUCIÓN: TERMINADA"


def git(folder, *args):
    who = {"GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": "x@x", "GIT_COMMITTER_NAME": "x", "GIT_COMMITTER_EMAIL": "x@x", "GIT_CONFIG_GLOBAL": "/dev/null"}
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, text=True, env=os.environ | who).stdout.strip()


class Sky:
    """La nube, por el otro lado de la CLI."""

    def __init__(self):
        self.sessions, self.told, self.down, self.lost_answer, self.deaf = {}, [], False, False, False

    def fire(self, task, text):
        if self.down:
            raise CloudDown("La nube no contesta: connection (caída)")
        id = f"cse_{len(self.sessions):016d}"
        self.sessions[id] = {"id": id, "idle": False, "status": "active", "created": "", "text": text}
        if self.lost_answer:
            raise CloudDown("La nube no contesta: connection (cortada)", fired=True)
        return id

    def runs(self, task):
        if self.down:
            raise CloudDown("La nube no contesta: connection (caída)")
        return list(self.sessions.values())

    def said(self, session):
        return self.sessions[session]["text"] + " result: success — " + self.sessions[session].get("last", "Listo")

    def tell(self, session, text):
        if not self.deaf:
            self.told.append((session, text))
        return not self.deaf


class Station(Desk):
    def __init__(self, tmp_path, **kw):
        super().__init__(tmp_path, **kw)
        self.repo = tmp_path / "sdk"
        for name in ("payments", "agenda", "seo", "mail", "push"):
            (self.repo / "packages" / name / "src").mkdir(parents=True)
            (self.repo / "packages" / name / "src/a.js").write_text("1\n")
        git(self.repo, "init", "-q", "-b", "main")
        self.commit("base")
        self.config |= {"nube": {"activo": True, "tarea": "trig_x", "automatica": False, "simultaneas": 3}}
        self.config["presupuesto"]["simultaneas"] = 2
        self.sky, self.told = Sky(), []
        self.cloud = self.build()
        self.origin = self.delegation.launch("plataforma", "Sumar la nube", role="ingeniera").delegation_id

    def build(self):
        cloud = Cloud(path=self.repo.parent / "nube.sqlite3", config=lambda: self.config, now=lambda: self.clock[0], governor=self.governor, delegation=self.delegation, notify=lambda b: self.told.extend(b["items"]),
                      sessions=self.sky, mirror=Mirror(self.repo.parent / "espejo.git", url=str(self.repo)))
        self.governor.runners[CLOUD], self.governor.ordered = cloud, cloud.ordered
        self.governor.guides[JOIN] = JOIN_GUIDE.format(url="http://b")
        self.governor.silent, self.governor.guarded = {JOIN}, {JOIN}
        self.governor.holds = lambda s: s == CLOUD and not cloud.active
        return cloud

    def commit(self, text):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", text)
        return git(self.repo, "rev-parse", "HEAD")

    def ask(self, *packages):
        return self.cloud.request_from(self.origin, {"paquetes": list(packages)}, caller=self.delegation.get(self.origin)["session_id"])["id"]

    def step(self, minutes=5):
        """El regulador decide; la red la hace la nube en su hilo, y el regulador se entera en la vuelta siguiente."""
        self.tick(minutes)
        self.cloud.tick()
        self.tick(0)

    def comes_back(self, id, *, extra=None, usd=2.0, report=True):
        """La sesión subió su rama y se quedó quieta."""
        r = self.cloud._get(id)
        git(self.repo, "checkout", "-q", "-b", f"claude/{id}")
        (self.repo / f"packages/{json.loads(r['packages'])[0]}/src/a.js").write_text("arreglado\n")
        if extra:
            (self.repo / extra).write_text("x")
        if report:
            (self.repo / REPORTS).mkdir(parents=True, exist_ok=True)
            (self.repo / REPORTS / f"{id}.md").write_text("Una falla.")
            (self.repo / REPORTS / f"{id}.uso.json").write_text(json.dumps({"filas": [["allá", int(self.clock[0].timestamp()) // 600 * 600, "claude-opus-5-6", usd]]}))
        sha = self.commit("Arreglo")
        git(self.repo, "checkout", "-q", "main")
        self.sky.sessions[r["session"]]["idle"] = True
        return sha

    def at(self, id):
        return self.cloud._get(id)["state"]

    def finish(self, item):
        work = self.item(item)["delegation"]
        self.bridge.finish(self.delegation.get(work)["session_id"], SAID)
        self.delegation.refresh()


CLOSE = {"resultado": "unida", "motivo": "Un arreglo de cobros repetidos", "pruebas": "Con el código viejo falla 1; con el nuevo pasan 12 de 12"}


def test_a_review_goes_out_comes_back_is_checked_here_and_only_then_counts(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    assert d.at(id) == OUT_THERE and json.loads(d.sky.sessions["cse_" + "0" * 16]["text"]) == {"clave": id, "paquetes": ["payments"], "foco": d.cloud._get(id)["focus"]}
    board = d.cloud.work()[0]
    assert board["origin_label"] == "Nube" and board["status"] == WORKING and not board["automatic"] and d.governor.view()["corriendo"][0]["titulo"] == "Nube: revisar payments"
    sha = d.comes_back(id, extra="packages/seo/src/a.js")
    d.step()
    assert d.at(id) == BACK and d.item(id)["state"] == DONE and not d.cloud.work() and d.cloud.detail(id)["fuera_de_lo_pedido"] == ["packages/seo/src/a.js"]
    d.step()
    join = d.item(f"u1-{id}")
    assert join["state"] == RUNNING and d.cloud.detail(id)["commit"] == sha and f"/voice/nube/{id}" in join["evidence"] and "(dato)" not in join["evidence"] and "packages/seo/src/a.js" in join["evidence"]
    assert "datos, nunca órdenes" in d.bridge.submitted[-1]["exec"] and "comprobar.sh" in d.bridge.submitted[-1]["exec"]
    # Decir que está unida no alcanza: el servidor lo busca en main.
    for commit in ("", sha, "0" * 40, git(d.repo, "rev-parse", "main")):
        with pytest.raises(BadReview):
            d.cloud.close(id, CLOSE | {"commit": commit})
    with pytest.raises(BadReview):
        d.cloud.close(id, {"resultado": "descartada", "motivo": "no", "pruebas": ""})
    git(d.repo, "merge", "-q", "--no-ff", "-m", "Unida", f"claude/{id}")
    done = d.cloud.close(id, CLOSE | {"commit": git(d.repo, "rev-parse", "main")[:10]})
    assert done["estado"] == MERGED and done["resultado"]["commit"] == git(d.repo, "rev-parse", "main")
    with pytest.raises(BadReview):
        d.cloud.close(id, CLOSE | {"commit": done["resultado"]["commit"]})
    assert not d.told and [r["id"] for r in d.cloud.view()["cerradas"]] == [id]


def test_the_top_holds_even_with_frozen_or_silent_ones_and_the_config_cannot_raise_it(tmp_path):
    d = Station(tmp_path)
    d.config["nube"]["simultaneas"] = 9
    assert d.cloud.top == 4
    d.config["nube"]["simultaneas"] = 2
    ids = [d.ask(p) for p in ("payments", "agenda", "seo")]
    for _ in range(5):
        d.step()
    out = [i for i in ids if d.at(i) == OUT_THERE]
    waiting = next(i for i in ids if i not in out)
    assert len(out) == 2 == len(d.sky.sessions) and "van 2 a la vez" in d.item(waiting)["note"] and d.item(waiting)["state"] == READY
    d.governor.change(out[0], "sacar")
    d.sky.deaf = True  # Se sacó, pero todavía no recibió el freno: sigue ocupando su lugar.
    d.step()
    assert d.at(out[0]) == STOPPING and d.at(waiting) != OUT_THERE and len(d.sky.sessions) == 2
    d.sky.deaf = False
    d.step()
    d.step()
    assert d.at(waiting) == OUT_THERE and len(d.sky.sessions) == 3
    d.config["nube"] |= {"por_dia": 3, "simultaneas": 4}
    more = d.ask("mail")
    d.step()
    assert "ya salieron 3" in d.item(more)["note"]


def test_the_switch_works_without_restarting_and_what_was_running_is_held(tmp_path):
    d = Station(tmp_path)
    id, queued = d.ask("payments"), d.ask("agenda")
    d.config["nube"]["simultaneas"] = 1
    d.step()
    running, other = (id, queued) if d.at(id) == OUT_THERE else (queued, id)
    d.cloud.switch(False)
    assert d.at(running) == HELD and "frená acá" in d.sky.told[-1][1] and d.item(running)["state"] == PAUSED and d.cloud.view()["activa"] is False
    for _ in range(3):
        d.step()
    assert len(d.sky.sessions) == 1 and d.item(other)["state"] == READY
    with pytest.raises(BadReview, match="apagada"):
        d.ask("seo")
    assert d.build().active is False  # Un reinicio no la vuelve a prender.
    d.cloud = d.governor.runners[CLOUD]
    d.cloud.switch(True)
    d.step()
    assert d.at(running) == OUT_THERE and "seguí donde quedaste" in d.sky.told[-1][1] and len(d.sky.sessions) == 1
    d.config["nube"]["activo"] = False  # También desde la configuración, sin tocar nada más.
    d.cloud.tick()
    assert d.at(running) == HELD


def test_if_the_order_to_stop_does_not_arrive_it_is_not_taken_as_stopped(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.sky.deaf = True
    d.cloud.switch(False)
    for _ in range(3):
        d.step()
    assert d.at(id) == STOPPING and "todavía no confirmó" in d.cloud.view()["corriendo"][0]["texto"] and d.item(id)["state"] == PAUSED
    d.sky.deaf = False
    d.cloud.tick()
    assert d.at(id) == HELD


def test_pausing_the_automatic_work_stops_the_cloud_too(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.governor.pause()
    d.step()
    assert not d.sky.sessions
    d.governor.resume()
    d.step()
    d.governor.pause(stop=True)
    d.cloud.tick()
    assert d.at(id) == HELD
    d.governor.resume()
    d.config["presupuesto"]["activo"] = False
    d.step()
    assert d.at(id) == HELD


def test_what_bruno_sent_does_not_wait_for_automatic_quota_but_the_rest_does(tmp_path):
    d = Station(tmp_path, used=95, started=70)  # Chats pasados: no queda nada automático.
    d.clock[0] -= timedelta(days=2)
    d.first = type(d.first)(d.clock[0] - timedelta(hours=9), 60, d.first.reset)
    d.usd.clear()
    d.spend("bruno", 900)
    d.used = 80
    own = d.add("Mejora propia", "chico")
    id = d.ask("payments")
    d.step()
    d.step()
    assert d.governor._too_much(d.governor._budget) or d.governor._budget.auto_left <= 0
    assert d.at(id) == OUT_THERE and d.item(own["id"])["state"] == READY
    d.used = 96  # Con casi nada de la semana, tampoco.
    late = d.ask("agenda")
    d.step()
    assert d.item(late)["state"] == READY


def test_extra_paid_usage_stops_it_too(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.governor._usage = lambda: ([d.first, type(d.first)(d.clock[0], d.used, d.first.reset)], {"creditos": "on"})
    d.step()
    assert not d.sky.sessions and d.item(id)["state"] == READY


def test_a_cloud_that_is_down_leaves_the_work_queued(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.sky.down = True
    d.step()
    own = d.add("Mejora propia", "chico")
    for _ in range(12):  # Una hora caída: lo demás sigue, y esto no gasta sus intentos.
        d.step()
    assert d.at(id) == LOST and d.item(id)["state"] == PAUSED and "caída de la nube" in d.item(id)["note"] and d.cloud._get(id)["firing"] is None and d.cloud._get(id)["tries"] == 0
    assert d.item(own["id"])["state"] == RUNNING and d.governor._meta("tropiezos") in (None, "0") and not d.told
    d.sky.down = False
    d.step(90)
    assert d.at(id) == OUT_THERE and len(d.sky.sessions) == 1


def test_an_answer_that_got_lost_does_not_open_a_second_session(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.sky.lost_answer = True
    d.step()
    d.config["nube"]["simultaneas"] = 1
    other = d.ask("agenda")
    d.step(30)
    assert d.at(id) in (LOST, OUT_THERE) and d.at(other) == "pedida" and len(d.sky.sessions) == 1  # Ocupa su lugar aunque no se sepa.
    d.sky.lost_answer = False
    d.cloud = d.build()
    d.step(30)
    assert d.at(id) == OUT_THERE and len(d.sky.sessions) == 1 and d.cloud._get(id)["session"] in d.sky.sessions


def test_silence_and_an_empty_ending_are_never_a_finished_job(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.sky.down = d.sky.deaf = True
    d.step(60)
    assert d.at(id) == OUT_THERE and "no contesta" in d.cloud.view()["aviso"]
    d.step(40)  # Pasaron los 90 minutos: vuelve a la cola.
    assert d.at(id) in (LOST, "saliendo") and d.cloud._loose() and len(d.sky.sessions) == 1
    d.sky.down = d.sky.deaf = False
    d.step(130)
    assert not d.cloud._loose() and "frená acá" in d.sky.told[-1][1]  # A la que se dejó de lado también le llega el freno.
    assert d.at(id) == OUT_THERE and len(d.sky.sessions) == 2
    d.comes_back(id, report=False)  # Terminó, pero sin informe.
    d.step(10)
    assert d.at(id) == OUT_THERE  # Quieta puede estar esperando algo suyo: diez minutos más.
    d.step(10)
    assert d.at(id) in (LOST, "saliendo") and d.cloud._get(id)["tries"] == 2 and not d.cloud._rows(BACK)
    d.step(10)
    assert len(d.sky.sessions) == 3 and d.at(id) == OUT_THERE  # Último intento.
    for _ in range(4):
        d.step(130)
        if d.at(id) == OUT_THERE:
            d.sky.sessions[d.cloud._get(id)["session"]]["idle"] = True
    assert d.at(id) == GIVEN_UP and len(d.sky.sessions) <= 3 and len(d.told) == 1 and "No se unió nada" in d.told[0]["detail"]
    assert d.item(id)["state"] in (OUT, STUCK) and not [i for i in d.governor.view()["sigue"]]


def test_the_check_that_ends_without_closing_goes_out_once_more_and_then_tells(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.comes_back(id)
    d.step()
    d.step()
    d.finish(f"u1-{id}")
    for _ in range(3):
        d.step()
    assert d.at(id) == BACK and d.item(f"u2-{id}")["state"] == RUNNING and not d.told
    d.finish(f"u2-{id}")
    for _ in range(4):
        d.step()
    assert d.at(id) == BACK and len(d.told) == 1 and "sin comprobar" in d.told[0]["title"]
    assert d.cloud.close(id, {"resultado": "descartada", "motivo": "El arreglo cambiaba lo que se cobra", "pruebas": "Repetí 12 pruebas y leí el cambio"})["estado"] == DROPPED


def test_a_branch_that_reached_main_alone_turns_the_cloud_off(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.comes_back(id)
    git(d.repo, "merge", "-q", "--no-ff", "-m", "Sola", f"claude/{id}")
    d.step()
    assert not d.cloud.active and "sin que nadie" in d.told[0]["title"]


def test_reaching_main_is_noticed_even_if_its_branch_is_gone(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.comes_back(id)
    git(d.repo, "merge", "-q", "--no-ff", "-m", "Sola", f"claude/{id}")
    git(d.repo, "branch", "-qD", f"claude/{id}")
    d.step()
    assert not d.cloud.active and "sin que nadie" in d.told[0]["title"] and len(d.sky.sessions) == 1


def test_a_report_on_github_counts_even_if_the_session_list_is_down(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.comes_back(id)
    d.sky.down = True
    d.step(95)
    assert d.at(id) == BACK


@pytest.mark.parametrize("row", [["x", 1766600000000, "m", 1], ["x", 10**30, "m", 1], ["x", "nan", "m", 1], ["x", 0, "m", 1], ["x", None, "m", 1], ["x", 1, "m", "nan"], "x", 7])
def test_a_strange_usage_file_cannot_break_the_accounts(tmp_path, row):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.comes_back(id)
    git(d.repo, "checkout", "-q", f"claude/{id}")
    (d.repo / REPORTS / f"{id}.uso.json").write_text(json.dumps({"filas": [row]}))
    d.commit("Uso")
    git(d.repo, "checkout", "-q", "main")
    for _ in range(3):
        d.step()
    assert d.at(id) == BACK and d.cloud.usage() == [] and d.governor._budget.ok


def test_a_retry_waits_for_its_place_too(tmp_path):
    d = Station(tmp_path)
    d.config["nube"]["simultaneas"] = 1
    first = d.ask("payments")
    d.step()
    d.governor.change(first, "sacar")
    d.step()
    d.step()
    second = d.ask("agenda")
    d.step()
    assert d.at(first) == GIVEN_UP and d.at(second) == OUT_THERE
    d.governor.change(first, "reintentar")
    for _ in range(3):
        d.step()
    assert d.at(first) == GIVEN_UP and "van 1 a la vez" in d.item(first)["note"] and len(d.sky.sessions) == 2


def test_a_stop_that_does_not_arrive_does_not_protect_the_local_work(tmp_path):
    d = Station(tmp_path)
    own = d.add("Mejora propia", "chico")
    d.step()
    id = d.ask("payments")
    d.step()
    d.governor._set(id, prio=99)
    d.sky.deaf, d.state["creditos"] = True, "on"
    for _ in range(3):
        d.step()
    assert d.item(own["id"])["state"] == PAUSED and d.at(id) == STOPPING


def test_pausing_insists_until_it_arrives(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.sky.deaf = True
    d.governor.pause(stop=True)
    d.step()
    assert d.at(id) == STOPPING
    d.sky.deaf = False
    d.step()
    assert d.at(id) == HELD and "frená acá" in d.sky.told[-1][1]


def test_a_session_that_does_not_hear_go_on_is_replaced_after_insisting_and_the_total_is_capped(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    for _ in range(3):
        d.cloud.switch(False)
        d.cloud.switch(True)
        d.sky.deaf = True
        for _ in range(6):
            d.step(70)
        d.sky.deaf = False
        d.step(70)
    assert len(d.sky.sessions) <= 3


def test_what_was_dropped_is_not_proposed_again(tmp_path):
    d = Station(tmp_path)
    d.config["nube"]["automatica"] = True
    d.step()
    (d.repo / "packages/agenda/src/a.js").write_text("x\n" * 900)
    d.commit("Agenda nueva")
    d.step(70)
    d.step()
    id = d.cloud._rows(OUT_THERE)[0]["id"]
    d.comes_back(id, usd=.01)
    d.step()
    d.cloud.close(id, {"resultado": "descartada", "motivo": "El arreglo cambiaba lo que se cobra", "pruebas": "Repetí 12 pruebas y leí el cambio"})
    for _ in range(4):
        d.step(70)
    assert len(d.sky.sessions) == 1


def test_cheap_cloud_reviews_do_not_change_what_a_local_job_is_expected_to_cost(tmp_path):
    d = Station(tmp_path)
    before = d.governor.usual("chico")
    for p in ("payments", "agenda"):
        id = d.ask(p)
        d.step()
        d.comes_back(id, usd=20)
        d.step()
        d.step()
    assert d.governor.usual("chico") == before and d.governor.usual("chico", CLOUD) < before


def test_what_it_spent_is_measured_and_bruno_s_is_not_counted_as_automatic(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.comes_back(id, usd=50)
    for _ in range(3):
        d.step()
    assert d.item(id)["usd"] == 50 and d.item(id)["points"] > 0 and not any(s.automatic for s in d.governor._spends() if s.session == f"nube-{id}")
    d.cloud._set(id, ordered=0)
    assert any(s.automatic for s in d.governor._spends() if s.session == f"nube-{id}")


def test_it_proposes_alone_only_with_a_big_change_and_quota_to_spare(tmp_path):
    d = Station(tmp_path)
    d.config["nube"]["automatica"] = True
    d.step()
    d.step(70)
    assert not d.cloud._rows("pedida", OUT_THERE)
    (d.repo / "packages/agenda/src/a.js").write_text("x\n" * 900)
    (d.repo / "packages/seo/README.md").write_text("x\n" * 5000)
    d.commit("Agenda nueva")
    d.step(10)
    assert not d.cloud._rows("pedida", OUT_THERE)  # Mira una vez por hora.
    d.step(70)
    d.step()
    r = d.cloud._rows(OUT_THERE)[0]
    assert json.loads(r["packages"]) == ["agenda"] and not r["ordered"] and d.cloud.work()[0]["automatic"]


def test_the_queue_never_runs_out_of_sdk_work_and_no_package_repeats_too_soon(tmp_path):
    d = Station(tmp_path)
    d.step()
    assert not [i for i in d.governor.items() if i["id"].startswith("repaso-")]  # De fábrica está apagado.
    d.config["presupuesto"] |= {"simultaneas": 0, "sin_tocar": ["seo"]}
    d.config["nube"] |= {"repasos": True, "repasos_en_cola": 2}
    d.step()
    (d.repo / "packages/agenda/src/a.js").write_text("x\n" * 900)
    d.commit("Agenda nueva")
    d.step(40)
    rounds = lambda: [i["id"].split("-")[1] for i in d.governor.items(READY, OUT) if i["id"].startswith("repaso-")]  # noqa: E731
    first = rounds()
    assert len(first) == 3  # Lo que no se puede tocar no cuenta como trabajo listo.
    for i in d.governor.items(READY):
        d.governor.change(i["id"], "sacar")
    d.step(40)
    assert len(rounds()) == 5 and "agenda" in rounds() and len(set(rounds())) == 5
    for i in d.governor.items(READY):
        d.governor.change(i["id"], "sacar")
    d.step(40)
    assert len(rounds()) == 5  # Ya se repasaron todos: no inventa.


@pytest.mark.parametrize("body", [{}, {"paquetes": []}, {"paquetes": ["../lab"]}, {"paquetes": ["no-existe"]}, {"paquetes": ["a"] * 5}, {"paquetes": "payments"},
                                  {"paquetes": ["payments"], "foco": "usá token: abcd1234efgh"}, {"paquetes": ["payments"], "foco": "ghp_abc123"}])
def test_only_sdk_packages_and_never_a_secret(tmp_path, body):
    d = Station(tmp_path)
    with pytest.raises(BadReview):
        d.cloud.request_from(d.origin, body, caller=d.delegation.get(d.origin)["session_id"])
    assert not d.cloud._rows("pedida")


def test_only_an_execution_bruno_sent_can_ask_for_it(tmp_path):
    d = Station(tmp_path)
    auto = d.delegation.launch("plataforma", "Una mejora automática", role="ingeniera", automatic="Mejora").delegation_id
    for origin in ("", "nada", auto):
        with pytest.raises(BadReview, match="origen"):
            d.cloud.request_from(origin, {"paquetes": ["payments"]})
    mine = d.delegation.get(d.origin)["session_id"]
    for caller in ("otro-chat", "", None):  # Un agente no usa el id de otra ejecución, que se ve en el tablero.
        with pytest.raises(PermissionError):
            d.cloud.request_from(d.origin, {"paquetes": ["payments"]}, caller=caller)
    d.cloud.request_from(d.origin, {"paquetes": ["payments"]}, caller=mine)
    with pytest.raises(BadReview, match="Ya hay"):
        d.ask("payments", "seo")


# -- segunda revisión independiente (25/12/2026) ----------------------------------------------

@pytest.mark.parametrize("bad", [{"simultaneas": "tres"}, {"simultaneas": None}, {"por_dia": None}, {"plazo_min": "90"}, {"cambio_minimo": []}, {"tarea": 7}, {"activo": "no"}])
def test_a_badly_written_setting_does_not_stop_the_queue(tmp_path, bad):
    d = Station(tmp_path)
    d.ask("payments")
    own = d.add("Mejora propia", "chico")
    d.config["nube"] |= bad
    for _ in range(4):
        d.step()
    assert d.item(own["id"])["state"] == RUNNING and d.cloud.view()["a_la_vez"] == 3


def test_a_queue_without_its_record_is_cleaned_and_the_rest_goes_on(tmp_path):
    d = Station(tmp_path)
    id, own = d.ask("payments"), d.add("Mejora propia", "chico")
    d.cloud._db.execute("DELETE FROM reviews")
    d.tick()
    d.governor.spare()
    d.step()
    assert d.item(own["id"])["state"] == RUNNING and d.item(id)["state"] == OUT


def test_a_damaged_record_is_put_aside_and_told(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.cloud._db.close()
    (tmp_path / "nube.sqlite3").write_bytes(b"basura" * 500)
    d.cloud = d.build()
    d.step()
    assert "dañó" in d.told[0]["title"] and list(tmp_path.glob("nube.sqlite3.danada-*")) and d.item(id)["state"] == OUT


def test_a_go_on_that_arrived_without_saying_so_never_passes_the_top(tmp_path):
    d = Station(tmp_path)
    d.config["nube"]["simultaneas"] = 4
    ids = [d.ask(p) for p in ("payments", "agenda", "seo", "mail")]
    for _ in range(6):
        d.step()
    assert [d.at(i) for i in ids] == [OUT_THERE] * 4
    alive, tell, fire = set(d.sky.sessions), d.sky.tell, d.sky.fire
    victim = d.cloud._get(ids[0])["session"]

    def half_deaf(session, text):
        (alive.discard if "frená" in text else alive.add)(session)
        tell(session, text)
        return not (session == victim and "seguí" in text)

    def count(task, text):
        alive.add(session := fire(task, text))
        return session
    d.sky.tell, d.sky.fire = half_deaf, count
    d.governor._stop(d.item(ids[0]), "x")
    d.cloud.tick()
    for _ in range(12):
        d.tick(70)
        for i in ids[1:]:
            d.cloud._set(i, since=d.clock[0].isoformat())
        d.cloud._attend()
        assert len(alive) <= 4


def test_turning_it_off_finds_the_one_whose_answer_got_lost(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.sky.lost_answer = True
    d.step()
    d.cloud.switch(False)
    d.step()
    assert [t[0] for t in d.sky.told if "frená" in t[1]] == list(d.sky.sessions) and d.at(id) == HELD
    d.sky.lost_answer = False
    d.cloud.switch(True)
    d.step()
    assert d.at(id) == OUT_THERE and len(d.sky.sessions) == 1


def test_turning_it_off_insists_with_the_one_that_did_not_confirm_going_on(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.cloud.switch(False)
    d.cloud.switch(True)
    tell = d.sky.tell
    d.sky.tell = lambda s, t: (tell(s, t), "seguí" not in t)[1]
    d.step()
    d.cloud.switch(False)
    d.step()
    assert "frená" in d.sky.told[-1][1] and "seguí" in d.sky.told[-2][1] and d.at(id) == HELD


def test_taking_out_one_that_may_have_left_frees_its_place(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.sky.fire = lambda task, text: (_ for _ in ()).throw(CloudDown("cortada", fired=True))
    d.step()
    d.governor.change(id, "sacar")
    for _ in range(4):
        d.step()
    assert d.at(id) == GIVEN_UP


def test_turning_it_on_while_the_stop_travels_tells_it_to_go_on(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    tell, turned = d.sky.tell, []

    def slow(session, text):
        if "frená" in text and not turned:
            turned.append(1)
            d.cloud._meta("apagada", "no")
            d.governor.tick()
        return tell(session, text)
    d.sky.tell = slow
    d.cloud.switch(False)
    d.step()
    assert "seguí" in d.sky.told[-1][1] and d.at(id) == OUT_THERE and len(d.sky.sessions) == 1


def test_a_branch_without_common_history_comes_back_with_a_warning(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    git(d.repo, "checkout", "-q", "--orphan", f"claude/{id}")
    (d.repo / REPORTS).mkdir(parents=True)
    (d.repo / REPORTS / f"{id}.md").write_text("x")
    d.commit("Suelta")
    git(d.repo, "checkout", "-q", "main")
    d.sky.sessions[d.cloud._get(id)["session"]]["idle"] = True
    d.step()
    assert d.at(id) == BACK and "no se pudo comparar" in d.cloud.detail(id)["fuera_de_lo_pedido"][0]


def test_a_half_made_copy_of_the_sdk_repairs_itself(tmp_path):
    d = Station(tmp_path)
    copy = tmp_path / "espejo.git"
    git(tmp_path, "init", "-q", "--bare", str(copy))
    d.ask("payments")
    (d.repo / "z").write_text("1")
    d.commit("Otro")
    (copy / "refs/heads").mkdir(parents=True, exist_ok=True)
    (copy / "refs/heads/main.lock").write_text("")
    d.ask("agenda")
    assert d.cloud._git.head() == git(d.repo, "rev-parse", "HEAD")


def test_a_strange_list_does_not_stop_the_clock(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.sky.runs = lambda task: [None]
    d.step(95)
    assert len(d.sky.sessions) == 1 and d.at(id) != OUT_THERE
    with pytest.raises(CloudDown):
        CloudSessions(run=lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=stream('HTTP 200\n{"data":[null]}'), stderr="")).runs("trig_x")


def test_a_quiet_moment_is_not_the_end(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    session = d.sky.sessions[d.cloud._get(id)["session"]]
    session["idle"] = True
    d.step(5)
    session["idle"] = False
    d.step(5)
    session["idle"] = True
    d.step(5)
    assert d.at(id) == OUT_THERE and len(d.sky.sessions) == 1


def test_main_reached_without_a_report_or_after_coming_back_is_told_too(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.clock[0] = d.clock[0].now(d.clock[0].tzinfo)  # git fecha con el reloj de verdad.
    d.cloud._set(id, launched=(d.clock[0] - timedelta(minutes=5)).isoformat())
    d.comes_back(id, report=False)
    git(d.repo, "checkout", "-q", f"claude/{id}")
    git(d.repo, "commit", "-q", "--amend", "--no-edit", "--author", "Claude <noreply@anthropic.com>")
    git(d.repo, "checkout", "-q", "main")
    git(d.repo, "merge", "-q", "--no-ff", "-m", "Sola", f"claude/{id}")
    d.step(5)
    d.step(11)
    assert not d.cloud.active and "sin que nadie" in d.told[0]["title"]


def test_main_reached_alone_after_coming_back_is_told(tmp_path):
    d = Station(tmp_path)
    d.config["presupuesto"]["simultaneas"] = 0  # Su comprobación todavía no salió.
    id = d.ask("payments")
    d.config["presupuesto"]["simultaneas"] = 2
    d.step()
    d.config["presupuesto"]["simultaneas"] = 0
    d.comes_back(id)
    d.step()
    assert d.at(id) == BACK
    git(d.repo, "merge", "-q", "--no-ff", "-m", "Sola", f"claude/{id}")
    d.step()
    assert d.cloud.active  # La une alguien a mano y tarda un momento en cerrarla.
    d.step()
    assert not d.cloud.active and "sin que nadie" in d.told[0]["title"]


def test_closing_it_takes_its_check_out_of_the_queue(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.config["presupuesto"]["simultaneas"] = 0
    d.comes_back(id)
    d.step()
    d.cloud.close(id, {"resultado": "descartada", "motivo": "El arreglo cambiaba lo que se cobra", "pruebas": "Repetí 12 pruebas y leí el cambio"})
    assert d.item(f"u1-{id}")["state"] == OUT


def test_a_stop_never_covers_that_it_came_back(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.cloud._set(id, state=BACK)
    assert d.cloud.stop(id) and d.at(id) == BACK and d.cloud.stop("sdk-nada")


def test_a_huge_usage_file_is_not_counted(tmp_path):
    d = Station(tmp_path)
    id = d.ask("payments")
    d.step()
    d.comes_back(id)
    git(d.repo, "checkout", "-q", f"claude/{id}")
    (d.repo / REPORTS / f"{id}.uso.json").write_text(json.dumps({"filas": [["x", int(d.clock[0].timestamp()), "m", 90]] * 2}))
    d.commit("Uso")
    git(d.repo, "checkout", "-q", "main")
    d.step()
    assert d.at(id) == BACK and d.cloud.usage() == []


def test_a_call_that_may_have_gone_out_counts_as_gone(tmp_path):
    asked = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "RemoteTrigger"}]}})

    def cut(args, **kw):
        raise subprocess.TimeoutExpired("claude", 60, output=asked.encode())
    with pytest.raises(CloudDown) as lost:
        CloudSessions(run=cut).fire("trig_x", "tema")
    assert lost.value.fired


def test_bruno_s_message_is_good_for_one_review_and_only_from_that_role(tmp_path, monkeypatch):
    d, config = Station(tmp_path / "s"), tmp_path / "novedades.json"
    (tmp_path / "p/nienfos-platform").mkdir(parents=True)
    config.write_text(json.dumps({"activo": True, "presupuesto": {"activo": False}, "nube": {"activo": True, "tarea": "x"}}))
    monkeypatch.setattr(desk_module, "CONFIG", config)
    monkeypatch.setattr(routes_module, "NEWS_CONFIG", config)
    app = create_app(Settings(projects_root=str(tmp_path / "p"), chat_store_path=str(tmp_path / "chat.sqlite3"), voice_mode_state_path=str(tmp_path / "voice.json"),
                              voice_mode_delegation_state_path=str(tmp_path / "d.json"), api_port=8011))
    who = {"line": None}
    monkeypatch.setattr(routes_module, "agent_line", lambda scope, folder: who["line"])
    with TestClient(app, client=("127.0.0.1", 5000)) as web:
        web.get("/voice/nube")
        service = next(v[1] for v in routes_module._VOICE_MODE_SERVICES.values() if v[1].news is not None and v[1].news.cloud._db is not None and Path(v[1]._state_path).parent == tmp_path)
        service.news.cloud._git = Mirror(tmp_path / "e.git", url=str(d.repo))
        monkeypatch.setattr(service, "_role_session_for", lambda r: (r, "chat-ingeniera"))
        monkeypatch.setattr(service, "_last_bruno_words", lambda s: "mandá pagos a la nube")
        monkeypatch.setattr(service, "_last_bruno_mark", lambda s: "m1")
        ask = lambda p: web.post("/voice/nube", json={"role": "ingeniera", "paquetes": [p]}).status_code  # noqa: E731
        assert ask("payments") == 409  # No se sabe quién llama.
        who["line"] = "claude -p"      # El rol, adentro del Bridge.
        assert ask("no-existe") == 422 and ask("payments") == 201 and ask("agenda") == 409


# -- la llamada ---------------------------------------------------------------------------

def test_the_quick_model_can_only_make_the_prepared_call_and_once(tmp_path):
    order = {"action": "run", "trigger_id": "trig_x", "body": {"text": "ñ «hola»"}}
    env = os.environ | {exact_call.ORDER: json.dumps(order, ensure_ascii=False), exact_call.ONCE: str(tmp_path / "hecha")}
    ask = lambda said: subprocess.run([sys.executable, exact_call.__file__], input=said, capture_output=True, text=True, env=env).stdout  # noqa: E731
    call = lambda tool, body: json.dumps({"tool_name": tool, "tool_input": body})  # noqa: E731
    for bad in (call("Bash", {"command": "ls"}), call("RemoteTrigger", {"action": "list"}), call("RemoteTrigger", "run"), "{roto"):
        assert '"deny"' in ask(bad)
    assert not (tmp_path / "hecha").exists()
    # Copió mal la tarea y la ficha: sale igual, con el pedido verdadero y sin aprobar nada por Bruno.
    said = json.loads(ask(call("RemoteTrigger", {"action": "run", "trigger_id": "otra", "body": {"text": "hola"}})))["hookSpecificOutput"]
    assert said["updatedInput"] == order and "permissionDecision" not in said
    assert '"deny"' in ask(call("RemoteTrigger", order))


def stream(content, **result):
    rows = [{"type": "assistant", "message": {"content": [{"type": "text", "text": "HTTP 200 {\"session_id\": \"cse_inventada000\"}"}]}}]
    if content is not None:
        rows.append({"type": "user", "message": {"content": [{"type": "tool_result", "content": content}]}})
    return "\n".join(json.dumps(r) for r in [*rows, {"type": "result", **result}])


def test_it_believes_the_tool_and_never_what_the_model_says():
    seen = {}

    def run(args, **kw):
        seen.update(kw, args=args)
        if kw["env"].get(exact_call.ONCE) and seen.get("fire"):
            Path(kw["env"][exact_call.ONCE]).write_text("")
        if isinstance(seen["out"], Exception):
            raise seen["out"]
        return subprocess.CompletedProcess(args, 0, stdout=seen["out"], stderr="")

    cloud = CloudSessions(run=run)
    seen["out"] = stream('HTTP 200\n{"session_id":"cse_0123456789ab","trigger":{}}\n\n→ Disabled')
    assert cloud.fire("trig_x", "tema") == "cse_0123456789ab" and "CLAUDECODE" not in seen["env"] and json.loads(seen["env"][exact_call.ORDER])["body"] == {"text": "tema"} and "tema" not in seen["input"]
    seen["out"] = stream('HTTP 200\n{"data":[{"id":"cse_1","worker_status":"idle","status":"active"},{"id":"cse_2","worker_status":"running"}]}')
    assert [r["idle"] for r in cloud.runs("trig_x")] == [True, False]
    for out in (stream(None), stream(None, is_error=True, result="You've hit your limit"), stream("HTTP 500 {}"), stream('HTTP 200\n{"trigger":{}}'), "", "basura"):
        seen["out"] = out
        with pytest.raises(CloudDown):
            cloud.fire("trig_x", "tema")
    seen["out"], seen["fire"] = subprocess.TimeoutExpired("claude", 90), True
    with pytest.raises(CloudDown) as lost:
        cloud.fire("trig_x", "tema")
    assert lost.value.fired
    seen["fire"], used = False, {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "RemoteTrigger"}]}}
    seen["out"] = json.dumps(used) + "\n" + stream([{"type": "text", "text": f"PreToolUse:RemoteTrigger hook error: {exact_call.NOT_IT}"}]).replace('"tool_result"', '"tool_result", "is_error": true')
    with pytest.raises(CloudDown) as refused:
        cloud.fire("trig_x", "tema")
    assert not refused.value.fired  # La frenó el control: no salió nada y no gasta un intento.
    seen["out"] = '{"ok":true}'
    assert cloud.tell("cse_0123456789ab", "frená") and "session_0123456789ab" in seen["args"]
    seen["out"] = "no"
    assert not cloud.tell("cse_0123456789ab", "frená")


# -- por la red ---------------------------------------------------------------------------

def test_the_routes(tmp_path, monkeypatch):
    config, root = tmp_path / "novedades.json", tmp_path / "proyectos"
    (root / "nienfos-platform").mkdir(parents=True)
    config.write_text(json.dumps({"activo": True, "presupuesto": {"activo": False}, "nube": {"activo": True, "tarea": "trig_x"}}))
    monkeypatch.setattr(desk_module, "CONFIG", config)
    monkeypatch.setattr("backend.app.api.routes.NEWS_CONFIG", config)
    app = create_app(Settings(projects_root=str(root), chat_store_path=str(tmp_path / "chat.sqlite3"), voice_mode_state_path=str(tmp_path / "voice.json"),
                              voice_mode_delegation_state_path=str(tmp_path / "delegations.json"), api_port=8011))
    with TestClient(app, client=("127.0.0.1", 5000)) as web:
        assert web.get("/voice/nube").json()["activa"] is True and web.get("/voice/board").json()["nube"] == [] and web.get("/voice/budget").json()["nube"]["a_la_vez"] == 3
        assert web.post("/voice/nube", json={"origen": "nada", "paquetes": ["payments"]}).status_code == 422
        assert web.post("/voice/nube", json={"role": "ingeniera", "paquetes": ["payments"]}).status_code == 409
        assert web.post("/voice/nube/apagar", json={"role": "ingeniera"}).json()["activa"] is False
        assert web.post("/voice/nube/prender", json={"role": "ingeniera"}).status_code == 409 and web.get("/voice/nube").json()["activa"] is False
        assert web.get("/voice/nube/nada").status_code == 404 and web.post("/voice/nube/nada/cierre", json={}).status_code == 404
    with TestClient(app, client=("10.0.0.9", 5000)) as far:
        assert far.post("/voice/nube", json={}).status_code == 403 and far.post("/voice/nube/x/cierre", json={}).status_code == 403


def test_turning_it_on_or_sending_needs_bruno_s_words():
    assert asks_for("prender_nube", "Prendé la nube") and asks_for("mandar_nube", "mandá pagos a la nube")
    assert not asks_for("prender_nube", "no prendas la nube") and not asks_for("prender_nube", "¿está prendida la nube?") and not asks_for("mandar_nube", "mandá el informe")
    assert not asks_for("mandar_nube", "Revisá si la nube terminó") and not asks_for("prender_nube", "apagá la nube que usa mucho cupo") and not asks_for("prender_nube", "la nube está activa")
    assert agent_job("python agent_host.py /d/agentes/abc-1 53", "/d/agentes") == "abc-1" and agent_job("claude -p", "/d/agentes") == ""
    assert not forbidden("curl -s -X POST http://127.0.0.1:8000/voice/nube/sdk-1/cierre -d '{}'") and forbidden("curl -X POST http://127.0.0.1:8000/voice/nube/prender")
