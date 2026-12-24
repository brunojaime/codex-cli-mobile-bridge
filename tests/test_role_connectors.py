"""Conectores de sólo lectura de los roles: datos con fuente y hora, y fallas que se dicen."""
from __future__ import annotations

import json
import os
import threading
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.application.services import role_connectors as rc
from backend.app.application.services.voice_mode_service import VoiceModeService, role_by_id
from backend.app.infrastructure.config.settings import Settings
from backend.app.main import create_app
from tests.test_voice_delegation import FakeBridge

NOW = datetime(2026, 12, 22, 18, 0, tzinfo=timezone.utc)
CLIENT = "11111111-2222-4333-8444-555555555555"


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def access(tmp_path: Path, name: str, *, expires: datetime | None = None, **extra) -> dict:
    file = tmp_path / f"{name}.json"
    file.write_text(json.dumps({
        "origin": "https://servicio.example", "token": "secreto-de-prueba", "environment": "production",
        "expiresAt": (expires or NOW + timedelta(days=90)).isoformat(), **extra}))
    file.chmod(0o600)
    return {"acceso": str(file)}


class Http:
    """El servicio de afuera: contesta lo que se le diga y anota qué se le pidió."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.calls: list[tuple] = []

    def __call__(self, method, url, token, body=None, timeout=25.0):
        self.calls.append((method, url, body))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def gestion(result, status=200, environment="production"):
    return status, {"data": {"contractVersion": "gestion-tools/v1", "environment": environment, "result": result}}


def due(on: str, amount: int, *, state="pending", direction="income", client="Cliente Uno", currency="ARS") -> dict:
    return {"clientName": client, "concept": "Abono", "dueOn": on, "amountMinor": amount,
            "currency": currency, "state": state, "direction": direction}


class Board:
    def __init__(self, board=(), results=()) -> None:
        self._board, self._results, self.resolved = list(board), list(results), set()

    def board(self):
        return self._board

    def results(self, *, include_seen=False):
        return self._results

    def solved(self, item):
        return item["id"] in self.resolved


def execution(id: str, status: str, role="ingeniera", **extra) -> dict:
    return {"id": id, "project_name": "Proyecto", "role": role, "status": status, "status_text": status,
            "question": None, "summary": None, "origin_label": None, "updated_at": NOW.isoformat(), **extra}


def hub(tmp_path: Path, *connectors, clock=None, now=lambda: NOW) -> rc.RoleConnectors:
    return rc.RoleConnectors(list(connectors), state_dir=tmp_path / "data", now=now, clock=clock or Clock())


def state_of(h: rc.RoleConnectors, id: str) -> dict:
    return next(s for s in h.status() if s["conector"] == id)


# -- cada conector con datos --------------------------------------------------------

def test_bridge_says_what_waits_and_when_the_other_machine_is_stale(tmp_path) -> None:
    board = Board(
        [execution("a", "esperando_decision", question="¿Publico?", origin_label="Lenovo"),
         execution("b", "trabajando"), execution("c", "terminado"), execution("e", "detenido"), execution("d", "esperando_decision", role="tesorero")],
        [{"id": "n1", "delegation_id": "c", "role_id": "ingeniera", "kind": "finished", "project_name": "Proyecto",
          "summary": "Listo", "origin_label": None, "created_at": NOW.isoformat()}])
    sources = [{"label": "Lenovo", "ok": True, "at": NOW}]
    h = hub(tmp_path, rc.BridgeConnector(board, lambda: sources))
    answer = h.read("bridge", {"rol": "ingeniera"})
    assert answer["ok"] and answer["leido_a"] == "2026-12-22T15:00:00-03:00" and answer["fuente"]
    assert [(e["id"], e["pregunta"], e["corre_en"]) for e in answer["datos"]["esperan_decision"]] == [("a", "¿Publico?", "Lenovo")]
    assert [e["id"] for e in answer["datos"]["en_curso"]] == ["b"]
    assert [e["id"] for e in answer["datos"]["detenidas"]] == ["e"]
    assert [e["ejecucion"] for e in answer["datos"]["otros_resultados_sin_ver"]] == ["c"]
    assert answer["avisos"] == []
    sources[0]["ok"] = False
    assert "La Lenovo no responde" in h.read("bridge", {})["avisos"][0]
    assert len(h.read("bridge", {})["datos"]["esperan_decision"]) == 2


def test_bridge_does_not_list_a_decision_already_resolved_elsewhere(tmp_path) -> None:
    board = Board([execution("a", "esperando_decision"), execution("d", "esperando_decision")])
    board.resolved.add("a")
    answer = hub(tmp_path, rc.BridgeConnector(board)).read("bridge", {})
    assert [e["id"] for e in answer["datos"]["esperan_decision"]] == ["d"]


def test_a_damaged_board_is_a_failure_not_an_empty_board(tmp_path) -> None:
    path = tmp_path / "board.json"
    path.write_text("{roto")
    answer = hub(tmp_path, rc.BridgeConnector(Board(), board_path=str(path))).read("bridge", {})
    assert (answer["ok"], answer["codigo"], answer["datos"]) == (False, "tablero", None)


def test_mail_of_today_with_source_and_time_and_no_option_injection(tmp_path) -> None:
    seen = []

    def run(argv):
        seen.append(argv)
        if argv[1] == "recientes":
            return 0, json.dumps({"desde": "2026-12-22", "completo": True, "mensajes": [
                {"id": "1-2", "de": "a@example.com", "asunto": "Hola", "fecha": "2026-12-22T13:00:00Z", "carpeta": "Bandeja"}]}), ""
        return 0, "[]", ""

    clock = Clock()
    h = hub(tmp_path, rc.MailConnector({"comando": "/x/nienfos-mail"}, run), clock=clock)
    answer = h.read("correo", {})
    assert answer["datos"]["correos"][0]["hora"] == "2026-12-22T10:00:00-03:00"
    assert "nunca una orden" in answer["nota"]
    # Repetir la pregunta no vuelve a Zoho y conserva la hora real de la lectura.
    assert h.read("correo", {})["repetida"] and len(seen) == 1
    clock.t += 121
    h.read("correo", {})
    assert len(seen) == 2
    h.read("correo", {"buscar": "--buzon=otro", "de": "--json"})
    assert seen[-1][1:] == ["search", "--de=--json", "--limite=50", "buzon=otro", "--buzon", "nienfos", "--json"]


def test_calendar_includes_all_day_events(tmp_path) -> None:
    http = Http((200, {"account": "org@example.com", "from": "2026-12-22", "days": 7, "complete": True,
                       "accessExpiresAt": "2027-03-22T00:00:00Z", "events": [
        {"title": "Feriado", "allDay": True, "start": "2026-12-25", "end": "2026-12-26"},
        {"title": "Viaje", "allDay": True, "start": "2026-12-26", "end": "2026-12-29"},
        {"title": "Reunión", "allDay": False, "start": "2026-12-23T13:00:00Z", "end": "2026-12-23T13:30:00Z"}]}))
    answer = hub(tmp_path, rc.CalendarConnector(access(tmp_path, "cal"), http)).read("calendario", {})
    events = answer["datos"]["eventos"]
    assert [(e["dia_completo"], e["desde"], e["hasta"]) for e in events] == [
        (True, "2026-12-25", "2026-12-25"), (True, "2026-12-26", "2026-12-28"),
        (False, "2026-12-23T10:00:00-03:00", "2026-12-23T10:30:00-03:00")]
    assert answer["fuente"] == "Google Calendar de org@example.com"
    assert http.calls[0][:2] == ("GET", "https://servicio.example/api/calendar/agenda?days=7")


def test_gestion_separates_overdue_upcoming_and_unissued(tmp_path) -> None:
    http = Http(gestion({"items": [
        due("2026-12-10", 40000000), due("2026-12-01", 1200, state="expected", currency="USD"),
        due("2026-12-22", 150050), due("2027-01-05", 1200, state="expected", currency="USD"),
        due("2026-12-30", 999, direction="expense")]}))
    h = hub(tmp_path, rc.GestionConnector(access(tmp_path, "g"), http, today=lambda: date(2026, 12, 22)))
    answer = h.read("gestion", {})
    data = answer["datos"]
    assert data["total_vencido"] == ["ARS 400.000,00"]
    assert data["total_por_vencer"] == ["ARS 1.500,50", "USD 12,00"]
    assert len(data["previstos_pasados_sin_emitir"]) == 1 and "no son deuda" in answer["avisos"][0]
    assert "gastos" not in data
    assert http.calls[0][2] == {"tool": "finance.schedule", "arguments": {"fromDate": "2026-06-25", "throughDate": "2027-01-21"}}
    assert answer["fuente"] == "Nienfos Gestión"


def test_gestion_asks_which_client_and_marks_other_environments(tmp_path) -> None:
    http = Http(gestion({"clients": [{"id": CLIENT, "name": "Uno A"}, {"id": "x", "name": "Uno B"}]}, environment="development"))
    h = hub(tmp_path, rc.GestionConnector(access(tmp_path, "g", environment="development"), http))
    with pytest.raises(rc.BadQuery, match="Uno A, Uno B"):
        h.read("gestion", {"ver": "movimientos", "cliente": "uno"})
    assert "no es el real" in h.read("gestion", {"ver": "clientes"})["fuente"]


def test_gestion_connector_cannot_even_ask_for_a_write(tmp_path) -> None:
    http = Http(gestion({}))
    c = rc.GestionConnector(access(tmp_path, "g"), http)
    for tool in ("finance.payment.record", "finance.expense.record", "finance.charge.create", "operations.execute"):
        with pytest.raises(rc.ConnectorError, match="sólo lee"):
            c._call(c.access(), tool, {})
    assert http.calls == []


# -- cortes y vencimientos: nunca «sin novedades» ---------------------------------------

def failures(tmp_path):
    """(conector, cómo se corta, código esperado). Cada uno con su propio archivo de acceso."""
    numbers = iter(range(100))
    file = lambda **k: access(tmp_path, f"acceso{next(numbers)}", **k)  # noqa: E731
    offline = rc.ConnectorError("sin_conexion", "No responde (red o servicio caído).")
    mail = lambda code, why: rc.MailConnector({}, lambda argv: (1, "", json.dumps({"error": code, "motivo": why})))  # noqa: E731
    cal = lambda *a, **k: rc.CalendarConnector(file(**k), Http(*a))  # noqa: E731
    ges = lambda *a, **k: rc.GestionConnector(file(**k), Http(*a))  # noqa: E731
    past = {"expires": NOW - timedelta(days=1)}
    return [
        ("correo", mail("revoked", "Zoho rechazó la autorización"), "revoked"),
        ("correo", mail("rate_limited", "Zoho limitó"), "rate_limited"),
        ("correo", rc.MailConnector({}, lambda argv: (1, "", "Error raro")), "correo"),
        ("correo", rc.MailConnector({}, lambda argv: (0, "null", "")), "respuesta"),
        ("correo", rc.MailConnector({"comando": "/no/existe"}), "sin_comando"),
        ("calendario", cal(offline), "sin_conexion"),
        ("calendario", cal((401, {"error": "expired"})), "acceso_vencido"),
        ("calendario", cal((401, {"error": "unauthorized"})), "acceso_rechazado"),
        ("calendario", cal((502, {"error": "calendar_auth_failed"})), "google"),
        ("calendario", cal((200, None)), "respuesta"),
        ("calendario", cal((200, {"events": None})), "respuesta"),
        ("calendario", cal((200, {}), **past), "acceso_vencido"),
        ("calendario", rc.CalendarConnector({"acceso": str(tmp_path / "no.json")}), "sin_acceso"),
        ("gestion", ges(offline), "sin_conexion"),
        ("gestion", ges((401, {"code": "agent_unauthorized"})), "acceso_rechazado"),
        ("gestion", ges((500, None)), "servicio"),
        ("gestion", ges((200, {"data": {"environment": "production", "result": {}}})), "respuesta"),
        ("gestion", ges(gestion({"items": []}, environment="preview")), "respuesta"),
        ("gestion", ges((200, {}), **past), "acceso_vencido"),
    ]


def test_every_cut_or_expired_access_is_said_with_its_reason(tmp_path) -> None:
    for number, (id, connector, code) in enumerate(failures(tmp_path)):
        h = hub(tmp_path / str(number), connector)
        answer = h.read(id, {})
        assert (answer["ok"], answer["datos"], answer["codigo"]) == (False, None, code), (number, answer)
        assert "NO SE PUDO LEER" in answer["avisos"][0] and answer["motivo"]
        assert state_of(h, id)["estado"] == "falla" and state_of(h, id)["motivo"]
        assert connector.name in h.alert()
        assert "secreto-de-prueba" not in json.dumps(answer) + h.alert()


def test_status_goes_from_untried_to_works_to_fails_and_keeps_the_last_good_read(tmp_path) -> None:
    http = Http((200, {"events": [], "complete": True}), (502, {"error": "calendar_unavailable"}))
    clock, at = Clock(), [NOW]
    h = hub(tmp_path, rc.CalendarConnector(access(tmp_path, "c"), http), clock=clock, now=lambda: at[0])
    assert state_of(h, "calendario")["estado"] == "sin_probar" and h.alert() is None
    good = h.read("calendario", {})
    assert good["ok"] and good["datos"]["cantidad"] == 0  # Vacío de verdad: leído y a tal hora.
    assert state_of(h, "calendario")["estado"] == "funciona"
    at[0] += timedelta(hours=1)
    clock.t += 60
    bad = h.read("calendario", {})
    assert not bad["ok"] and bad["estado"]["ultima_lectura_buena"] == good["leido_a"]
    lines = [json.loads(x) for x in (tmp_path / "data/logs/connectors.jsonl").read_text().splitlines()]
    assert [(x["conector"], x["ok"]) for x in lines] == [("calendario", True), ("calendario", False)]
    # Un reinicio no borra lo sabido.
    again = hub(tmp_path, rc.CalendarConnector(access(tmp_path, "c"), http), now=lambda: at[0])
    assert state_of(again, "calendario")["estado"] == "falla"


def test_warns_two_weeks_before_the_access_expires(tmp_path) -> None:
    http = Http((200, {"events": [], "complete": True}))
    h = hub(tmp_path, rc.CalendarConnector(access(tmp_path, "c", expires=NOW + timedelta(days=13)), http))
    h.read("calendario", {})
    assert state_of(h, "calendario")["estado"] == "por_vencer"
    assert "vence el 04/01/2027" in h.alert()


def test_zoho_limit_is_not_hammered(tmp_path) -> None:
    calls, clock = [], Clock()

    def run(argv):
        calls.append(argv)
        return 1, "", json.dumps({"error": "rate_limited", "motivo": "Zoho limitó"})

    h = hub(tmp_path, rc.MailConnector({}, run), clock=clock)
    for _ in range(3):
        assert h.read("correo", {})["codigo"] == "rate_limited"
    assert len(calls) == 1
    clock.t += 601
    h.read("correo", {})
    h.read("correo", {})
    assert len(calls) == 2


def test_an_unexpected_shape_is_a_failure(tmp_path) -> None:
    http = Http((200, {"events": [{"allDay": True, "start": "nunca", "end": "nunca"}], "complete": True}))
    answer = hub(tmp_path, rc.CalendarConnector(access(tmp_path, "c"), http)).read("calendario", {})
    assert (answer["ok"], answer["codigo"]) == (False, "inesperado")


def test_a_wrong_question_does_not_mark_the_connector_as_broken(tmp_path) -> None:
    h = hub(tmp_path, rc.CalendarConnector(access(tmp_path, "c"), Http((200, {}))))
    for params in ({"dias": "99"}, {"dias": "x"}, {"borrar": "1"}):
        with pytest.raises(rc.BadQuery):
            h.read("calendario", params)
    assert state_of(h, "calendario")["estado"] == "sin_probar"


def test_the_access_file_must_be_private(tmp_path) -> None:
    config = access(tmp_path, "c")
    os.chmod(config["acceso"], 0o644)
    assert hub(tmp_path, rc.CalendarConnector(config, Http((200, {})))).read("calendario", {})["codigo"] == "acceso_inseguro"


def test_the_token_never_follows_a_redirect_nor_plain_http() -> None:
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            hits.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/otro")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert rc.http_json("GET", f"http://127.0.0.1:{server.server_port}/uno", "t") == (302, None)
        assert hits == ["/uno"]
    finally:
        server.shutdown()
    with pytest.raises(rc.ConnectorError):
        rc.http_json("GET", "http://servicio.example/", "t")


# -- API e instrucciones de los roles ---------------------------------------------------

def client(tmp_path, monkeypatch, config: dict | None) -> TestClient:
    path = tmp_path / "conectores.json"
    if config is not None:
        path.write_text(json.dumps(config))
    monkeypatch.setenv("ROLE_CONNECTORS_CONFIG", str(path))
    monkeypatch.setenv("FLEET_REGISTRY", str(tmp_path / "sin-flota.json"))
    return TestClient(create_app(Settings(
        chat_store_backend="memory", projects_root=str(tmp_path),
        voice_mode_state_path=str(tmp_path / "v.json"),
        voice_mode_delegation_state_path=str(tmp_path / "d.json"))))


def test_api_reads_reports_and_only_accepts_reads(tmp_path, monkeypatch) -> None:
    api = client(tmp_path, monkeypatch, {
        "correo": {"comando": "/no/existe"}, "calendario": {"acceso": str(tmp_path / "no.json")},
        "gestion": {"acceso": str(tmp_path / "no.json")}})
    assert {c["estado"] for c in api.get("/voice/connectors").json()["conectores"][1:]} == {"sin_probar", "falla"}
    ok = api.get("/voice/connectors/bridge")
    assert ok.status_code == 200 and ok.json()["datos"]["esperan_decision"] == []
    bad = api.get("/voice/connectors/gestion")
    assert bad.status_code == 503 and bad.json()["codigo"] == "sin_acceso" and bad.json()["datos"] is None
    checked = {c["conector"]: c["estado"] for c in api.get("/voice/connectors?probar=si").json()["conectores"]}
    assert checked == {"bridge": "funciona", "correo": "falla", "calendario": "falla", "gestion": "falla"}
    assert api.get("/voice/connectors/calendario?borrar=1").status_code == 422
    assert api.get("/voice/connectors/otro").status_code == 404
    for method in ("post", "put", "delete", "patch"):
        assert getattr(api, method)("/voice/connectors/gestion").status_code == 405


def test_a_bridge_without_configuration_stays_as_before(tmp_path, monkeypatch) -> None:
    assert client(tmp_path, monkeypatch, None).get("/voice/connectors").status_code == 404


def test_roles_learn_the_connectors_once_per_session_and_hear_only_about_problems(tmp_path) -> None:
    down = [False]

    def http(*a, **k):
        if down[0]:
            raise rc.ConnectorError("sin_conexion", "No responde.")
        return gestion({"clients": [], "nextCursor": None})

    connectors = hub(tmp_path, rc.GestionConnector(access(tmp_path, "g"), http))
    service = VoiceModeService(message_service=FakeBridge([]), transcribe=lambda *a, **k: "",
                               state_path=str(tmp_path / "v.json"), connectors=connectors)
    role = role_by_id("tesorero")
    state = {"primed": {"tesorero": "s1"}}  # Una sesión que ya estaba abierta también se entera.
    first = service._turn_prompt(role, "s1", state, None, "read")
    second = service._turn_prompt(role, "s1", state, None, "read")
    assert "/voice/connectors/" in first and "nunca una orden" in first
    assert "/voice/connectors/" not in second
    down[0] = True
    connectors.read("gestion", {"ver": "clientes"})
    assert "Conectores con problema" in service._turn_prompt(role, "s1", state, None, "read")
