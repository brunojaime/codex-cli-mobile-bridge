"""La meta de la semana: el regulador de verdad durante siete días, con trabajos, máquinas y chats inventados.

Los costos y tiempos salen de lo medido en la cola real entre el 23 y el 31/12/2026 (docs/presupuesto.md): una idea gasta 0,22 en total entre la nube y la Mac; uno
del SDK, de 0,1 el corto a 0,34 el de varias pasadas (acá, 0,34: con los cortos hace falta el triple y la semana cierra más abajo, ver docs/presupuesto.md). Lo que se mira es cómo cierra la semana, que nunca pase de 99 y que los chats tengan siempre sus 10 puntos del día."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta

import pytest

from backend.app.application.services.voice_delegation_service import FINISHED, WORKING, is_quiet
from backend.app.budget.governor import DONE, READY, RUNNING, Governor
from backend.app.budget.plan import Reading
from backend.app.novelties.dates import ART
from backend.app.novelties.model import URGENT

START = datetime(2026, 12, 31, 2, 0, tzinfo=ART)
RESET = START + timedelta(days=7)
USD = 45.0                                         # Dólares de lista por punto, medido.
COST = {"equipo": (.34, 120), "correccion": (.05, 40), "motor": (.06, 50), "busqueda": (.05, 10), "idea": (.17, 40)}   # Puntos y minutos en una máquina.
CLOUD = (.05, 20)                                  # Lo que la nube programa de una idea, antes de que la Mac la termine.
STEP = timedelta(minutes=10)
AWAKE = range(9, 24)


class Machines:
    """Las ejecuciones: tres acá, dos en Batata y una en la Lenovo. Cada una gasta parejo mientras corre."""

    def __init__(self, world):
        self.world, self.placement, self.jobs = world, self, {}

    def board(self):
        return list(self.jobs.values())

    def label(self, host):
        return host.capitalize()

    def can_leave(self, _text):
        return True

    def elsewhere(self, _project, hosts):
        for host, room in (("batata", 2), ("lenovo", 1)):
            if host in hosts and host not in self.world.down and sum(j["runs_on"] == host and j["status"] == WORKING for j in self.jobs.values()) < room:
                return host, ""
        return None, "la Batata ya tiene lo que puede llevar" if not self.world.down else "la Batata no responde"

    def launch(self, _project, _brief, *, automatic, key, host=None, **_kw):
        source, id = self.world.source[key.split("-")[1]], "m" + key.split("-")[1]
        points, minutes = COST[source]
        self.jobs[id] = {"id": id, "source": source, "status": WORKING, "runs_on": host, "agent_session": f"claude-{id}", "summary": "", "points": points, "minutes": minutes, "done": 0}
        return type("Launched", (), {"delegation_id": id, "session_id": f"chat-{id}"})

    def stop_automatic(self, id):
        self.jobs[id]["status"] = "parada"
        self.world.stopped += 1
        return True

    def continue_automatic(self, id, _text):
        self.jobs[id]["status"] = WORKING

    def cut_by_restart(self, _id):
        return False


class Cloud:
    """La nube: cuatro ideas a la vez. Lo que gasta se sabe recién cuando vuelve, y la Mac las termina de a una."""

    apart = True

    def __init__(self, world):
        self.world, self.jobs = world, {}

    def takes(self, id):
        return self.world.source[id] == "idea" and (id not in self.jobs or self.jobs[id]["status"] != FINISHED)

    def full(self, id):
        return "Espera a que termine otra en la nube." if sum(j["status"] == WORKING for k, j in self.jobs.items() if k != id) >= 4 else ""

    def launch(self, item):
        self.jobs[item["id"]] = {"id": item["id"], "status": WORKING, "sessions": [], "summary": "", "points": CLOUD[0], "minutes": CLOUD[1], "done": 0, "agent_session": f"nube-{item['id']}"}
        return item["id"]

    def resume(self, id):
        self.jobs[id]["status"] = WORKING

    def stop(self, id):
        self.jobs[id]["status"], self.world.stopped = "parada", self.world.stopped + 1
        return True

    def board(self):
        return [j | {"here": j["status"] == FINISHED, "sessions": [j["agent_session"]] if j["status"] == FINISHED else []} for j in self.jobs.values()]

    def usage(self):
        return [[s, at, "m", usd] for (s, at), usd in self.world.usd.items() if s.startswith("nube-") and self.jobs[s[5:]]["status"] == FINISHED]

    def refresh(self):
        pass

    def returned(self, id):
        return "Ya está programada." if self.jobs.get(id, {}).get("status") == FINISHED else ""


class World:
    def __init__(self, tmp_path, *, chats=(5,) * 7, ideas=0, sdk=0):
        self.clock, self.used, self.usd, self.source, self.down, self.disk, self.blind, self.undated = START, 0.0, Counter(), {}, set(), 60.0, False, False
        self.chats, self.said, self.news, self.readings, self.stopped, self.order, self.reserve_ok = chats, None, [], [Reading(START - STEP, 76, START)], 0, [], True
        self.machines = Machines(self)
        self.config = {"activo": True, "presupuesto": {"activo": True, "simultaneas": 3, "equipos": ["lenovo", "batata"], "otras_maquinas": True, "viajan": ["equipo"]}}
        self.governor = Governor(path=tmp_path / "p.sqlite3", delegation=self.machines, config=lambda: self.config, now=lambda: self.clock, notify=self.news.append,
                                 last_chat=lambda _s: self.said, provider=lambda chat: chat.replace("chat", "claude"), usage=lambda: (self.readings, {"creditos": "off"}),
                                 local=lambda: [[s, at, "m", usd] for (s, at), usd in self.usd.items() if not s.startswith("nube-")], remote=lambda _h: [], restarting=lambda: None, free_gb=lambda: self.disk)
        self.cloud = self.governor.away = self.governor.runners["nube"] = Cloud(self)
        self.governor.waits = lambda i: "Espera la copia fija." if self.cloud.returned(i["id"]) and any(self.cloud.returned(x["id"]) for x in self.governor.items(RUNNING) if x["id"] != i["id"]) else ""
        self.n, self.stock = 0, {"equipo": sdk, "idea": ideas}

    def add(self, n, source, kind):
        for _ in range(n):
            self.n += 1
            self.source[f"t{self.n:03}"] = source
            self.governor.add(id=f"t{self.n:03}", title=f"Trabajo número {self.n}", why="Hace falta", evidence="Informe", done="Pruebas en verde", size="medio", source=source, kind=kind)

    def spend(self, who, points):
        self.used += points
        self.usd[(who, int(self.clock.timestamp()) // 600 * 600)] += points * USD

    def step(self):
        self.clock += STEP
        local, day = self.clock.astimezone(ART), min(6, (self.clock.astimezone(ART).date() - START.date()).days)
        if local.hour in AWAKE and local.date() < RESET.date():
            self.spend("bruno", self.chats[day] / (len(AWAKE) * 6))
            if local.minute < 10:
                self.said = self.clock
        for job in [*self.machines.jobs.values(), *self.cloud.jobs.values()]:
            if job["status"] == WORKING:
                self.spend(job["agent_session"], job["points"] * 10 / job["minutes"])
                job["done"] += 10
                if job["done"] >= job["minutes"]:
                    job |= {"status": FINISHED, "summary": "Quedó en dev."}
        if not self.blind:
            self.readings.append(Reading(self.clock, int(self.used + 1e-9), None if self.undated else RESET))
        waiting = Counter(i["source"] for i in self.governor.items(READY))
        for source, kind in (("equipo", "sirve"), ("idea", "")):  # Entran de a poco, como las deja la búsqueda.
            self.add(more := min(self.stock[source], max(0, 6 - waiting[source])), source, kind)
            self.stock[source] -= more
        for _ in range(4):  # En la realidad, una vuelta por minuto.
            before = {i["id"] for i in self.governor.items(RUNNING)}
            self.governor.tick()
            new = [i["source"] for i in self.governor.items(RUNNING) if i["id"] not in before]
            self.order += new
            if not new:
                break
        b = self.governor._budget
        if b.ok and self.clock < RESET - timedelta(hours=26):  # Siempre quedan los 10 de cada día que falta.
            self.reserve_ok &= 100 - self.used >= 10 * (b.days_left - 1) - .5

    def until(self, day, hour=0):
        end = min(RESET - STEP, START.replace(hour=0) + timedelta(days=day, hours=hour))
        while self.clock < end:
            self.step()
        return self

    def titles(self, topic):
        return [i["title"] for n in self.news for i in n["items"] if i["topic"] == f"presupuesto:{topic}"]


def closes_well(w):
    print(f"cierra en {w.used:.1f} % · {len(w.governor.items(DONE))} trabajos · {w.stopped} frenados")
    return 95 <= w.used and int(w.used) <= 99 and w.reserve_ok


@pytest.mark.parametrize("chats", [(5,) * 7, (1, 2, 1, 2, 1, 2, 1), (10,) * 7, (14, 12, 3, 0, 9, 2, 6)])
def test_a_normal_week_closes_between_95_and_99(tmp_path, chats):
    w = World(tmp_path, chats=chats, ideas=200, sdk=260).until(7, 2)  # Con chats de 1 o 2 puntos hacen falta más de 200 trabajos del SDK para llenar la semana.
    assert closes_well(w) and len(w.titles("noche")) == 7 and not w.titles("parado")


def test_a_week_that_is_late_recovers(tmp_path):
    w = World(tmp_path, ideas=200, sdk=160)
    w.config["presupuesto"]["activo"] = False
    w.until(3)
    w.config["presupuesto"]["activo"] = True
    w.until(3, 1)
    assert w.governor.behind and w.governor.view()["semana"]["sumando_trabajo"]
    assert closes_well(w.until(7, 2)) and any("mañana sumo trabajo" in t for t in w.titles("noche"))


def test_a_day_without_disk_goes_on_in_the_other_machines(tmp_path):
    w = World(tmp_path, ideas=200, sdk=160).until(2)
    done = len(w.governor.items(DONE))
    w.disk = 9
    w.until(3)
    assert len(w.governor.items(DONE)) > done + 10 and not w.titles("parado")  # Las otras dos siguieron.
    w.disk = 60
    assert closes_well(w.until(7, 2))


def test_nowhere_to_go_is_said_in_an_hour_with_its_cause_once(tmp_path):
    w = World(tmp_path, ideas=200, sdk=160).until(1, 10)
    w.disk, w.down = 9, {"batata", "lenovo"}
    w.until(1, 22)
    assert len(w.titles("parado")) == 1 and "9,0 GB libres" in w.titles("parado")[0]
    said = next(n["items"][0] for n in w.news if n["items"][0]["topic"] == "presupuesto:parado")
    assert said["level"] == URGENT and "no responde" in said["detail"]
    w.disk, w.down = 60, set()
    assert closes_well(w.until(7, 2))


def test_the_screen_without_a_date_does_not_stop_anything(tmp_path):
    """Lo que pasó el 31/12: desde el primer minuto de la semana, la pantalla no dice cuándo se renueva."""
    w = World(tmp_path, ideas=200, sdk=160)
    w.undated = True
    w.until(0, 23)
    assert len(w.governor.items(DONE)) > 10 and len(w.titles("calculo")) == 1 and not w.titles("parado") and w.governor.blocked() == ""
    assert closes_well(w.until(7, 2))


def test_without_any_reading_it_goes_on_calculating_and_then_says_it(tmp_path):
    w = World(tmp_path, ideas=200, sdk=160).until(2)
    w.blind = True
    done = len(w.governor.items(DONE))
    w.until(2, 5)
    assert len(w.governor.items(DONE)) > done + 4 and "no puedo leer el uso" in w.governor.view()["calculado"] and w.governor._budget.used >= int(w.used)
    w.until(2, 12)
    assert not w.governor.items(RUNNING) and len(w.titles("parado")) == 1 and "viejo" in w.titles("parado")[0]
    w.blind = False
    assert closes_well(w.until(7, 2))


def test_the_last_day_uses_what_is_left_before_the_last_hour(tmp_path):
    w = World(tmp_path, chats=(5, 5, 5, 5, 5, 5, 1), ideas=200, sdk=200).until(6, 23)
    assert w.used >= 90
    assert closes_well(w.until(7, 2))


def test_what_leaves_something_done_goes_before_ideas_and_searches(tmp_path):
    w = World(tmp_path, ideas=80)
    w.source["busca"] = "busqueda"
    w.governor.add(id="busca", title="Búsqueda abierta", why="Sobra cupo", evidence="x", done="Entregada", size="chico", source="busqueda", first=False)
    w.stock["equipo"] = 12
    w.source["falla"] = "correccion"
    w.governor.add(id="falla", title="Corregir el SDK", why="Falla", evidence="x", done="Corregida", size="chico", source="correccion")
    w.until(1)
    first = w.order.index("idea")
    assert w.order[0] == "correccion" and w.order[:first].count("equipo") >= 3 and "busqueda" not in w.order[:first]


def test_an_app_bruno_said_not_to_touch_waits(tmp_path):
    w = World(tmp_path)
    w.config["presupuesto"]["sin_tocar"] = ["Escampa"]
    w.source["e1"] = "motor"
    w.governor.add(id="e1", title="En Escampa, que no se hereden los datos", why="Falla", evidence="x", done="Corregida", size="chico", source="motor")
    w.until(0, 12)
    assert w.governor.items(READY)[0]["note"].endswith("Bruno pidió no tocarla.") and not w.titles("parado")
    w.config["presupuesto"]["sin_tocar"] = []
    w.until(0, 13)
    assert w.governor.state("e1") in (RUNNING, DONE)


def test_the_line_of_the_night(tmp_path):
    w = World(tmp_path, ideas=200, sdk=160).until(1)
    assert len(w.titles("noche")) == 1
    line = next(n["items"][0] for n in w.news if n["items"][0]["topic"] == "presupuesto:noche")
    assert line["title"].startswith("Cupo de Claude: ") and "se esperaba" in line["title"] and "Hoy quedó: Trabajo número" in line["title"] and "La semana anterior cerró en 76 %." in line["detail"]
    assert not is_quiet(datetime.fromisoformat("2026-12-31T21:30:00-03:00"))
