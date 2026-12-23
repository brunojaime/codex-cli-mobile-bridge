"""El regulador de cupo: las cuentas de Bruno en semanas simuladas, y la cola con el equipo de verdad y consumo inventado."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from backend.app.application.services.voice_delegation_service import ANSWER_WITHIN, ANSWER_WITHIN_AUTOMATIC, FINISHED, STOPPED, WORKING
from backend.app.budget import ledger
from backend.app.budget.governor import DONE, OUT, PAUSED, READY, RUNNING, STUCK, Governor
from backend.app.budget.plan import Reading, Spend, compute, edges, steady
from backend.app.novelties.dates import ART
from tests.test_voice_delegation import _setup

RESET = datetime(2026, 12, 24, 2, 0, tzinfo=ART)
WEEK = RESET - timedelta(days=7)


def day(n: int, hour: float = 12) -> datetime:
    return edges(RESET)[n - 1].replace(hour=0) + timedelta(hours=hour)


def week(*days: tuple[float, float], until: datetime, reset=RESET):
    """Cada día gasta (chats, automático) entre las 9 y las 11. Lecturas cada media hora, con el entero que muestra la pantalla."""
    spends, readings = [], []
    for n, (chats, auto) in enumerate(days, 1):
        for hour, usd, automatic in ((9, chats, False), (10, auto, True)):
            spends.append(Spend(day(n, hour), usd, automatic, "auto" if automatic else "chat"))
    at = reset - timedelta(days=7)
    while at <= until:
        readings.append(Reading(at, int(sum(s.usd for s in spends if s.at <= at) + 1e-9), reset))
        at += timedelta(minutes=30)
    readings.append(Reading(until, int(sum(s.usd for s in spends if s.at <= until) + 1e-9), reset))
    return readings, [s for s in spends if s.at <= until]


# -- las cuentas -----------------------------------------------------------------

def test_the_example_bruno_gave():
    first = compute(*week(until=day(1, 8)), day(1, 8))
    assert (first.day, first.days_left, first.chats_left) == (1, 7, 10) and first.auto_left == pytest.approx(4.29, abs=.01)
    second = compute(*week((7, 100 / 7 - 10), until=day(2, 8)), day(2, 8))
    # Los chats vuelven a 10 y los 3 que sobraron pasan a lo automático (el porcentaje es entero: 11 en vez de 11,29).
    assert second.chats_left == 10 and second.auto_left == pytest.approx(7.29, abs=.5)


def test_today_as_bruno_read_it():
    """23/12: 70% a la medianoche, 73% a las 8:38, todo de chats: 7 para chats y 20 para lo automático."""
    now = datetime(2026, 12, 23, 8, 38, tzinfo=ART)
    readings = [Reading(datetime(2026, 12, 22, 23, 58, tzinfo=ART), 70, RESET), Reading(now, 73, RESET)]
    b = compute(readings, [Spend(now - timedelta(hours=7), 90, False)], now)
    assert (b.days_left, b.chats_used, b.chats_left, b.auto_today, b.auto_left) == (1, 3, 7, 20, 20)


def test_unused_automatic_also_carries_over():
    b = compute(*week((10, 0), (10, 0), until=day(3, 8)), day(3, 8))
    assert b.auto_left == pytest.approx(3 * 4.29, abs=.1) and b.chats_left == 10


def test_chats_over_ten_come_out_of_automatic_never_from_the_next_ten():
    b = compute(*week((18, 0), until=day(2, 8)), day(2, 8))
    assert b.chats_left == 10 and b.auto_left == pytest.approx(.57, abs=.01)
    worse = compute(*week((30, 0), until=day(2, 8)), day(2, 8))
    assert worse.chats_left == 10 and worse.auto_today == worse.auto_left == 0


@pytest.mark.parametrize("chats", [[10] * 7, [7, 3, 0, 12, 5, 9, 2], [0] * 7, [25, 20, 1, 1, 1, 1, 1]])
def test_every_simulated_week_ends_close_to_full_and_bruno_always_had_his_ten(chats):
    done: list[tuple[float, float]] = []
    for n in range(1, 8):
        start = compute(*week(*done, until=day(n, 8)), day(n, 8))
        if sum(chats[:n]) <= 65:
            assert start.free - 10 * start.days_left >= -.01 and start.chats_left == 10
        spent = compute(*week(*done, (chats[n - 1], 0), until=day(n, 9.5)), day(n, 9.5))
        done.append((chats[n - 1], max(0.0, int(spent.auto_left))))
    end = RESET - timedelta(minutes=10)
    last = compute(*week(*done, until=end), end, last_chat=RESET - timedelta(hours=9))
    total = sum(map(sum, done))
    assert total + last.auto_left >= 98 and total <= 100.01


def test_the_last_day_releases_what_chats_did_not_use_unless_bruno_is_chatting():
    data = lambda now: ([Reading(day(7, 0) - timedelta(minutes=5), 80, RESET), Reading(now, 82, RESET)], [Spend(day(7, 9), 2, False)])  # noqa: E731
    evening = RESET - timedelta(hours=6)
    assert compute(*data(evening), evening).released == 0
    late = RESET - timedelta(hours=1)
    free = compute(*data(late), late, last_chat=late - timedelta(hours=3))
    assert free.released > 5 and free.chats_left >= 1 and free.auto_left == pytest.approx(18 - free.chats_left)
    back = compute(*data(late), late, last_chat=late - timedelta(minutes=3))
    assert back.released == 0 and back.chats_left == 8


def test_days_are_cut_at_midnight_and_the_leftover_joins_its_neighbour():
    two = edges(RESET)
    assert [e.day for e in two] == [17, 18, 19, 20, 21, 22, 23, 24] and two[1].hour == 0 and two[7].hour == 2
    night = edges(RESET.replace(hour=1))  # Después de medianoche sigue siendo el último día.
    assert compute([Reading(RESET - timedelta(minutes=40), 90, RESET)], [], RESET - timedelta(minutes=30)).days_left == 1 and len(night) == 8
    afternoon = edges(datetime(2026, 12, 24, 15, tzinfo=ART))
    assert [e.day for e in afternoon] == [17, 19, 20, 21, 22, 23, 24, 24]
    for limits in (two, afternoon):
        assert all(b - a >= timedelta(hours=12) for a, b in zip(limits, limits[1:]))


def test_old_missing_or_strange_readings_never_open_the_door():
    now = day(3)
    assert not compute([], [], now).ok
    assert "viejo" in compute([Reading(now - timedelta(minutes=30), 20, RESET)], [], now).why
    assert "cada chat" in compute([Reading(now, 20, RESET)], None, now).why
    assert not compute([Reading(now, 20, None)], [], now).ok
    after = RESET + timedelta(minutes=2)  # Ya se renovó y la última lectura es de la semana anterior.
    assert not compute([Reading(RESET - timedelta(minutes=3), 97, RESET)], [], after).ok


def test_a_reading_that_drops_is_ignored_until_it_repeats():
    at = lambda m: day(3) + timedelta(minutes=m)  # noqa: E731
    rows = [Reading(at(0), 40, RESET), Reading(at(5), 31, RESET), Reading(at(10), 41, RESET)]
    assert [r.used for r in steady(rows)] == [40, 41]
    assert steady(rows[:2])[-1].used == 40  # Todavía no se sabe: vale la más alta.
    assert [r.used for r in steady([rows[0], *(Reading(at(m), 38, RESET) for m in (5, 10, 15))])][:2] == [40, 38]


def test_a_new_week_and_an_early_reset_start_from_zero():
    new = RESET + timedelta(days=7)
    rows = [Reading(RESET - timedelta(minutes=5), 99, RESET), Reading(RESET + timedelta(minutes=5), 1, new), Reading(RESET + timedelta(hours=8), 4, new)]
    b = compute(rows, [Spend(RESET + timedelta(hours=7), 5, False)], RESET + timedelta(hours=8))
    assert (b.day, b.chats_used, b.free) == (1, 4, 96) and b.auto_left == pytest.approx(4.29, abs=.01)
    now = day(5)
    gift = [Reading(now - timedelta(hours=2), 70, RESET), Reading(now - timedelta(hours=1), 0, RESET), Reading(now, 2, RESET)]
    assert compute(gift, [Spend(now, 1, True)], now).free == 98


def test_a_week_that_starts_being_watched_halfway():
    now = day(4)
    b = compute([Reading(now - timedelta(hours=1), 50, RESET), Reading(now, 52, RESET)], [Spend(now - timedelta(minutes=30), 1, False)], now)
    assert b.ok and b.chats_used == 2 and b.auto_left == 0 and b.days_left == 4


# -- el lector de registros --------------------------------------------------------

def test_the_ledger_counts_each_message_once_and_by_model(tmp_path):
    root = tmp_path / "projects" / "uno"
    root.mkdir(parents=True)
    now = datetime.now(ART).isoformat()
    line = lambda id, model, out, session="s1": json.dumps({"type": "assistant", "sessionId": session, "timestamp": now, "requestId": id, "message": {  # noqa: E731
        "id": id, "role": "assistant", "model": model, "content": "algo privado", "usage": {"input_tokens": 0, "output_tokens": out}}})
    (root / "a.jsonl").write_text("\n".join([line("m1", "claude-opus-5-6", 10), line("m1", "claude-opus-5-6", 1_000_000), line("m2", "claude-haiku-5-5", 1_000_000), "{roto"]))
    (root / "b.jsonl").write_text(line("m1", "claude-opus-5-6", 1_000_000, "copia"))
    cache = str(tmp_path / "cache" / "c.json")
    rows = ledger.collect(str(tmp_path / "projects"), 8, cache)
    assert sorted(r[3] for r in rows) == [.5, 20]
    assert ledger.collect(str(tmp_path / "projects"), 8, cache) == rows and "privado" not in open(cache).read()
    assert ledger.price("claude-opus-5-5") == ledger.price("claude-opus-5-6") != ledger.price("claude-opus-5") and ledger.price("claude-fable-5-2")[4] == 40


# -- la cola -----------------------------------------------------------------------

class Desk:
    """Un regulador con el tablero de ejecuciones de verdad y el consumo que diga la prueba."""

    def __init__(self, tmp_path, *, used=73, now=datetime(2026, 12, 23, 9, 0, tzinfo=ART), started=70):
        self.clock, self.used, self.usd = [now], used, {}
        self.voice, self.delegation, self.bridge = _setup(tmp_path, self.clock)
        self.cancelled, self.news, self.chat, self.state, self.local_ok, self.restarting = [], [], None, {"creditos": "off"}, True, False
        self.bridge.cancel_job = self.cancel
        self.config = {"activo": True, "presupuesto": {"activo": True}}
        self.first = Reading(datetime(2026, 12, 22, 23, 58, tzinfo=ART), started, RESET)
        self.spend("bruno", 100 * (used - started) or .01)
        self.opportunities = []
        self.governor = Governor(
            path=tmp_path / "presupuesto.sqlite3", delegation=self.delegation, config=lambda: self.config, now=lambda: self.clock[0],
            notify=self.news.append, last_chat=lambda _skip: self.chat, provider=lambda s: f"claude-{s}", opportunities=lambda: self.opportunities,
            decide=lambda id, state, note: [o.update(state=state) for o in self.opportunities if o["id"] == id],
            usage=lambda: ([self.first, Reading(self.clock[0], self.used, RESET)], self.state),
            local=lambda: [[s, at, "m", usd] for (s, at), usd in self.usd.items()] if self.local_ok else None, restarting=lambda: self.restarting)

    def cancel(self, job_id):
        self.cancelled.append(job_id)
        self.bridge.finish(self.bridge.jobs[job_id].session_id, "Iba por la mitad.", status="cancelled")

    def spend(self, session, usd):
        self.usd[(session, int(self.clock[0].timestamp()) // 600 * 600)] = usd

    def add(self, title="Medidor de mensajes en el SDK", size="medio", **kw):
        return self.governor.add(title=title, why="Se corta sin aviso", evidence="Informe del 22/12", size=size, done="Pruebas en verde", **kw)

    def tick(self, minutes=5, used=None):
        self.clock[0] += timedelta(minutes=minutes)
        self.used = self.used if used is None else used
        self.governor.tick()

    def item(self, id):
        return self.governor.change.__self__._db.execute("SELECT * FROM queue WHERE id=?", (id,)).fetchone()


def test_it_launches_what_fits_and_tells_the_chat_its_limits(tmp_path):
    d = Desk(tmp_path)
    big, small = d.add("Investigar reservas a fondo", "grande"), d.add("Aviso antes del vencimiento", "chico")
    d.tick()
    d.tick()
    assert [d.item(i["id"])["state"] for i in (big, small)] == [RUNNING, RUNNING]
    sent = d.bridge.submitted[0]["exec"]
    assert "No es un pedido de Bruno de hoy" in sent and "nada de producción" in sent and "EJECUCIÓN: TERMINADA" in sent and "orden explícita" not in sent
    d.add("Tercero que espera su turno", "chico")
    d.tick()
    assert len(d.bridge.submitted) == 2  # Dos a la vez como mucho.
    view = d.governor.view()
    assert view["chats"]["quedan"] == 7 and view["automatico"]["quedan"] == 20 and [i["titulo"] for i in view["sigue"]] == ["Tercero que espera su turno"]


def test_with_little_room_it_picks_the_small_one(tmp_path):
    d = Desk(tmp_path, used=87)  # 13 libres: chats usó 17, no le queda nada reservado.
    d.usd.clear()
    d.spend("bruno", 700)
    d.config["presupuesto"]["sesiones"] = [{"id": "manual", "desde": "2026-12-23T00:00:00-03:00"}]
    d.spend("manual", 1000)
    d.spend("manual", 2000)
    big, small = d.add("Investigar a fondo", "grande"), d.add("Arreglo chico y claro", "chico")
    d.used = 96
    d.tick()
    b = d.governor._budget
    assert b.chats_used == pytest.approx(26 * 7 / 27) and b.free == 4 and .7 <= b.auto_left < 5
    assert (d.item(big["id"])["state"], d.item(small["id"])["state"]) == (READY, RUNNING)
    d.governor.change(small["id"], "sacar")
    assert d.item(small["id"])["state"] == OUT and len(d.cancelled) == 1


@pytest.mark.parametrize("setup,why", [
    (lambda d: d.governor.pause(), "pausa"), (lambda d: d.state.update(creditos="on"), "extra pago"), (lambda d: setattr(d, "local_ok", False), "cada chat"),
    (lambda d: setattr(d, "restarting", True), "reiniciarse"), (lambda d: d.config["presupuesto"].update(activo=False), "apagado"),
    (lambda d: d.state.update(barras=[{"clave": "Current session", "porcentaje": 90}]), "5 horas"), (lambda d: d.config.update(activo=False), "apagado"),
])
def test_reasons_not_to_launch(tmp_path, setup, why):
    d = Desk(tmp_path)
    d.add()
    setup(d)
    d.tick()
    assert d.bridge.submitted == [] and why in d.governor.blocked()


def test_it_measures_each_job_and_learns_its_size(tmp_path):
    d = Desk(tmp_path)
    for title in ("Primer arreglo medido", "Segundo arreglo medido"):
        item = d.add(title, "chico")
        d.tick()
        chat = d.item(item["id"])["chat"]
        d.spend(f"claude-{chat}", 400)
        d.tick(used=d.used + 4)
        d.bridge.finish(chat, "Listo.\nPARA BRUNO: quedó en dev.\nEJECUCIÓN: TERMINADA")
        d.delegation.refresh()
        d.tick()
        assert d.item(item["id"])["state"] == DONE and d.item(item["id"])["points"] == pytest.approx(4, abs=.6)
    assert d.governor.estimate({"size": "chico", "points": 0}) == pytest.approx(4, abs=.6)
    assert d.governor.view()["automatico"]["usado"] == pytest.approx(8, abs=.1) and d.governor.view()["chats"]["quedan"] == pytest.approx(7, abs=.1)


def test_when_bruno_comes_back_the_reserve_is_his_and_the_job_continues_later(tmp_path):
    d = Desk(tmp_path, now=RESET - timedelta(minutes=70), used=90, started=88)
    item = d.add("Trabajo que usa la reserva", "medio")
    d.tick()
    assert d.item(item["id"])["state"] == RUNNING
    chat = d.item(item["id"])["chat"]
    d.spend(f"claude-{chat}", 300)
    d.tick(used=93)
    assert d.cancelled == []
    d.chat = d.clock[0]
    d.tick(used=93)
    assert len(d.cancelled) == 1 and d.item(item["id"])["state"] == PAUSED
    assert d.delegation.refresh() == [] and d.delegation.results() == []  # Frenar por cupo no es un resultado ni una falla.
    d.clock[0] += timedelta(minutes=30)
    d.tick()
    assert d.item(item["id"])["state"] == RUNNING and d.bridge.submitted[-1]["session_id"] == chat and "ya hay lugar" in d.bridge.submitted[-1]["exec"]
    d.bridge.finish(chat, "Hecho.\nEJECUCIÓN: TERMINADA")
    d.delegation.refresh()
    d.tick()
    assert d.item(item["id"])["state"] == DONE


def test_failures_retry_once_and_decisions_stay_visible(tmp_path):
    d = Desk(tmp_path)
    item = d.add()
    for expected in (PAUSED, STUCK):
        d.tick()
        d.bridge.finish(d.item(item["id"])["chat"], "Se cortó", status="failed")
        d.delegation.refresh()
        d.governor.follow()
        assert d.item(item["id"])["state"] == expected
    d.governor.change(item["id"], "reintentar")
    d.tick()
    d.bridge.finish(d.item(item["id"])["chat"], "DECISIÓN: ¿lo publico?")
    d.delegation.refresh()
    d.governor.follow()
    assert d.item(item["id"])["state"] == STUCK and "¿lo publico?" in d.governor.view()["frenadas"][0]["nota"]


def test_an_empty_queue_is_said_once_and_nothing_is_invented(tmp_path):
    d = Desk(tmp_path)
    d.tick()
    d.tick()
    assert d.bridge.submitted == [] and len(d.news) == 1 and "vacía" in d.news[0]["items"][0]["title"]


def test_work_needs_a_reason_and_the_scout_feeds_the_queue(tmp_path):
    d = Desk(tmp_path)
    with pytest.raises(ValueError):
        d.governor.add(title="Algo", why="", evidence="x", size="chico", done="y")
    base = {"why": "Falla muda", "evidence": ["t1"], "step": "Chequeo en dev", "state": "nueva"}
    d.opportunities += [base | {"id": "o1", "title": "Salud de canales", "kind": "robustez", "effort": "chico"},
                        base | {"id": "o2", "title": "Campaña", "kind": "negocio", "effort": "chico"},
                        base | {"id": "o3", "title": "Motor nuevo", "kind": "capacidad", "effort": "grande"}]
    d.tick()
    assert [o["state"] for o in d.opportunities] == ["en_cola", "nueva", "nueva"] and d.item("o1")["state"] in (READY, RUNNING)


# -- nadie contesta un permiso --------------------------------------------------------

def waiting(id):
    return [{"status": "waiting", "kind": "permission", "interaction": json.dumps({"request_id": id})}]


@pytest.mark.parametrize("automatic,limit", [("Un trabajo automático", ANSWER_WITHIN_AUTOMATIC), (None, ANSWER_WITHIN)])
def test_a_permission_nobody_answers_is_denied_with_a_way_out(tmp_path, automatic, limit):
    clock = [datetime(2026, 12, 23, 1, 33, tzinfo=ART)]
    _, delegation, bridge = _setup(tmp_path, clock)
    answers = []
    bridge.respond_interaction = lambda job, request, decision: answers.append((job, request, decision))
    launched = delegation.launch("plataforma", "Un pedido con suficiente detalle", automatic=automatic)
    job = next(iter(bridge.jobs.values()))
    delegation.refresh()
    job.activities = waiting("r1")
    delegation.refresh()
    clock[0] += limit - timedelta(seconds=5)
    delegation.refresh()
    assert answers == []
    clock[0] += timedelta(seconds=10)
    delegation.refresh()
    assert [(j, r, a["action"]) for j, r, a in answers] == [(job.id, "r1", "deny")] and "No lo saltees" in answers[0][2]["message"]
    assert delegation.get(launched.delegation_id)["status"] == WORKING  # Sigue trabajando: no quedó colgada.
    job.activities = waiting("r1")[:0] + waiting("r2")
    delegation.refresh()
    assert len(answers) == 1  # Uno nuevo empieza a contar de cero.


def test_a_permission_bruno_answers_in_time_is_left_alone(tmp_path):
    clock = [datetime(2026, 12, 23, 10, 0, tzinfo=ART)]
    _, delegation, bridge = _setup(tmp_path, clock)
    bridge.respond_interaction = lambda *a: pytest.fail("no hacía falta")
    delegation.launch("plataforma", "Un pedido con suficiente detalle")
    job = next(iter(bridge.jobs.values()))
    job.activities = waiting("r1")
    delegation.refresh()
    job.activities = [{"status": "completed", "kind": "permission", "interaction": json.dumps({"request_id": "r1"})}]
    clock[0] += timedelta(hours=1)
    delegation.refresh()
    assert "asked" not in json.loads((tmp_path / "delegations.json").read_text())["delegations"][0]


def test_automatic_results_wait_for_the_morning(tmp_path):
    clock = [datetime(2026, 12, 23, 23, 30, tzinfo=ART)]
    _, delegation, bridge = _setup(tmp_path, clock)
    run = delegation.launch("plataforma", "Un trabajo del regulador", automatic="Trabajo nocturno")
    bridge.finish(run.session_id, "PARA BRUNO: listo.\nEJECUCIÓN: TERMINADA")
    delegation.refresh()
    assert delegation.next_notice() is None and len(delegation.results()) == 1
    clock[0] += timedelta(hours=9)
    assert "Trabajo nocturno" == delegation.results()[0]["request"] and delegation.next_notice() is not None
    assert delegation.get(run.delegation_id)["status"] == FINISHED != STOPPED
