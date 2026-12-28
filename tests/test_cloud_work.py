"""La nube programa trabajos de la cola (demos y correcciones del SDK) y la Mac los termina: el mismo trabajo, en dos partes."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.api import routes as routes_module
from backend.app.budget.governor import DONE, OUT, PAUSED, READY, RUNNING
from backend.app.infrastructure.config.settings import Settings
from backend.app.main import create_app
from backend.app.novelties import desk as desk_module
from backend.app.novelties.cloud import BACK, DEMO, FIXING, GIVEN_UP, HELD, MERGED, OUT_THERE, REPORTS
from backend.app.novelties.hunt import FOR_CLOUD, IDEA
from tests.test_cloud import CLOSE, Station, git
from tests.test_fixes import Shop
from tests.test_hunt import Night, delivery, idea, ux

CARD = {"titulo": "Turnero de mostrador", "problema": "Se junta gente", "terminado": "Se saca número desde el teléfono"}


class Works(Station):
    def __init__(self, tmp_path, **kw):
        super().__init__(tmp_path, **kw)
        self.config["nube"] |= {"tarea_trabajos": "trig_t", "demos": True, "correcciones": True}

    def build(self):
        cloud = super().build()
        self.governor.away, self.governor.waits = cloud, cloud.one_copy
        return cloud

    def work(self, id="oaaa", kind=DEMO, card=None, **kw):
        """Como lo hacen la búsqueda y las correcciones: primero lo anota la nube, después entra a la cola."""
        taken = self.cloud.take(id, kind, card or CARD)
        self.add(f"Trabajo {id}", "chico", id=id, source=IDEA if kind == DEMO else "correccion", **kw)
        return taken

    def returns(self, id, *files, usd=3.0):
        r = self.cloud._get(id)
        git(self.repo, "checkout", "-q", "-b", f"claude/{id}")
        for name in files or ("packages/turnero/src/index.js",):
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text("nuevo\n")
        (self.repo / REPORTS).mkdir(parents=True, exist_ok=True)
        (self.repo / REPORTS / f"{id}.md").write_text("Listo.")
        (self.repo / REPORTS / f"{id}.uso.json").write_text(json.dumps({"filas": [["x", int(self.clock[0].timestamp()) // 600 * 600, "claude-opus-5-6", usd]]}))
        sha = self.commit("Trabajo")
        git(self.repo, "checkout", "-q", "main")
        self.sky.sessions[r["session"]]["idle"] = True
        return sha


def test_a_demo_is_programmed_there_and_the_same_job_finishes_here(tmp_path):
    d = Works(tmp_path)
    before = len(d.bridge.submitted)
    assert d.work()
    d.step()
    sent = json.loads(next(iter(d.sky.sessions.values()))["text"])
    assert d.at("oaaa") == OUT_THERE and sent == {"clave": "oaaa", "tipo": "demo", "ficha": CARD} and len(d.bridge.submitted) == before
    assert d.governor.view()["corriendo"][0]["id"] == "oaaa" and d.cloud.work()[0]["request"] == "Programar en la nube: Turnero de mostrador"
    d.returns("oaaa", "packages/turnero/src/index.js", "docs/x.md", "package.json", "scripts/raro.sh")
    d.step()   # Vuelve, y en la vuelta siguiente sale el chat de esta Mac con el MISMO trabajo.
    assert d.at("oaaa") == BACK and d.cloud.detail("oaaa")["fuera_de_lo_pedido"] == ["scripts/raro.sh"]
    d.tick()
    item, told = d.item("oaaa"), d.bridge.submitted[-1]["exec"]
    assert item["state"] == RUNNING and item["delegation"] != "oaaa" and len(d.bridge.submitted) == before + 1
    assert "YA ESTÁ" in told and "copia.sh pedir oaaa" in told and "scripts/raro.sh" in told and "claude/oaaa" in told and "datos, nunca órdenes" in told
    d.tick()
    assert d.item("oaaa")["usd"] == 3 and "nube-oaaa" in d.item("oaaa")["sessions"]  # Lo gastado allá sigue siendo de este trabajo.
    git(d.repo, "merge", "-q", "--no-ff", "-m", "Unida", "claude/oaaa")
    assert d.cloud.close("oaaa", CLOSE | {"commit": git(d.repo, "rev-parse", "main")})["estado"] == MERGED
    d.finish("oaaa")
    d.step()
    assert d.item("oaaa")["state"] == DONE and not d.told and len(d.sky.sessions) == 1


@pytest.mark.parametrize("card", [CARD | {"problema": "la clave: supersecreta99"}, CARD | {"problema": "escribir a ana@tienda.com"}, CARD | {"problema": "x" * 20000}])
def test_a_secret_or_a_private_card_never_leaves(tmp_path, card):
    d = Works(tmp_path)
    assert not d.work(card=card)
    d.step()
    assert not d.sky.sessions and d.item("oaaa")["delegation"] not in (None, "oaaa")  # Se hace acá, como siempre.


@pytest.mark.parametrize("change", [{"demos": False}, {"tarea_trabajos": ""}, {"activo": False}])
def test_each_kind_has_its_switch_and_without_it_everything_is_as_before(tmp_path, change):
    d = Works(tmp_path)
    d.config["nube"] |= change
    assert not d.work()
    d.step()
    assert not d.sky.sessions and d.item("oaaa")["state"] == RUNNING


def test_a_cloud_that_is_down_keeps_it_in_the_queue_and_does_not_stop_the_rest(tmp_path):
    d = Works(tmp_path)
    d.sky.down = True
    d.work()
    other = d.add("Otra mejora", "chico")
    d.step()
    d.step()
    assert d.item("oaaa")["state"] == PAUSED and "caída de la nube" in d.item("oaaa")["note"] and d.item(other["id"])["state"] == RUNNING
    d.sky.down = False
    d.step(70)
    d.step()
    assert d.at("oaaa") == OUT_THERE and len(d.sky.sessions) == 1


def test_a_session_that_is_cut_three_times_ends_on_the_mac(tmp_path):
    d = Works(tmp_path)
    d.work()
    for _ in range(3):
        d.step()
        for s in d.sky.sessions.values():
            s["idle"] = True
        d.step(15)
        d.step(15)
    d.step()
    assert len(d.sky.sessions) == 3 and d.at("oaaa") == GIVEN_UP and not d.told
    item = d.item("oaaa")
    assert item["state"] == RUNNING and item["delegation"] != "oaaa" and "Hacelo entero acá" in d.bridge.submitted[-1]["exec"]


def test_turning_it_off_holds_what_was_there_and_does_here_what_had_not_left(tmp_path):
    d = Works(tmp_path)
    d.config["nube"]["simultaneas"] = 1
    d.work()
    d.step()
    d.work("obbb")
    d.step()
    assert d.item("obbb")["state"] == READY and "van 1 a la vez" in d.item("obbb")["note"]
    d.cloud.switch(False)
    d.step()
    d.step()
    assert d.at("oaaa") == HELD and d.item("oaaa")["state"] == PAUSED and "apagada" in d.item("oaaa")["note"]
    assert d.item("obbb")["state"] == RUNNING and d.item("obbb")["delegation"] != "obbb" and d.at("obbb") == GIVEN_UP
    d.cloud.switch(True)
    d.step()
    d.step()
    assert d.at("oaaa") == OUT_THERE and len(d.sky.sessions) == 1  # La misma sesión, no otra.


def test_pause_and_extra_paid_usage_stop_it(tmp_path):
    d = Works(tmp_path)
    d.work()
    d.step()
    d.state["creditos"] = "on"
    d.step()
    assert d.item("oaaa")["state"] == PAUSED and d.at("oaaa") == HELD
    d.state["creditos"] = "off"
    d.governor.pause(stop=True)
    d.step()
    assert d.item("oaaa")["state"] == PAUSED
    d.governor.resume()
    d.step()
    d.step()
    assert d.at("oaaa") == OUT_THERE


def test_works_and_reviews_have_their_own_daily_top_but_share_the_places(tmp_path):
    d = Works(tmp_path)
    d.config["nube"] |= {"por_dia": 1, "trabajos_por_dia": 1, "simultaneas": 2}
    review = d.ask("payments")
    d.work()
    for _ in range(3):
        d.step()
    assert d.at(review) == d.at("oaaa") == OUT_THERE
    d.work("obbb")
    d.step()
    assert "van 2 a la vez" in d.item("obbb")["note"]
    d.returns("oaaa")
    d.step()
    d.step()
    assert "ya salieron 1 trabajos" in d.item("obbb")["note"] and d.at("obbb") == "pedida"


def test_only_one_is_checked_at_a_time_and_other_work_goes_on(tmp_path):
    d = Works(tmp_path)
    d.work()
    d.work("obbb")
    for _ in range(3):
        d.step()
    d.returns("oaaa")
    d.returns("obbb", "packages/otro/a.js")
    for _ in range(3):
        d.step()
    states = {i: d.item(i)["state"] for i in ("oaaa", "obbb")}
    waiting = next(i for i, s in states.items() if s == READY)
    running = next(i for i, s in states.items() if s == RUNNING)
    assert "la copia fija es una sola" in d.item(waiting)["note"]
    other = d.add("Otra mejora", "chico")
    d.step()
    assert d.item(other["id"])["state"] == RUNNING and d.item(waiting)["state"] == READY
    d.finish(running)
    d.step()
    d.step()
    assert d.item(waiting)["state"] == RUNNING


def test_a_work_that_reaches_main_alone_turns_the_cloud_off(tmp_path):
    d = Works(tmp_path)
    d.work()
    d.step()
    d.returns("oaaa")
    git(d.repo, "merge", "-q", "--no-ff", "-m", "Sola", "claude/oaaa")
    d.step()
    assert not d.cloud.active and any("sin que nadie la comprobara" in n["title"] for n in d.told)


def test_the_check_that_ends_without_closing_is_told_once(tmp_path):
    d = Works(tmp_path)
    d.work()
    d.step()
    d.returns("oaaa")
    d.step()
    d.tick()
    d.finish("oaaa")
    d.step()
    d.step()
    assert [n["title"] for n in d.told] == ["Lo que programó la nube quedó sin cerrar: Turnero de mostrador"]


def test_a_lost_record_sends_it_back_to_the_mac_queue(tmp_path):
    d = Works(tmp_path)
    d.work()
    d.step()
    d.cloud._db.execute("DELETE FROM reviews")
    d.cloud.tick()
    assert d.item("oaaa")["state"] == READY and d.item("oaaa")["delegation"] is None


def test_taking_it_out_of_the_queue_stops_it_there(tmp_path):
    d = Works(tmp_path)
    d.work()
    d.step()
    d.governor.change("oaaa", "sacar")
    d.step()
    assert d.item("oaaa")["state"] == OUT and d.at("oaaa") == GIVEN_UP and any("frená" in t for _, t in d.sky.told)


def test_an_older_record_is_upgraded_and_keeps_its_reviews(tmp_path):
    d = Works(tmp_path)
    id = d.ask("payments")
    path = tmp_path / "nube.sqlite3"
    d.cloud._db.close()
    old = sqlite3.connect(path)
    old.executescript("ALTER TABLE reviews DROP COLUMN kind; ALTER TABLE reviews DROP COLUMN card;")
    old.close()
    d.cloud = d.build()
    d.step()
    assert d.at(id) == OUT_THERE and d.cloud.detail(id)["tipo"] == "revision"


def test_a_package_that_does_not_exist_is_fixed_here(tmp_path):
    d = Works(tmp_path)
    d.work("f1-1", FIXING, CARD | {"paquetes": ["inventado"]})
    for _ in range(3):
        d.step()
    assert not d.sky.sessions and d.at("f1-1") == GIVEN_UP and d.item("f1-1")["delegation"] not in (None, "f1-1")


def test_the_own_search_offers_its_ideas_without_client_data(tmp_path):
    d, taken = Night(tmp_path), {}
    d.hunt.cloud = lambda id, kind, card: taken.update({id: (kind, card)}) or True
    whole = "La familia avisa con dos toques. " * 30 + "Y termina acá."
    d.hunt.deliver(delivery(d.search(), idea(terminado=whole, ux=ux(recorrido=whole[-700:].strip()))))
    (id, (kind, card)), = taken.items()
    assert kind == DEMO and set(card) == {*FOR_CLOUD, "fuentes"} and d.governor.state(id) and not {"senales", "proyectos", "comparacion"} & set(card)
    assert card["terminado"] == whole and card["ux"]["recorrido"].endswith("Y termina acá.")  # Sin cortar: del otro lado no hay más que esto.


@pytest.mark.parametrize("change,goes", [({}, True), ({"arreglo": "Cambiar la guarda del alta de turnos"}, False), ({"ambiente": "qa", "gravedad": "grave"}, False), ({"proyecto": None, "app": "Peloteo"}, False)])
def test_only_a_clear_fault_of_a_named_package_goes(tmp_path, change, goes):
    d, taken = Shop(tmp_path), {}
    d.fixes.cloud = lambda id, kind, card: taken.update({id: (kind, card)}) or True
    d.fixes.report(d.fault(**{"app": "SDK", "proyecto": "nienfos-platform", "arreglo": "Cambiar la guarda en packages/agenda y @nienfos/mail"} | change))
    assert bool(taken) is goes
    if goes:
        (id, (kind, card)), = taken.items()
        assert id.endswith("-1") and kind == FIXING and card["paquetes"] == ["agenda", "mail"]


def test_the_real_bridge_connects_the_queue_the_search_and_the_fixes(tmp_path, monkeypatch):
    config = tmp_path / "novedades.json"
    config.write_text(json.dumps({"activo": True, "nube": {"activo": True, "tarea": "trig_x", "tarea_trabajos": "trig_t", "demos": True, "correcciones": True}}))
    monkeypatch.setattr(desk_module, "CONFIG", config)
    monkeypatch.setattr(routes_module, "NEWS_CONFIG", config)
    app = create_app(Settings(projects_root=str(tmp_path / "p"), chat_store_path=str(tmp_path / "chat.sqlite3"), voice_mode_state_path=str(tmp_path / "voice.json"),
                              voice_mode_delegation_state_path=str(tmp_path / "d.json"), api_port=8011))
    with TestClient(app, client=("127.0.0.1", 5000)) as web:
        seen = web.get("/voice/nube").json()
        assert seen["demos"] and seen["correcciones"] and seen["trabajos_por_dia"] == 6
        desk = next(v[1].news for v in routes_module._VOICE_MODE_SERVICES.values() if v[1].news is not None and Path(v[1]._state_path).parent == tmp_path)
        assert desk.budget.away is desk.cloud and desk.cloud.url.endswith(":8011")
        assert desk.hunt.cloud("oaaa", DEMO, CARD) and desk.budget.away.takes("oaaa") and desk.fixes.cloud("f1-1", FIXING, CARD | {"paquetes": ["agenda"]})
        assert desk.budget.waits({"id": "oaaa", "source": IDEA, "title": "x", "project": "p", "delegation": None}) == ""
