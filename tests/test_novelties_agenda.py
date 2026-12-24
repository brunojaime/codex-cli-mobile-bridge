"""El calendario «Nienfos pendientes» contra un Google simulado que guarda, se corta, rechaza y recuerda lo borrado."""
from __future__ import annotations

import json
import os
import re
from datetime import timedelta
from urllib.parse import parse_qs, unquote, urlparse

import pytest

from backend.app.novelties.agenda import FOOTER, NAME, PendingCalendar, events, known_names
from backend.app.novelties.memory import Memory
from tests.test_novelties_adapters import NOW

DAY = lambda n: (NOW + timedelta(days=n)).date().isoformat()  # noqa: E731
CLIENTS = {"Sureste Automotores": ["sureste"], "SEA": []}


class Google:
    """Sólo lo que deja `calendar.app.created`. Lo de afuera de los calendarios propios es 403."""

    def __init__(self):
        self.calendars, self.log, self.down, self.revoked, self.fail = {}, [], False, False, None

    def __call__(self, method, url, headers, body):
        if self.down:
            return 0, {}
        if "oauth2" in url:
            return (400, {}) if self.revoked else (200, {"access_token": "corta", "expires_in": 3600})
        assert headers["Authorization"] == "Bearer corta"
        at = urlparse(url)
        path, query = at.path.removeprefix("/calendar/v3"), parse_qs(at.query)
        self.log.append((method, path))
        if self.fail and self.fail[0](method, path):
            return self.fail[1], {}
        if (method, path) == ("POST", "/calendars"):
            id = f"cal{len(self.calendars)}@group.calendar.google.com"
            self.calendars[id] = {"summary": body["summary"], "events": {}}
            return 200, {"id": id}
        if found := re.fullmatch(r"/users/me/calendarList/([^/]+)", path):
            self.calendars[unquote(found[1])]["color"] = body["backgroundColor"]
            return 200, {}
        found = re.fullmatch(r"/calendars/([^/]+)/events(?:/([^/]+))?", path)
        id, event = unquote(found[1]), found[2]
        if id == "primary":
            return 403, {}
        if id not in self.calendars:
            return 404, {}
        rows = self.calendars[id]["events"]
        if method == "GET":
            key, value = query["privateExtendedProperty"][0].split("=")
            hits = [e for e in rows.values() if e["status"] != "cancelled" and e.get("extendedProperties", {}).get("private", {}).get(key) == value]
            start = int(query.get("pageToken", ["0"])[0])
            return 200, {"items": hits[start:start + 2]} | ({"nextPageToken": str(start + 2)} if len(hits) > start + 2 else {})
        assert query["sendUpdates"] == ["none"] and "attendees" not in (body or {})
        if method == "POST":
            assert re.fullmatch(r"[0-9a-v]{5,}", body["id"])
            if body["id"] in rows:
                return 409, {}
            rows[body["id"]] = dict(body)
        elif method == "PUT":
            rows[event] = {"id": event, **body}
        elif method == "DELETE":
            rows[event]["status"] = "cancelled"
        return 200, {}

    @property
    def shown(self):
        return sorted((e["start"]["date"], e["summary"]) for c in self.calendars.values() for e in c["events"].values() if e["status"] != "cancelled")


