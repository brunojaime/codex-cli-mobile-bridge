"""Buscar integraciones todos los días con la cola del regulador de verdad: de la ficha al trabajo, sin ruido, con sus frenos y su apagado."""
from __future__ import annotations

import json
from threading import Thread

from fastapi.testclient import TestClient

from backend.app.api import routes
from backend.app.budget.governor import READY, RUNNING
from backend.app.infrastructure.config.settings import Settings
from backend.app.main import create_app
from backend.app.novelties import desk as desk_module
from backend.app.novelties.radar import GUIDE, Radar
from tests.test_budget import Desk
from tests.test_radar import good, pass_of, searches

SEARCH = "tema-integraciones-2026-12-23"


def wired(tmp_path):
    d = Desk(tmp_path)
    d.config |= {"radar": {"activo": True}}
    d.told = []
    d.radar = Radar(path=tmp_path / "radar.sqlite3", config=lambda: d.config, now=lambda: d.clock[0], queue=d.governor.add, state=d.governor.state, notify=d.told.append, get=lambda _u: b"si")
    d.radar.explored = lambda: True
    d.radar.used, d.governor.quiet, d.governor.waits = d.governor.used, d.radar.quiet, d.radar.waits
    d.governor.guides["radar"] = GUIDE.format(url="http://x")

    def go(minutes=5):
        d.tick(minutes)
        d.radar.tick()
        return {i["id"]: i["state"] for i in d.governor.items("lista", "corriendo", "en_pausa", "hecha", "frenada")}

    def finish(id):
        d.bridge.finish(d.item(id)["chat"], "Listo.\nPARA BRUNO: terminó.\nEJECUCIÓN: TERMINADA")
        d.delegation.board()
    d.go, d.finish = go, finish
    return d


def test_from_the_search_to_the_integration_job_through_the_real_queue(tmp_path):
    d = wired(tmp_path)
    assert d.go() == {SEARCH: READY}
    assert d.go() == {SEARCH: RUNNING}
    sent = d.bridge.submitted[0]["exec"]
    assert "Frente de hoy: Salud" in sent and "de 2 a 6 búsquedas" in sent
    d.radar.deliver(pass_of("2026-12-23", "a", good("Impresora de tickets", valor=3), good("Firma a distancia", valor=5)))
    sign = next(c["id"] for c in d.radar.view()["probando"] if c["titulo"] == "Firma a distancia")
    build = f"integra-integraciones-{sign}"
    d.finish(SEARCH)
    assert d.go() == {SEARCH: "hecha", build: RUNNING}
    assert "integraciones-demo-dev" in d.bridge.submitted[1]["exec"] and "quedó en packages/connectors" in d.bridge.submitted[1]["exec"]
    d.radar.settle(sign, "adoptada", "Firma desde el teléfono, probada en la demo.", link="https://demo.dev")
    assert d.go() == {SEARCH: "hecha", build: RUNNING}
    d.finish(build)
    after = d.go()
    assert after[build] == "hecha" and len([i for i in after if i.startswith("integra-")]) == 2
    assert [i["title"] for t in d.told for i in t["items"]] == ["Integración lista para ver: Firma a distancia"]
    works = [w for w in d.delegation._load()["delegations"] if w.get("automatic")]
    assert len(works) == 2 and all(w["silent"] for w in works)  # Ni la búsqueda ni la integración avisan por su cuenta.


def test_the_brakes_hold_it_and_days_do_not_pile_up(tmp_path):
    d = wired(tmp_path)
    d.free_gb = 12
    for _ in range(4):
        d.go(), d.go(24 * 60 - 5)
    assert list(d.go()) == [SEARCH] and d.item(SEARCH)["state"] == READY and not d.bridge.submitted
    d.free_gb = 50
    d.governor.pause()
    assert d.go()[SEARCH] == READY


