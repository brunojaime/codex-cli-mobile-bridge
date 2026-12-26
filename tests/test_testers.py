from __future__ import annotations

import json
import stat
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api import tester_routes
from backend.app.api.routes import only_bruno
from backend.app.application.services.role_connectors import ConnectorError
from backend.app.testers import book as b
from backend.app.testers import run
from backend.app.testers.phone import BadPhone, normalize, pretty
from backend.app.testers.whatsapp import hint

PELOTEO, NOON = "com.nienfos.peloteo", datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
OWNER = "5491100000001"


@pytest.mark.parametrize("raw", ["11 0000-0002", "011 15 0000-0002", "+54 9 11 0000 0002", "5491100000002", "54 11 0000 0002", "0054 9 11 00000002", "9 11 0000 0002", "(011) 15-0000-0002"])
def test_phone_forms_are_one(raw):
    assert normalize(raw) == "5491100000002"


@pytest.mark.parametrize("raw,want", [("0280 15 400-0002", "5492804000002"), ("280 4000002", "5492804000002"), ("02920 15 400002", "5492920400002"), ("+598 99 000 002", "59899000002")])
def test_phone_other_places(raw, want):
    assert normalize(raw) == want


@pytest.mark.parametrize("raw", ["", "15 0000 0002", "0000", "hola", "11 0000 00023 4", "4567890123"])
def test_phone_refused(raw):
    with pytest.raises(BadPhone):
        normalize(raw)


def test_phone_pretty():
    assert pretty("5491100000002") == "11 0000-0002" and pretty("5492804000002") == "280 400-0002"


def test_hint_does_not_give_the_address():
    assert hint("carolina.perez@ejemplo.com") == "ca•••@ejemplo.com" and hint(None) == ""


class Clock:
    def __init__(self):
        self.at = NOON

    def __call__(self):
        return self.at

    def pass_(self, **kw):
        self.at += timedelta(**kw)


class Account:
    """La cuenta de Batata, con sus reglas: modo, una vez por id y persona."""

    def __init__(self):
        self.sent, self.seen, self.current, self.answers, self.down = [], {}, "bruno", {}, False

    def status(self, ids=()):
        if self.down:
            raise ConnectorError("sin_conexion", "no contesta")
        return {"connected": True, "mode": self.current, "owner": OWNER, "sent": {i: self.seen[i] for i in ids if i in self.seen}}

    def mode(self, mode):
        self.current = mode

    def send(self, row):
        if self.down:
            raise ConnectorError("sin_conexion", "no contesta")
        if row["phone"] != OWNER and self.current != "todos":
            return {"error": "only_bruno"}
        if row["id"] in self.seen and not row["retry"]:
            return self.seen[row["id"]]
        self.sent.append((row["package"], row["phone"], row["id"]))
        self.seen[row["id"]] = {"status": self.answers.get(row["phone"], "enviado"), "at": NOON.isoformat()}
        return self.seen[row["id"]]


class World:
    def __init__(self, tmp_path):
        self.dir, self.now, self.wa, self.play, self.told, self.reads = tmp_path, Clock(), Account(), {}, [], 0
        self.list = tmp_path / "lista.env"
        self.list.write_text("OTRA=1\nNIENFOS_TESTERS=bruno@test.com, ana@test.com beto@test.com\n")
        registry = {"peloteo": {"android": {"id": PELOTEO}, "stores": {"play": {"name": "Peloteo"}}}, "polo": {"android": {"id": "com.nienfos.polobarber"}},
                    "rd": {"android": {"id": "com.nienfos.rd.dev"}}, "sea": {"android": {"id": "com.nienfos.sea"}}}
        (tmp_path / "apps.json").write_text(json.dumps(registry))
        self.settings = {"lista": str(self.list), "datos": str(tmp_path / "priv/testers.sqlite3"), "registro": str(tmp_path / "apps.json"), "correo_bruno": "bruno@test.com"}
        self.start()

    def start(self):
        self.book = run.open_book(self.settings, self.now)
        self.looker = run.Looker(self.book, lambda: self.settings, lambda: self.read, now=self.now)
        self.courier = run.Courier(self.book, self.wa, self.told.append, now=self.now, pause=lambda: 60)

    def read(self, package, track):
        self.reads += 1
        value = self.play.get(package)
        if isinstance(value, Exception):
            raise value
        return value if track == "alpha" else None

    def turn(self, times=1, **step):
        for _ in range(times):
            self.now.pass_(**(step or {"minutes": 16}))
            self.looker.tick()
            self.courier.tick()

    def publish(self, package=PELOTEO, state="publicada"):
        self.play[package] = [{"estado": state}]


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "load_config", lambda: {"tiendas": {"google": ["com.nienfos.polobarber", "com.nienfos.rd", "com.nienfos.sea", "com.nienfos.gestion"]}})
    return World(tmp_path)