class World:
    def __init__(self, tmp_path, access=True):
        self.clock, self.google, self.told = [NOW], Google(), []
        self.config = {"activo": True, "calendario_pendientes": {"activo": True}, "duenos": {"clientes": CLIENTS}}
        self.memory = Memory(tmp_path / "m.sqlite3", now=lambda: self.clock[0])
        self.access, self.state = tmp_path / "acceso.json", tmp_path / "datos" / "calendario.json"
        if access:
            self.allow()
        self.start()

    def allow(self, token="largo"):
        self.access.write_text(json.dumps({"token": token, "client_id": "c", "client_secret": "s"}))
        os.chmod(self.access, 0o600)

    def start(self):
        self.agenda = PendingCalendar(memory=self.memory, state=self.state, config=lambda: self.config, notify=self.told.append,
                                      access=str(self.access), call=self.google, now=lambda: self.clock[0])

    def add(self, what, days=3, who="Bruno", to="Ana", **more):
        self.clock[0] += timedelta(seconds=1)
        return self.memory.commit(who=who, to=to, what=what, due=DAY(days) if days is not None else None, **more)["id"]

    def later(self, **more):
        self.clock[0] += timedelta(**more)
        return self.agenda.tick()


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_a_dated_commitment_appears_moves_is_checked_off_and_leaves_without_duplicates(world):
    id = world.add("Pasar el dominio de Amazon a Cloudflare: vence en septiembre", 5)
    world.add("Averiguar la validez de la firma", None)  # Sin fecha: no se inventa.
    assert world.agenda.tick() == {"creados": 1, "cambiados": 0, "borrados": 0}
    assert world.google.shown == [(DAY(5), "Pasar el dominio de Amazon a Cloudflare")]
    calendar = next(iter(world.google.calendars.values()))
    assert calendar["summary"] == NAME and calendar["color"]
    event = calendar["events"][f"np{id}"]
    assert event["reminders"] == {"useDefault": False, "overrides": []} and "vence en septiembre" in event["description"] and FOOTER in event["description"]
    assert event["end"]["date"] == DAY(6) and event["transparency"] == "transparent"

    world.memory.correct(id, due=DAY(9))
    assert world.later(seconds=20) == {"creados": 0, "cambiados": 1, "borrados": 0} and world.google.shown[0][0] == DAY(9)
    world.memory.fulfil(id)
    world.later(seconds=20)
    assert world.google.shown == [(DAY(9), "✓ Pasar el dominio de Amazon a Cloudflare")] and calendar["events"][f"np{id}"]["colorId"] == "8"
    world.memory.reopen(id)
    world.later(seconds=20)
    assert world.google.shown == [(DAY(9), "Pasar el dominio de Amazon a Cloudflare")] and "colorId" not in calendar["events"][f"np{id}"]
    world.memory.forget_commitment(id)
    assert world.later(seconds=20)["borrados"] == 1 and world.google.shown == []
    world.memory.reopen(id)  # Google no deja repetir un identificador borrado: se vuelve a poner el mismo.
    world.later(seconds=20)
    assert len(world.google.shown) == 1 and len(calendar["events"]) == 1 and len(world.google.calendars) == 1
    world.memory.correct(id, due=None)  # Se quedó sin fecha.
    world.later(seconds=20)
    assert world.google.shown == []


def test_the_same_matter_on_the_same_day_is_one_event(world):
    world.memory.commit(who="Mati", to="Nienfos", what="compartir en el grupo el Instagram y el mail")  # Mati sólo figura en algo sin fecha.
    one = world.add("Retomar Sureste: avisarle en qué quedó producción y qué falta de Mati (horarios y vendedores)", 6, who="Ingeniera", to="Bruno")
    two = world.add("Darle el mensaje listo para que se lo mande a Mati desde su WhatsApp", 6, who="Encargado", to="Bruno")
    world.add("Revisar el presupuesto del mes con Mariano", 6)
    world.add("Pagar la segunda cuota de la fase 1", 6, who="SEA (L.)", to="Nienfos")
    world.agenda.tick()
    assert [s for _d, s in world.google.shown] == ["Mati: Retomar Sureste (y 1 más)", "Revisar el presupuesto del mes con Mariano", "SEA (L.): Pagar la segunda cuota de la fase 1"]
    text = next(iter(world.google.calendars.values()))["events"][f"np{one}"]["description"]
    assert "avisarle en qué quedó" in text and "desde su WhatsApp" in text
    world.memory.fulfil(one)
    world.later(seconds=20)
    assert (DAY(6), "Darle el mensaje listo para que se lo mande a Mati desde su WhatsApp") in world.google.shown
    world.memory.correct(two, due=DAY(8))  # Uno solo se corre: se separan.
    world.later(seconds=20)
    assert [d for d, s in world.google.shown if "Mati" in s or "Sureste" in s] == [DAY(6), DAY(8)]