def test_turned_off_what_was_in_the_queue_does_not_start_and_turned_on_it_does(tmp_path):
    d = wired(tmp_path)
    d.go()
    d.config["radar"]["temas"] = []
    assert d.go() == d.go() == {SEARCH: READY} and "apagado" in d.item(SEARCH)["note"] and not d.bridge.submitted
    del d.config["radar"]["temas"]
    assert d.go() == {SEARCH: RUNNING}


def test_the_radar_and_the_queue_do_not_wait_for_each_other_forever(tmp_path):
    d = wired(tmp_path)
    d.go()
    d.radar.have = lambda: d.governor.titles()

    def deliver():
        for n in range(40):
            d.radar.deliver({"pasada": f"tema-integraciones-2026-11-{n}", "busquedas": searches(1, 1, f"t{n}"), "fichas": [good(f"Cosa{n}", proveedor=f"P{n}")]})
            d.radar.view()

    def turn():
        for _ in range(40):
            d.governor.tick()
            d.governor.view()
    threads = [Thread(target=t, daemon=True) for t in (deliver, turn)]
    [t.start() for t in threads]
    [t.join(40) for t in threads]
    assert not any(t.is_alive() for t in threads)


def test_the_bridge_connects_it_all(tmp_path, monkeypatch):
    config = tmp_path / "novedades.json"
    config.write_text(json.dumps({"activo": True, "radar": {"activo": True}}))
    monkeypatch.setattr(routes, "NEWS_CONFIG", config)
    monkeypatch.setattr(desk_module, "CONFIG", config)
    monkeypatch.setenv("FLEET_REGISTRY", str(tmp_path / "sin-flota.json"))
    monkeypatch.setenv("ROLE_CONNECTORS_CONFIG", str(tmp_path / "sin.json"))
    monkeypatch.setattr(routes, "catalog_titles", lambda _p: ["Zapier"])
    app = create_app(Settings(chat_store_backend="memory", projects_root=str(tmp_path), voice_mode_state_path=str(tmp_path / "v.json"), voice_mode_delegation_state_path=str(tmp_path / "d.json"),
                              voice_mode_summary_model=None, codex_command="python", audio_transcription_backend="disabled"))
    here = TestClient(app, client=("127.0.0.1", 1))
    theme = here.get("/voice/radar").json()["temas"][0]
    assert theme["frecuencia"] == "todos los días" and theme["proxima"] and theme["integrando"] is None
    out = here.post("/voice/radar/fichas", json=pass_of("2026-12-23", "a", good("Zapier"), good("Impresora de tickets", acceso="alta", falta="Una cuenta"))).json()
    assert out["fichas"] == 1 and "Zapier" in out["repetidas"][0]
    job = here.get("/voice/budget").json()["sigue"][0]
    card = here.get("/voice/radar").json()["probando"][0]
    assert job["id"] == f"integra-integraciones-{card['id']}" and card["en_cola"] and card["falta"] == "Una cuenta"
    desk = routes._news_desk(app.dependency_overrides[routes.get_container]())
    assert desk.budget.quiet(job["id"]) and desk.budget.waits({"id": job["id"], "source": "radar", "title": "x", "project": "p", "delegation": None}) == ""
    desk.radar._get = lambda _u: b"si"
    end = {"estado": "adoptada", "resultado": "Imprime en la demo.", "enlace": "https://demo.dev", "falta": "Crear la cuenta gratis"}
    assert here.post(f"/voice/radar/fichas/{card['id']}", json=end).status_code == 422
    assert here.post(f"/voice/radar/fichas/{card['id']}", json=end | {"enlace_falta": "https://marca.dev/alta"}).status_code == 200
    made = here.get("/voice/radar").json()["adoptado"][0]
    assert (made["enlace"], made["falta"], made["enlace_falta"]) == ("https://demo.dev", "Crear la cuenta gratis", "https://marca.dev/alta")
    config.write_text(json.dumps({"activo": True, "radar": {"activo": True, "temas": []}}))
    assert here.get("/voice/radar").json()["temas"] == [] and "apagado" in desk.budget.waits({"id": job["id"], "source": "radar", "title": "x", "project": "p", "delegation": None})