def phones(world):
    return [p for _, p, _ in world.wa.sent]


def everyone(world):
    world.book.bring()
    ids = {t["email"]: t["id"] for t in world.book.view()["testers"]}
    world.book.edit(ids["ana@test.com"], {"name": "Ana", "phone": "11 0000-0002"})
    world.book.edit(ids["beto@test.com"], {"name": "Beto", "phone": "11 0000-0003"})
    return ids


def test_peloteo_published_reaches_only_bruno_once(world):
    everyone(world)
    for package in b.BEFORE:
        world.publish(package)
    world.turn(2)
    world.publish()
    world.turn(3)
    assert world.wa.sent == []  # Recién publicada: el enlace puede no andar todavía.
    world.turn(20)
    assert [(p, n) for p, n, _ in world.wa.sent] == [(PELOTEO, OWNER)]
    world.publish(state="en revisión")  # Versión nueva.
    world.turn(4)
    world.publish()
    world.start()  # Reinicio.
    world.turn(20)
    assert len(world.wa.sent) == 1
    assert [t["title"] for t in world.told] == ["Te llegó el aviso de Peloteo: mirá si está bien"]


@pytest.mark.parametrize("state", ["borrador", "sin enviar a revisión", "en revisión", "aprobada, falta publicarla", "RECHAZADA"])
def test_uploaded_or_in_review_is_not_published(world, state):
    world.publish(state=state)
    world.turn(30)
    assert world.wa.sent == [] and world.book.waiting()[1]["play"] == state


def test_unpublished_before_settling_starts_over(world):
    world.turn(1)
    world.publish()
    world.turn(4)
    world.publish(state="en revisión")
    world.turn(2)
    world.publish()
    world.turn(4)
    assert world.wa.sent == []


def test_what_was_already_there_the_first_time_is_not_new(world):
    world.publish("com.nienfos.gestion")
    world.turn(20)
    assert world.wa.sent == [] and {a["package"]: a["state"] for a in world.book.view()["apps"]}["com.nienfos.gestion"] == "anterior"


def test_dev_versions_are_not_watched(world):
    assert set(run.known_apps(world.settings)) == {PELOTEO, "com.nienfos.polobarber", "com.nienfos.rd", "com.nienfos.sea", "com.nienfos.gestion"}
    world.settings["apps"] = {"com.nienfos.dev": {}, "com.nienfos.orilla.qa": {}, "com.nienfos.orilla": {"canales": ["cerrada-orilla"]}}
    assert "com.nienfos.orilla" in run.known_apps(world.settings) and "com.nienfos.dev" not in run.known_apps(world.settings)


def test_a_named_closed_track_is_seen(world):
    world.settings["apps"] = {PELOTEO: {"canales": ["alpha", "cerrada-peloteo"]}}
    world.read = lambda package, track: [{"estado": "publicada"}] if track == "cerrada-peloteo" and package == PELOTEO else []
    world.turn(20)
    assert phones(world) == [OWNER]


def test_everyone_mode_goes_one_by_one_with_pauses(world):
    everyone(world)
    world.wa.mode("todos"), world.book.set_mode("todos")
    world.turn(1)
    world.publish()
    world.turn(9)
    assert world.wa.sent == [] or phones(world) == [OWNER]
    before = len(world.wa.sent)
    world.turn(1, seconds=5)
    world.turn(1, seconds=5)
    assert len(world.wa.sent) - before <= 1
    world.turn(10, seconds=61)
    assert sorted(phones(world)) == [OWNER, "5491100000002", "5491100000003"] and phones(world)[0] == OWNER


def test_after_validating_the_rest_is_sent_only_when_bruno_asks(world):
    ids = everyone(world)
    world.turn(1), world.publish(), world.turn(12)
    with pytest.raises(b.Refused):
        world.book.send_missing(PELOTEO)  # Sólo Bruno.
    world.wa.mode("todos"), world.book.set_mode("todos")
    world.turn(10)
    assert phones(world) == [OWNER]
    assert world.book.send_missing(PELOTEO, [ids["ana@test.com"]]) == 1
    world.turn(3)
    assert phones(world) == [OWNER, "5491100000002"]
    with pytest.raises(b.Refused):
        world.book.send_missing("com.nienfos.polobarber")