def test_titles_read_well_in_brunos_calendar(world):
    a = world.add("Avisarle que toca pasar nienfos.com de Amazon a Cloudflare: vence 30/09/2027", 6, who="Ingeniera", to="Bruno", step="Mirar la ejecución 828db4b5dfb4 y pagar")
    b = world.add("avisarle si tiene que entrar a Mercado Libre", 7, who="encargado", to="Bruno")
    out = events(world.memory.dated(), {})
    assert out[f"np{a}"]["summary"] == "Pasar nienfos.com de Amazon a Cloudflare" and "Mirar la ejecución y pagar" in out[f"np{a}"]["description"]
    assert out[f"np{b}"]["summary"] == "Encargado: Avisarle si tiene que entrar a Mercado Libre"


def test_names_need_a_capital_and_what_they_owe_us_is_apart(world):
    names = known_names(world.memory, CLIENTS)
    assert "sea" in names and "sureste" in names and "nienfos" not in names
    a = world.add("Mandar lo que sea necesario para el curso")
    world.add("Mandar a SEA el presupuesto por escrito")
    world.add("Pasar a Nienfos el logo de SEA", who="SEA", to="Nienfos")
    out = events(world.memory.dated(), names)
    assert len(out) == 3 and out[f"np{a}"]["summary"].startswith("Mandar lo que sea")


def test_a_google_outage_never_touches_the_memory_and_heals_alone(world):
    world.agenda.tick()
    id = world.add("Mandar el presupuesto de la web")
    world.google.down = True
    before = world.memory.commitments()
    assert world.later(seconds=20) == {"error": "sin_conexion"} and world.memory.commitments() == before
    world.memory.correct(id, due=DAY(7))  # La memoria sigue andando durante el corte.
    calls = len(world.google.log)
    assert world.later(seconds=20) is None  # Espera antes de insistir.
    assert world.agenda.status()["estado"] == "falla" and not world.told[1:]
    for _ in range(20):
        world.later(minutes=31)
    assert len(world.google.log) == calls and [n["open"] != [] for n in world.told[1:]] == [True]  # Seis horas después, una línea y una sola vez.
    world.google.down = False
    assert world.later(minutes=31)["creados"] == 1
    assert world.google.shown == [(DAY(7), "Mandar el presupuesto de la web")] and world.told[-1]["open"] == []


def test_a_cut_halfway_is_completed_without_repeating(world):
    for n in ("uno", "dos", "tres"):
        world.add(f"Entregar el informe {n}", 4, to="")
    posts = []
    world.google.fail = (lambda m, p: m == "POST" and p.endswith("/events") and (posts.append(p) or len(posts) == 2), 503)
    assert world.agenda.tick() == {"error": "sin_conexion"} and len(world.google.shown) == 1
    world.google.fail = None
    assert world.later(minutes=2)["creados"] == 2 and len(world.google.shown) == 3  # Más de una página de eventos.
    world.start()  # El Bridge se reinicia.
    assert world.agenda.tick() == {"creados": 0, "cambiados": 0, "borrados": 0} and len(world.google.calendars) == 1


def test_it_repairs_its_own_events_and_leaves_the_others_alone(world):
    id = world.add("Mandar el presupuesto de la web")
    world.agenda.tick()
    rows = next(iter(world.google.calendars.values()))["events"]
    rows[f"np{id}"]["summary"] = "otra cosa"
    rows["amano"] = {"id": "amano", "summary": "Lo puso Bruno", "status": "confirmed", "start": {"date": DAY(1)}}
    assert world.later(minutes=1) is None  # Sin cambios no le pregunta a Google a cada rato.
    assert world.later(minutes=31)["cambiados"] == 1
    world.memory.forget_commitment(id)
    world.later(seconds=20)
    assert world.google.shown == [(DAY(1), "Lo puso Bruno")]
    assert not [p for _m, p in world.google.log if "primary" in p]


def test_the_calendar_is_never_created_twice(world):
    world.google.fail = (lambda m, p: p == "/calendars", 503)  # No se sabe si llegó a crearse.
    assert world.agenda.tick() == {"error": "sin_conexion"}
    world.google.fail = None
    assert world.later(minutes=2) == {"error": "creacion_dudosa"} and not world.google.calendars and world.told[-1]["open"]
    world.state.write_text("{}")
    world.google.fail = (lambda m, p: p == "/calendars", 403)  # Un no claro sí se reintenta.
    assert world.later(minutes=10) == {"error": "google"}
    world.google.fail = None
    assert "creados" in world.later(minutes=10) and len(world.google.calendars) == 1
    world.state.write_text("roto")
    assert world.later(minutes=31) == {"error": "creacion_dudosa"} and len(world.google.calendars) == 1


