"""El regulador de cupo: las cuentas de Bruno en semanas simuladas, y la cola con el equipo de verdad y consumo inventado."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.app.application.services.voice_delegation_service import ANSWER_WITHIN, FINISHED, STOPPED, WORKING
from backend.app.budget import ledger
from backend.app.budget.governor import DONE, OUT, PAUSED, READY, RUNNING, STUCK, Governor
from backend.app.budget.plan import Reading, Spend, compute, edges, pace, steady
from backend.app.infrastructure.config.settings import Settings
from backend.app.main import create_app
from backend.app.novelties import desk as desk_module
from backend.app.novelties.dates import ART
from backend.app.novelties.desk import asks_for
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
    """23/12: 70% a la medianoche, 73% a las 8:38, todo de chats: 7 para chats y 20 para lo automático (desde el 31/12, 19)."""
    now = datetime(2026, 12, 23, 8, 38, tzinfo=ART)
    readings = [Reading(datetime(2026, 12, 22, 23, 58, tzinfo=ART), 70, RESET), Reading(now, 73, RESET)]
    b = compute(readings, [Spend(now - timedelta(hours=7), 90, False)], now)
    assert (b.days_left, b.chats_used, b.chats_left, b.auto_today, b.auto_left) == (1, 3, 7, 20, 19)  # Se apunta a 99.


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


def test_the_last_day_releases_what_chats_did_not_use_and_keeps_what_bruno_can_still_spend():
    data = lambda now: ([Reading(day(7, 0) - timedelta(minutes=5), 80, RESET), Reading(now, 82, RESET)], [Spend(day(7, 9), 2, False)])  # noqa: E731
    morning, evening = RESET - timedelta(hours=13), RESET - timedelta(hours=6)
    assert compute(*data(morning), morning).released == 0
    assert compute(*data(evening), evening).released == pytest.approx(8 * 9 / 12) and compute(*data(evening), evening, last_chat=evening).released == 2
    late = RESET - timedelta(hours=1)
    free = compute(*data(late), late, last_chat=late - timedelta(hours=3))
    assert free.chats_left == 0 and free.auto_left == 17
    back = compute(*data(late), late, last_chat=late - timedelta(minutes=3))
    assert back.chats_left == 1  # Chateando: en una hora no gasta más que eso, y no se le toca.


def test_what_chats_do_not_use_today_is_released_today_and_never_from_the_next_days():
    now = day(3, 23)
    b = compute(*week((10, 4), (10, 4), (1, 4), until=now), now, last_chat=now)
    assert b.released == pytest.approx(8, abs=.01) and b.free - b.chats_left - 40 >= b.auto_left > 7
    assert compute(*week((10, 4), (10, 4), (1, 4), until=day(3, 11.5)), day(3, 11.5)).released == 0
    tight = compute(*week((30, 10), (15, 0), (4, 0), until=now), now)  # Quedan 41: 40 son de los cuatro días que siguen.
    assert tight.auto_left == pytest.approx(41 - 40 - tight.chats_left, abs=.01)


def test_a_screen_without_the_date_uses_the_last_known_one_only_if_it_fits():
    new, now = RESET + timedelta(days=7), RESET + timedelta(hours=7)
    before = [Reading(RESET - timedelta(minutes=10), 76, RESET)]
    b = compute([*before, Reading(RESET + timedelta(minutes=3), 0, None), Reading(now, 1, None)], [], now)
    assert b.ok and b.reset == new and b.used == 1 and "31/12 a las 02:00" in b.note
    same = compute([Reading(day(3, 8), 20, RESET), Reading(day(3, 9), 21, None)], [], day(3, 9))
    assert same.ok and same.reset == RESET and same.note
    assert not compute([*before, Reading(now, 77, None)], [], now).ok                                             # No bajó: no se renovó.
    late = RESET + timedelta(days=8)
    assert not compute([*before, Reading(late, 3, None)], [], late).ok and not compute([Reading(now, 3, None)], [], now).ok  # Hace más de una semana, o nunca se supo.


def test_without_fresh_readings_it_calculates_for_a_while_with_what_each_chat_spent():
    now = day(3)
    rows = [Reading(now - timedelta(hours=9), 10, RESET), Reading(now - timedelta(hours=2), 20, RESET)]
    spends = [Spend(now - timedelta(hours=5), 400, True), Spend(now - timedelta(hours=1), 80, True)]  # 40 dólares por punto: 2 puntos más, contados 2,5.
    b = compute(rows, spends, now)
    assert b.ok and b.used == 23 and "120 minutos" in b.note
    assert not compute(rows, spends, now + timedelta(hours=5)).ok and not compute(rows, None, now).ok
    high = [Reading(now - timedelta(hours=9), 79, RESET), Reading(now - timedelta(hours=2), 89, RESET)]
    assert not compute(high, spends, now).ok  # Cerca del final no se adivina.


def test_the_pace_says_how_far_behind_and_what_is_needed():
    now = day(4, 12)
    readings, spends = week((4, 2), (4, 2), (4, 2), (4, 2), until=now)
    p = pace(readings, compute(readings, spends, now), now)
    assert p.expected == pytest.approx(99 * 82 / 168, abs=.1) and p.behind == pytest.approx(p.expected - 24) and p.late > 5
    assert p.per_day == pytest.approx(75 / (86 / 24), abs=.01) and p.end == pytest.approx(24 + 6 * 86 / 24, abs=.1)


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
        self.cancelled, self.news, self.chat, self.state, self.local_ok, self.restarting = [], [], None, {"creditos": "off"}, True, None
        self.bridge.cancel_job = self.cancel
        self.config = {"activo": True, "presupuesto": {"activo": True}}
        self.first = Reading(datetime(2026, 12, 22, 23, 58, tzinfo=ART), started, RESET)
        self.spend("bruno", 100 * (used - started) or .01)
        self.opportunities = []
        self.free_gb = 50.0
        self.governor = Governor(
            path=tmp_path / "presupuesto.sqlite3", delegation=self.delegation, config=lambda: self.config, now=lambda: self.clock[0],
            notify=self.news.append, last_chat=lambda _skip: self.chat, provider=lambda s: f"claude-{s}", opportunities=lambda: self.opportunities,
            decide=lambda id, state, note: [o.update(state=state) for o in self.opportunities if o["id"] == id],
            usage=lambda: ([self.first, Reading(self.clock[0], self.used, RESET)], self.state),
            local=lambda: [[s, at, "m", usd] for (s, at), usd in self.usd.items()] if self.local_ok else None, restarting=lambda: self.restarting,
            free_gb=lambda: self.free_gb)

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
    assert view["chats"]["quedan"] == 7 and view["automatico"]["quedan"] == 19 and [i["titulo"] for i in view["sigue"]] == ["Tercero que espera su turno"]


def test_with_little_room_it_picks_the_small_one(tmp_path):
    d = Desk(tmp_path, used=87)  # 13 libres: chats usó 17, no le queda nada reservado.
    d.usd.clear()
    d.spend("bruno", 700)
    d.config["presupuesto"]["sesiones"] = [{"id": "manual", "desde": "2026-12-23T00:00:00-03:00"}]
    d.spend("manual", 1000)
    d.spend("manual", 2000)
    big, small = d.add("Investigar a fondo", "grande"), d.add("Arreglo chico y claro", "chico")
    d.used = 94
    d.tick()
    b = d.governor._budget
    assert b.chats_used == pytest.approx(24 * 7 / 27) and b.free == 6 and .7 <= b.auto_left < 5
    assert (d.item(big["id"])["state"], d.item(small["id"])["state"]) == (READY, RUNNING)
    d.governor.change(small["id"], "sacar")
    assert d.item(small["id"])["state"] == OUT and len(d.cancelled) == 1


@pytest.mark.parametrize("setup,why", [
    (lambda d: d.governor.pause(), "pausa"), (lambda d: d.state.update(creditos="on"), "extra pago"), (lambda d: setattr(d, "local_ok", False), "cada chat"),
    (lambda d: setattr(d, "restarting", 0), "reiniciarse"), (lambda d: d.config["presupuesto"].update(activo=False), "apagado"),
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
    d = Desk(tmp_path, now=RESET - timedelta(hours=4), used=90, started=88)
    d.usd = {("bruno", int((RESET - timedelta(hours=9)).timestamp())): 200}
    item = d.add("Trabajo que usa la reserva", "medio")
    d.tick()
    assert d.item(item["id"])["state"] == RUNNING
    chat = d.item(item["id"])["chat"]
    d.spend(f"claude-{chat}", 300)
    d.tick(used=95)
    assert d.cancelled == []
    d.chat = d.clock[0]
    d.tick(used=97)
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
        d.clock[0] += timedelta(minutes=4)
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


@pytest.mark.parametrize("automatic,limit", [("Un trabajo automático", ANSWER_WITHIN), (None, ANSWER_WITHIN)])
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


def test_each_permission_counts_on_its_own_and_a_question_in_front_does_not_hide_it(tmp_path):
    clock = [datetime(2026, 12, 23, 1, 33, tzinfo=ART)]
    _, delegation, bridge = _setup(tmp_path, clock)
    answers, taken = [], {"r3"}
    bridge.respond_interaction = lambda job, request, decision: request not in taken and not answers.append(request)
    told = []
    delegation.on_unanswered = lambda job, request: told.append(request)
    delegation.launch("plataforma", "Un pedido con suficiente detalle", automatic="Un trabajo de la cola")
    job = next(iter(bridge.jobs.values()))
    question = waiting("q")[0] | {"kind": "question"}
    job.activities = [question, *waiting("r1"), *waiting("r2"), *waiting("r3")]
    delegation.refresh()
    clock[0] += timedelta(minutes=11)
    delegation.refresh()
    job.activities = [question]
    delegation.refresh()
    assert delegation.board()[0]["needs_answer"]  # La pregunta sigue figurando como «Espera tu respuesta».
    assert answers == told == ["r1", "r2"]  # Los dos juntos. Ni la pregunta, ni el que Bruno contestó justo antes.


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
    assert "Trabajo nocturno" == delegation.results()[0]["request"]
    assert delegation.next_notice() is None  # Terminó solo y no pide nada: no vale un aviso; se cuenta con lo demás.
    clock[0] += timedelta(hours=12)
    assert delegation.next_notice()["kind"] == "resumen"
    assert delegation.get(run.delegation_id)["status"] == FINISHED != STOPPED


# -- hallazgos de la revisión independiente (23/12/2026) ---------------------------------

def test_a_claude_outage_does_not_burn_the_queue(tmp_path):
    d = Desk(tmp_path)
    items = [d.add(f"Trabajo número {n} de la cola", "chico") for n in range(5)]
    for _ in range(15):
        d.tick(minutes=1)
        for i in items:
            if d.item(i["id"])["state"] == RUNNING:
                d.bridge.finish(d.item(i["id"])["chat"], "You've hit your limit", status="failed")
        d.delegation.refresh()
    assert len(d.bridge.submitted) <= 3 and all(d.item(i["id"])["state"] in (READY, PAUSED) and d.item(i["id"])["tries"] == 0 for i in items)
    assert "pruebo de nuevo" in d.governor.blocked()
    d.tick(minutes=130)
    assert d.governor.blocked() == "" and any(d.item(i["id"])["state"] == RUNNING for i in items)


def answered_in_the_chat(d, item):
    """El trabajo pidió una decisión y Bruno contestó desde la app: ahora corre otro."""
    chat = d.item(item["id"])["chat"]
    d.bridge.finish(chat, "DECISIÓN: ¿azul o verde?")
    d.delegation.refresh()
    d.tick()
    job = d.bridge.submit_message("azul", session_id=chat, execution_message="azul")
    d.delegation.refresh()
    d.tick()
    assert d.item(item["id"])["state"] == RUNNING
    return job


def test_after_bruno_answers_in_the_chat_it_can_still_be_stopped_and_unblocked(tmp_path):
    d = Desk(tmp_path)
    item = d.add()
    d.tick()
    job = answered_in_the_chat(d, item)
    answers = []
    d.bridge.respond_interaction = lambda *a: answers.append(a)
    job.activities = waiting("r9")
    d.delegation.refresh()
    d.clock[0] += ANSWER_WITHIN
    d.delegation.refresh()
    assert [a[0] for a in answers] == [job.id]
    d.governor.pause(stop=True)
    assert d.cancelled == [job.id] and d.item(item["id"])["state"] == PAUSED


def test_a_correction_or_a_spike_does_not_invent_spending():
    at = lambda m: day(3) + timedelta(minutes=m)  # noqa: E731
    now = at(30)
    start = Reading(day(3, 0) - timedelta(minutes=1), 36, RESET)
    down = compute([start, Reading(at(0), 40, RESET), *(Reading(at(m), 38, RESET) for m in (5, 10, 15, 30))], [Spend(at(1), 1, False)], now)
    assert down.chats_used == 2 and down.auto_left < 5
    spike = compute([start, Reading(at(0), 40, RESET), Reading(at(5), 90, RESET), *(Reading(at(m), 40, RESET) for m in (10, 15, 30))], [Spend(at(1), 1, False)], now)
    assert spike.chats_used == 4 and spike.auto_left < 5
    twice = [start, Reading(at(0), 40, RESET), Reading(at(5), 0, RESET), Reading(at(5) + timedelta(seconds=20), 0, RESET)]
    assert steady(twice)[-1].used == 40


@pytest.mark.parametrize("action,yes", [
    ("seguir", "dale, seguí con lo automático"), ("cola", "sumalo a la cola"), ("cola", "agregá eso a lo automático"), ("primero", "poné ese primero"),
    ("sacar", "sacalo de la cola"), ("reintentar", "reintentá ese")])
def test_the_gate_wants_an_order_about_that(action, yes):
    assert asks_for(action, yes)
    for no in ("¿cuánto cupo queda?", "qué hay en la cola", "pausá lo automático", "no arranques nada automático", "no lo sumes a la cola", "sí, dale"):
        assert not asks_for(action, no), no
    assert not asks_for("cola", "fijate primero los mails") and not asks_for("seguir", "fijate primero los mails")


def test_nothing_automatic_starts_with_the_disk_almost_full(tmp_path):
    d = Desk(tmp_path)
    item = d.add()
    d.free_gb = 2.7
    d.tick()
    assert d.item(item["id"])["state"] == READY and "2,7 GB libres" in d.governor.blocked()
    d.free_gb = 14
    d.tick()
    assert d.item(item["id"])["state"] == READY
    d.free_gb = 16
    d.tick()
    assert d.item(item["id"])["state"] == RUNNING


def test_a_pending_restart_pauses_only_when_nothing_else_is_working(tmp_path):
    d = Desk(tmp_path)
    item = d.add()
    d.tick()
    d.restarting = 2  # Hay otro chat trabajando: lo automático aprovecha el rato.
    d.tick()
    assert d.item(item["id"])["state"] == RUNNING
    d.restarting = 1
    d.tick()
    assert d.item(item["id"])["state"] == PAUSED and "reiniciarse" in d.governor.blocked()
    d.restarting = None
    d.tick()
    assert d.item(item["id"])["state"] == RUNNING


@pytest.mark.parametrize("last,state", [("Hecho.\nEJECUCIÓN: TERMINADA", DONE), ("DECISIÓN: ¿azul o verde?", STUCK)])
def test_pausing_something_that_just_ended_does_not_repeat_it(tmp_path, last, state):
    d = Desk(tmp_path)
    item = d.add()
    d.tick()
    d.bridge.finish(d.item(item["id"])["chat"], last)
    d.governor.pause(stop=True)
    assert d.item(item["id"])["state"] == state and d.cancelled == []
    d.governor.resume()
    d.tick()
    assert len(d.bridge.submitted) == 1 and len(d.delegation.results()) == 1


def test_someone_using_claude_on_another_machine_keeps_the_reserve(tmp_path):
    d = Desk(tmp_path, now=RESET - timedelta(hours=3), used=90, started=88)
    d.usd.clear()
    d.usd[("bruno", int((RESET - timedelta(hours=9)).timestamp()))] = 200
    d.tick(minutes=1)
    assert d.governor._budget.released > 7
    d.spend("otra-maquina", 5)
    d.tick(minutes=1)
    assert d.governor._budget.chats_left == pytest.approx(3, abs=.1)  # Vuelve a tener un punto por cada hora que queda.


def test_paid_credits_or_blindness_also_stop_what_is_running(tmp_path):
    for n, blind in enumerate((lambda d: d.state.update(creditos="on"), lambda d: setattr(d.governor, "_usage", lambda: ([d.first, Reading(d.clock[0] - timedelta(minutes=50), 73, RESET)], d.state)))):
        d = Desk(tmp_path / str(n))
        item = d.add()
        d.tick()
        blind(d)
        d.tick()
        assert d.item(item["id"])["state"] == PAUSED


def test_a_role_can_continue_a_paused_job_without_a_second_message(tmp_path):
    d = Desk(tmp_path)
    item = d.add()
    d.tick()
    d.governor.pause(stop=True)
    d.delegation.forward(d.item(item["id"])["delegation"], "Seguilo ahora")
    d.governor.resume()
    d.tick()
    assert d.item(item["id"])["state"] == RUNNING and len(d.bridge.submitted) == 2


def test_a_launch_during_maintenance_waits_its_turn(tmp_path):
    d = Desk(tmp_path)
    item, real = d.add(), d.bridge.submit_message
    d.bridge.submit_message = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Backend drain is active"))
    d.tick()
    assert d.item(item["id"])["state"] == READY
    d.bridge.submit_message = real
    d.tick(minutes=15)
    assert d.item(item["id"])["state"] == RUNNING


def test_on_the_last_day_a_big_job_starts_with_what_is_left(tmp_path):
    d = Desk(tmp_path, used=88, started=87)
    item = d.add("Investigación grande de verdad", "grande")
    d.tick()
    assert d.governor._budget.auto_left == 2 and d.item(item["id"])["state"] == RUNNING and "unos 2.0 puntos" in d.bridge.submitted[0]["exec"]


def test_a_job_that_ends_before_being_measured_is_still_automatic(tmp_path):
    d = Desk(tmp_path)
    item = d.add(size="chico")
    d.tick()
    chat = d.item(item["id"])["chat"]
    d.spend(f"claude-{chat}", 300)
    d.bridge.finish(chat, "EJECUCIÓN: TERMINADA")
    d.delegation.refresh()
    d.tick(used=76)
    assert d.item(item["id"])["state"] == DONE and d.item(item["id"])["points"] == pytest.approx(3) and d.governor._budget.chats_used == pytest.approx(3)
    with pytest.raises(ValueError, match="ya está"):
        d.add(size="chico")


def test_the_routes_are_off_without_configuration_and_need_bruno(tmp_path, monkeypatch):
    config = tmp_path / "novedades.json"
    monkeypatch.setattr("backend.app.api.routes.NEWS_CONFIG", config)
    monkeypatch.setattr(desk_module, "CONFIG", config)
    monkeypatch.setenv("FLEET_REGISTRY", str(tmp_path / "sin-flota.json"))
    monkeypatch.setenv("ROLE_CONNECTORS_CONFIG", str(tmp_path / "sin.json"))
    settings = lambda n: Settings(chat_store_backend="memory", projects_root=str(tmp_path), voice_mode_state_path=str(tmp_path / f"v{n}.json"),  # noqa: E731
                                  voice_mode_delegation_state_path=str(tmp_path / f"d{n}.json"), voice_mode_summary_model=None,
                                  codex_command="python", audio_transcription_backend="disabled")
    assert TestClient(create_app(settings(1)), client=("127.0.0.1", 1)).get("/voice/budget").status_code == 404
    config.write_text(json.dumps({"activo": True}))
    here = TestClient(create_app(settings(2)), client=("127.0.0.1", 1))
    assert here.get("/voice/budget").json()["activo"] is False
    work = {"role": "ingeniera", "titulo": "Un trabajo cualquiera", "por_que": "porque sí", "evidencia": "una nota", "tamano": "chico", "terminado": "cuando esté"}
    assert here.post("/voice/budget/cola", json=work).status_code == 409 and here.post("/voice/budget/seguir", json={"role": "ingeniera"}).status_code == 409
    assert here.post("/voice/budget/pausar", json={}).json()["pausado"] is True


# -- segunda revisión independiente ----------------------------------------------------

def test_with_the_last_point_it_does_not_stop_and_relaunch(tmp_path):
    d = Desk(tmp_path, used=99, started=70)
    d.add(size="chico")
    for _ in range(10):
        d.tick(minutes=1)
    assert d.bridge.submitted == [] and d.cancelled == []


@pytest.mark.parametrize("how", ["registros", "sin fecha", "sin lecturas"])
def test_it_does_not_keep_running_blind(tmp_path, how):
    d = Desk(tmp_path)
    item = d.add()
    d.tick()
    if how == "registros":
        d.local_ok = False
        d.governor._rows.clear()
    else:
        d.governor._usage = lambda: ([] if how == "sin lecturas" else [Reading(d.clock[0], 80, None)], d.state)
    d.tick(minutes=5)
    assert d.item(item["id"])["state"] == RUNNING
    d.tick(minutes=50)
    assert d.item(item["id"])["state"] == PAUSED


def test_a_new_week_does_not_stop_what_is_running(tmp_path):
    d = Desk(tmp_path, now=RESET - timedelta(minutes=10), used=80, started=78)
    item = d.add()
    d.tick(minutes=4)
    assert d.item(item["id"])["state"] == RUNNING
    old = Reading(d.clock[0], 80, RESET)
    d.governor._usage = lambda: ([d.first, old], d.state)
    d.tick(minutes=20)
    assert d.item(item["id"])["state"] == RUNNING


def test_if_bruno_cancels_it_stays_cancelled(tmp_path):
    d = Desk(tmp_path)
    item = d.add()
    d.tick()
    d.bridge.finish(d.item(item["id"])["chat"], "Iba por la mitad", status="cancelled")
    for _ in range(3):
        d.tick()
    assert d.item(item["id"])["state"] == STUCK and len(d.bridge.submitted) == 1


@pytest.mark.parametrize("ended", [False, True])
def test_if_bruno_writes_in_a_paused_chat_it_counts_and_is_not_repeated(tmp_path, ended):
    d = Desk(tmp_path)
    item = d.add()
    d.tick()
    chat = d.item(item["id"])["chat"]
    d.governor.pause(stop=True)
    assert d.item(item["id"])["state"] == PAUSED
    d.bridge.submit_message("terminalo", session_id=chat, execution_message="terminalo")
    if ended:
        d.bridge.finish(chat, "Listo.\nEJECUCIÓN: TERMINADA")
    d.governor.resume()
    d.delegation.refresh()
    d.tick()
    d.tick()
    assert d.item(item["id"])["state"] == (DONE if ended else RUNNING) and len(d.bridge.submitted) == 2
    assert len(d.delegation.results()) == ended


def test_a_job_that_always_fails_fast_lets_the_others_through(tmp_path):
    d = Desk(tmp_path)
    bad, good = d.add("Trabajo que siempre falla", "chico"), d.add("Trabajo sano que espera", "chico")
    d.config["presupuesto"]["simultaneas"] = 1
    for _ in range(60):
        d.tick(minutes=2)
        if d.item(bad["id"])["state"] == RUNNING:
            d.bridge.finish(d.item(bad["id"])["chat"], "Prompt is too long", status="failed")
        d.delegation.refresh()
        if d.item(good["id"])["state"] == RUNNING:
            break
    assert d.item(good["id"])["state"] == RUNNING


def test_a_missing_project_does_not_hold_the_queue_and_a_lost_chat_starts_again(tmp_path):
    d = Desk(tmp_path)
    bad, good = d.add("Trabajo sin proyecto", "chico", project="no-existe-xyz"), d.add("Trabajo sano que espera", "chico")
    d.tick()
    d.tick()
    assert d.item(bad["id"])["state"] == STUCK and d.item(good["id"])["state"] == RUNNING
    d.governor.pause(stop=True)
    d.governor._set(good["id"], delegation="perdida")
    d.governor.resume()
    d.tick()
    d.tick()
    assert d.item(good["id"])["state"] == RUNNING and d.governor.blocked() == ""


def test_unknown_paid_credits_do_not_launch(tmp_path):
    d = Desk(tmp_path)
    d.add()
    d.state.update(creditos=None)
    d.tick()
    assert d.bridge.submitted == [] and "extra pago" in d.governor.blocked()


def test_refreshing_only_asks_about_live_jobs(tmp_path):
    d = Desk(tmp_path)
    item = d.add()
    d.tick()
    chat = d.item(item["id"])["chat"]
    old = d.bridge.submit_message("vieja", session_id=chat, execution_message="vieja")
    old.status = "completed"
    asked, real = [], d.bridge.get_job
    d.bridge.get_job = lambda id: asked.append(id) or real(id)
    d.delegation.refresh()
    assert asked and old.id not in asked


GOOD = {"seguir": ["dale, seguí con lo automático para aprovechar la semana", "sigamos con lo automático", "que siga lo automático", "reanudá la cola",
                   "no hay problema, seguí con lo automático"],
        "cola": ["sumá a la cola un aviso para los clientes de Polo", "agregá a la cola arreglar el login que no anda", "sumame esto a la cola", "mandalo a la cola"],
        "sacar": ["sacá de la cola el de Polo, ya no hace falta", "sacalo", "sacá ese"], "primero": ["hacelo primero", "dale prioridad, poné el de WhatsApp primero"],
        "reintentar": ["probalo de nuevo", "retomalo", "volvé a intentarlo"]}
BAD = {"seguir": ["desactivá lo automático", "dejá de activar lo automático", "seguí con el presupuesto de Sureste", "seguime contando del cupo", "seguí"],
       "cola": ["sumá el IVA al presupuesto de Janet", "no lo sumes a la cola", "no me lo mandes a la cola", "¿lo sumás a la cola?"],
       "primero": ["primero contame cómo va Polo"], "sacar": ["sacá una foto del local", "no lo saques de la cola"], "reintentar": ["aprobado", "probablemente llueva"]}


@pytest.mark.parametrize("table,want", [(GOOD, True), (BAD, False)])
def test_real_sentences_at_the_gate(table, want):
    assert [(a, t) for a, texts in table.items() for t in texts if asks_for(a, t) is not want] == []