def test_going_back_to_only_bruno_holds_the_queue(world):
    everyone(world)
    world.wa.mode("todos"), world.book.set_mode("todos")
    world.turn(1), world.publish(), world.looker._next
    for _ in range(9):
        world.now.pass_(minutes=16), world.looker.tick()
    world.book.set_mode("bruno")
    world.turn(10)
    assert phones(world) == [OWNER] and world.wa.current == "bruno"


def test_nobody_is_written_at_night_unless_bruno_asks(world):
    world.turn(1), world.publish()
    world.now.at = datetime(2026, 12, 29, 1, 0, tzinfo=timezone.utc)  # 22:00 en Argentina.
    world.turn(20)
    assert world.wa.sent == []
    world.now.at = datetime(2026, 12, 29, 12, 5, tzinfo=timezone.utc)
    world.turn(2)
    assert phones(world) == [OWNER]


def test_removed_and_added_again_is_the_same_person(world):
    ids = everyone(world)
    world.wa.mode("todos"), world.book.set_mode("todos")
    world.turn(1), world.publish(), world.turn(20)
    world.book.remove(ids["ana@test.com"])
    assert world.book.bring() == 0 and len(world.book.view()["testers"]) == 2
    world.book.add({"name": "Ana", "email": "ana@test.com", "phone": "1100000002"})
    view = next(a for a in world.book.view()["apps"] if a["package"] == PELOTEO)
    assert view["missing"] == [] and len(world.wa.sent) == 3


def test_who_cannot_receive_says_why(world):
    ids = everyone(world)
    world.wa.mode("todos"), world.book.set_mode("todos")
    world.book.edit(ids["beto@test.com"], {"paused": True})
    world.book.add({"name": "Caro", "email": "caro@test.com", "phone": "11 0000 0004"})
    world.turn(1), world.publish(), world.turn(20)
    assert sorted(phones(world)) == [OWNER, "5491100000002"]
    view = next(a for a in world.book.view()["apps"] if a["package"] == PELOTEO)
    assert {m["name"]: m["why"] for m in view["missing"]} == {"Beto": "pausado", "Caro": "falta_google"}
    assert next(t for t in world.book.view()["testers"] if t["name"] == "Caro")["in_google"] is False


def test_down_account_waits_and_does_not_repeat(world):
    world.turn(1), world.publish(), world.turn(6)
    world.wa.down = True
    world.turn(20)
    assert world.wa.sent == [] and any("esperando" in t["title"] for t in world.told)
    world.wa.down = False
    world.turn(4)
    assert phones(world) == [OWNER]


def test_restart_in_the_middle_does_not_repeat(world):
    world.turn(1), world.publish()
    for _ in range(9):
        world.now.pass_(minutes=16), world.looker.tick()
    row = world.book.take(automatic=True)
    world.wa.send(row)  # Salió, y la Mac se apagó antes de anotarlo.
    world.start()
    world.turn(3)
    assert len(world.wa.sent) == 1
    assert next(a for a in world.book.view()["apps"] if a["package"] == PELOTEO)["deliveries"][0]["status"] == "enviado"


def test_unsure_and_failed_are_told_and_retried_with_the_same_id(world):
    everyone(world)
    world.wa.mode("todos"), world.book.set_mode("todos")
    world.wa.answers = {"5491100000002": "incierto", "5491100000003": "fallido"}
    world.turn(1), world.publish(), world.turn(20)
    assert len(world.wa.sent) == 3  # Nada se reintenta solo.
    titles = [t["title"] for t in world.told]
    assert "No sé si le llegó el aviso de Peloteo a Ana" in titles and "No pude avisarle a Beto de Peloteo" in titles
    rows = {d["name"]: d["id"] for a in world.book.view()["apps"] for d in a["deliveries"]}
    world.wa.answers = {}
    world.book.retry(rows["Ana"]), world.book.retry(rows["Beto"])
    world.turn(4)
    assert [i for _, p, i in world.wa.sent if p == "5491100000002"] == [rows["Ana"]] * 2
    assert {d["status"] for a in world.book.view()["apps"] for d in a["deliveries"]} == {"enviado"}
    with pytest.raises(b.Refused):
        world.book.retry(rows["Ana"])


def test_a_late_confirmation_settles_it(world):
    world.wa.answers = {OWNER: "incierto"}
    world.turn(1), world.publish(), world.turn(9)
    world.wa.seen[world.wa.sent[0][2]]["status"] = "entregado"
    world.turn(1)
    assert next(a for a in world.book.view()["apps"] if a["package"] == PELOTEO)["deliveries"][0]["status"] == "entregado"