def test_a_calendar_bruno_deleted_is_not_put_back(world):
    world.add("Mandar el presupuesto de la web")
    world.agenda.tick()
    world.google.calendars.clear()
    assert world.later(minutes=31) == {"error": "calendario_borrado"} and not world.google.calendars
    assert "borraste" in world.told[-1]["open"][0]["title"]


def test_a_refused_color_does_not_stop_the_rest(world):
    world.add("Mandar el presupuesto de la web")
    world.google.fail = (lambda m, p: "calendarList" in p, 401)
    assert world.agenda.tick()["creados"] == 1 and world.agenda.status()["estado"] == "funciona"
    calls = len(world.google.log)
    world.later(minutes=31)
    assert not [p for _m, p in world.google.log[calls:] if "calendarList" in p]  # No insiste.


def test_waits_for_the_permission_and_starts_alone(tmp_path):
    world = World(tmp_path, access=False)
    world.add("Mandar el presupuesto de la web")
    assert world.agenda.tick() == {"error": "sin_acceso"} and world.agenda.status()["estado"] == "falta_permiso"
    world.later(days=1)
    assert not world.google.log and not world.told  # Falta que Bruno lo dé: no es una falla para contar.
    world.allow()
    assert world.later(seconds=20)["creados"] == 1  # Apenas lo da, sin esperar el próximo reintento.
    world.google.revoked = True
    assert world.later(minutes=70) == {"error": "acceso_rechazado"} and len(world.told[-1]["open"]) == 1
    world.google.revoked = False
    world.allow("otro")
    assert world.later(seconds=20) and world.told[-1]["open"] == []


@pytest.mark.parametrize("config", [{"activo": True}, {"activo": False, "calendario_pendientes": {"activo": True}},
                                    {"activo": True, "calendario_pendientes": {"activo": False}},
                                    {"activo": True, "compromisos": False, "calendario_pendientes": {"activo": True}}])
def test_off_it_does_nothing(world, config):
    world.add("Mandar el presupuesto de la web")
    world.config = config
    assert world.agenda.tick() is None and not world.google.log and not world.agenda.status()["activo"]


def test_a_broken_list_is_not_an_empty_calendar(world, monkeypatch):
    world.add("Mandar el presupuesto de la web")
    world.agenda.tick()
    real = world.google.__call__
    world.agenda._call = lambda m, u, h, b: (200, {}) if m == "GET" else real(m, u, h, b)
    assert world.later(minutes=31) == {"error": "google"} and len(world.google.shown) == 1


def test_the_line_reaches_the_inbox_and_the_roles_know(tmp_path):
    from tests.test_novelties_desk import Team
    team = Team(tmp_path)
    assert "Nienfos pendientes" not in team.desk.rules("http://x", "ingeniera")
    google = Google()
    google.revoked = True
    access = tmp_path / "a.json"
    access.write_text(json.dumps({"token": "t"}))
    os.chmod(access, 0o600)
    team.desk.agenda = agenda = PendingCalendar(memory=team.desk.memory, state=tmp_path / "c.json", access=str(access), call=google, notify=team.desk.inbox.receive,
                                                config=lambda: {"activo": True, "calendario_pendientes": {"activo": True}}, now=lambda: team.clock[0])
    assert "Nienfos pendientes" in team.desk.rules("http://x", "ingeniera")
    agenda.tick()
    assert [r for r in team.desk.inbox.agenda() if "no se está actualizando" in r["title"]] and not team.pushed
    google.revoked = False
    team.clock[0] += timedelta(minutes=2)
    agenda.tick()
    assert not [r for r in team.desk.inbox.agenda() if "no se está actualizando" in r["title"]]


def test_the_api_says_if_it_is_up_to_date(tmp_path, monkeypatch):
    from tests.test_novelties_memory import door
    _app, here = door(tmp_path, monkeypatch)
    answer = here.get("/voice/commitments/calendario")
    assert answer.status_code == 200 and answer.json()["nombre"] == NAME and answer.json()["activo"] is False