def test_waits_for_brunos_number(world):
    world.wa.down = True
    world.turn(1), world.publish(), world.turn(12)
    assert world.book.waiting()
    world.wa.down = False
    world.turn(3)
    assert phones(world) == [OWNER]


def test_google_down_for_hours_is_told_once(world):
    world.play[PELOTEO] = ConnectorError("sin_conexion", "No responde.")
    world.turn(40)
    assert [t["title"] for t in world.told] == ["No puedo ver si salieron apps nuevas en Google Play"] and world.book.view()["problem"]
    world.play.pop(PELOTEO)
    world.turn(1)
    assert world.book.view()["problem"] is None


def test_the_quota_slows_it_down(world):
    world.play[PELOTEO] = ConnectorError("rate_limited", "Pidió esperar.")
    world.turn(4)
    assert world.reads <= 4


def test_validation_and_private_file(world):
    ids = everyone(world)
    for body, why in [({"name": "X", "email": "x", "phone": "1100000009"}, "correo"), ({"name": "X", "email": "ana@test.com", "phone": "1100000009"}, "ya está"),
                      ({"name": "X", "email": "x@test.com", "phone": "011 15 0000 0002"}, "ya es de Ana"), ({"name": "X", "email": "x@test.com"}, "Falta el celular"),
                      ({"email": "x@test.com", "phone": "1100000009"}, "Falta el nombre")]:
        with pytest.raises(b.Refused, match=why):
            world.book.add(body)
    with pytest.raises(b.Refused):
        world.book.remove("bruno")
    with pytest.raises(b.Refused):
        world.book.edit("bruno", {"phone": "1100000009"})
    with pytest.raises(KeyError):
        world.book.edit("nadie", {"name": "x"})
    assert ids and stat.S_IMODE((world.dir / "priv/testers.sqlite3").stat().st_mode) == 0o600


@pytest.fixture
def client(world, monkeypatch, tmp_path):
    (tmp_path / "testers.json").write_text(json.dumps(world.settings))
    monkeypatch.setattr(run, "CONFIG", tmp_path / "testers.json")
    monkeypatch.setattr(tester_routes, "WhatsApp", lambda _settings: world.wa)
    monkeypatch.setattr(tester_routes, "_books", {})
    app = FastAPI()
    app.include_router(tester_routes.router)
    app.dependency_overrides[only_bruno] = lambda: None
    return TestClient(app)


def test_screen_add_edit_remove(client):
    made = client.post("/testers", json={"name": "Caro", "email": "Caro@Test.com", "phone": "011 15 0000 0004"}).json()
    caro = next(t for t in made["testers"] if t["name"] == "Caro")
    assert caro["phone"] == "11 0000-0004" and caro["in_google"] is False and made["mode"] == "bruno"
    assert client.patch(f"/testers/{caro['id']}", json={"phone": "hola"}).status_code == 422
    assert client.patch(f"/testers/{caro['id']}", json={"paused": True}).status_code == 200
    assert all(t["name"] != "Caro" for t in client.delete(f"/testers/{caro['id']}").json()["testers"])
    assert client.delete(f"/testers/{caro['id']}").status_code == 404


def test_only_brunos_phone_opens_everyone_mode(client, world, monkeypatch):
    assert client.post("/testers/mode", json={"mode": "todos"}).status_code == 403
    assert client.post(f"/testers/apps/{PELOTEO}/send", json={}).status_code == 403
    assert client.post("/testers/deliveries/x/retry").status_code == 403
    assert world.wa.current == "bruno"
    monkeypatch.setattr(tester_routes, "from_owner_phone", lambda *_: True)
    assert client.post("/testers/mode", json={"mode": "todos"}).json()["mode"] == "todos" and world.wa.current == "todos"
    assert client.post("/testers/mode", json={"mode": "bruno"}).json()["mode"] == "bruno" and world.wa.current == "bruno"


def test_agents_do_not_get_in(client):
    from fastapi import HTTPException

    def no():
        raise HTTPException(status_code=403)
    client.app.dependency_overrides[only_bruno] = no
    assert client.get("/testers").status_code == 403 and client.post("/testers", json={}).status_code == 403


def test_other_machines_do_not_have_it(client, monkeypatch, tmp_path):
    monkeypatch.setattr(run, "CONFIG", tmp_path / "no.json")
    assert client.get("/testers").status_code == 404
