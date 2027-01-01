"""Un caso por conector con el conector de verdad y su fuente simulada: base, novedad, repetida, sin cambios y caída."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from backend.app.application.services import role_connectors as rc
from backend.app.application.services import role_connectors_extra as extra
from backend.app.application.services.role_connectors_ops import OPS_CONNECTORS, PendingConnector
from backend.app.application.services.role_connectors_gcloud import GoogleCloudConnector
from backend.app.application.services.role_expenses import ExpensesConnector
from backend.app.novelties.adapters import ADAPTERS, NO_NEWS
from backend.app.novelties.detector import DEFAULTS, Detector
from backend.app.novelties.interpreter import Usage
from backend.app.novelties.model import clean

NOW = datetime(2026, 12, 22, 18, 0, tzinfo=timezone.utc)  # Martes, 15:00 en Argentina.
NATIVE = {"bridge", "correo", "calendario", "gestion"}
at = lambda **k: (NOW + timedelta(**k)).isoformat()  # noqa: E731


def test_every_connector_has_an_adapter_or_says_why_not():
    connectors = NATIVE | {c.id for c in (*OPS_CONNECTORS, *extra.EXTRA_CONNECTORS, GoogleCloudConnector, ExpensesConnector)}
    adapters = [a.id for a in ADAPTERS]
    assert len(adapters) == len(set(adapters))
    missing = connectors - set(adapters) - set(NO_NEWS)
    assert not missing, f"Agregá su adaptador o explicá en NO_NEWS por qué no tiene novedades: {missing}"
    assert not set(NO_NEWS) & set(adapters)
    assert set(CASES) == set(adapters), "Cada adaptador necesita su caso de prueba."


class Fake:
    """Un conector con la forma de respuesta del real."""

    def __init__(self, id: str, data: dict, warnings: list[str] | None = None) -> None:
        self.id = self.name = id
        self.data, self.warnings, self.error = data, warnings or [], None
        self.asked: list[dict] = []

    def read(self, params):
        self.asked.append(params)
        if self.error:
            raise self.error
        data = self.data[params["ver"]] if self.id == "meta" else self.data
        return rc.Reading(self.id, json.loads(json.dumps(data)), list(self.warnings))


def web(cls, answers: dict, **config):
    """El conector real contra respuestas simuladas de su servicio. Falla si pide otra cosa."""
    def get(url, _headers):
        for piece, body in answers.items():
            if piece in url:
                if isinstance(body, int):
                    return body, {}
                return 200, body
        raise AssertionError(f"Pidió algo no previsto: {url}")
    connector = cls(config, get=get, now=lambda: NOW)
    connector.access = lambda: {"token": "x", "origin": "https://nienfos.example"}
    connector.answers = answers
    if isinstance(connector, extra.GoogleReader):
        connector._form = lambda *_: (200, {"access_token": "t", "scope": connector.SCOPE})
    return connector


class Shell(extra.GroupsConnector):
    def __init__(self, rows):
        self.rows, self.up = rows, True
        super().__init__({}, run=lambda *_: (0, json.dumps({"rows": self.rows, "total": len(self.rows), "connection": "connected"})) if self.up else (255, ""))


def grupo(id, text, **more):
    return {"message_id": id, "group_id": "g1", "group_subject": "Panadería web", "push_name": "Carla", "sender_role": "cliente", "kind": "text",
            "text": text, "received_at": at(minutes=-1), "whatsapp_timestamp": at(minutes=-1)} | more


def mp(id, **more):
    return {"id": id, "operation_type": "regular_payment", "status": "approved", "transaction_amount": 1000, "currency_id": "ARS", "description": "Abono",
            "collector_id": 7, "payer": {"id": 9}, "date_created": at(minutes=-3), "date_approved": at(minutes=-3), "date_last_updated": at(minutes=-3)} | more


class Expo(extra.ExpoConnector):
    def __init__(self, builds):
        self.builds = builds
        super().__init__({}, post=self._answer, now=lambda: NOW)
        self.access = lambda: {"token": "x"}

    def _answer(self, *_a):
        return 200, {"data": {"meActor": {"accounts": [{"apps": [{"name": "polo", "builds": self.builds}]}]}}}


def paypal(disputes):
    connector = extra.PayPalConnector({}, get=lambda url, _h: (200, {"items": disputes}) if "disputes" in url else (403, {}),
                                      enter=lambda *_: (200, {"access_token": "t"}), now=lambda: NOW)
    connector.access = lambda: {"token": "x", "client_id": "c"}
    connector.disputes = disputes
    return connector


def put(target, key, value):
    return lambda: target.__setitem__(key, value)


def case_bridge():
    f = Fake("bridge", {"esperan_decision": [], "en_curso": [], "detenidas": [], "otros_resultados_sin_ver": []})
    row = {"id": "e1", "proyecto": "Polo", "rol": "ingeniera", "hora": at(hours=-13), "pregunta": "¿Pasa a QA?", "sin_ver": True}
    return f, lambda: f.data["esperan_decision"].append(row), "Polo espera tu decisión", "normal"


def case_correo():
    f = Fake("correo", {"correos": [{"id": "1-1", "de": "Ana <ana@cliente.com>", "asunto": "viejo", "resumen": "", "hora": at(hours=-3)}]})
    new = {"id": "1-2", "de": "Ana <ana@cliente.com>", "asunto": "Presupuesto", "resumen": "cuánto sale?", "hora": at()}
    return f, lambda: f.data["correos"].append(new), "Ana mandó un mail: Presupuesto", "normal"


def case_calendario():
    f = Fake("calendario", {"eventos": []})
    e = {"id": "ev1", "titulo": "Demo Orilla", "desde": at(days=5), "hasta": at(days=5, hours=1), "dia_completo": False, "invitados": [], "actualizado": at()}
    return f, lambda: f.data["eventos"].append(e), "Evento nuevo: Demo Orilla, el domingo 27/12 a las 15:00", "normal"


def case_gestion():
    f = Fake("gestion", {"vencidos": [], "por_vencer": [], "previstos_pasados_sin_emitir": []})
    r = {"cliente": "Panadería", "concepto": "Abono", "vence": "2026-12-23", "importe": "ARS 10.000,00"}
    return f, lambda: f.data["por_vencer"].append(r), "El miércoles 23/12 vence ARS 10.000,00 de Panadería", "normal"


def case_mercadopago():
    rows = [mp(1)]
    f = web(extra.MercadoPagoConnector, {"/users/me": {"id": 7}, "/v1/payments/search": {"results": rows, "paging": {"total": 1}}})
    return f, lambda: (rows.append(mp(2, transaction_amount=2500)), f.answers["/v1/payments/search"]["paging"].update(total=2)), \
        "Entró un cobro de ARS 2.500,00 por Mercado Pago", "normal"


def case_whop():
    rows: list = []
    f = web(extra.WhopConnector, {"whop": {"data": rows, "pagination": {}}})
    p = {"id": "p1", "status": "paid", "final_amount": 12, "currency": "usd", "paid_at": int(NOW.timestamp()), "created_at": int(NOW.timestamp())}
    return f, lambda: rows.append(p), "Tarjeta (Whop): USD 12,00 cobrado", "normal"


def case_paypal():
    f = paypal([])
    d = {"dispute_id": "D1", "status": "OPEN", "dispute_amount": {"value": "12", "currency_code": "USD"}, "seller_response_due_date": at(days=5), "update_time": at()}
    return f, lambda: f.disputes.append(d), "Reclamo de PayPal por USD 12,00", "urgente"


def case_apps():
    f = Fake("apps", {"alertas_abiertas": []})
    a = {"app": "Polo", "servicio": "polo-prod", "ambiente": "prod", "que": "No responde", "gravedad": "crítica", "desde": at()}
    return f, lambda: f.data["alertas_abiertas"].append(a), "Polo: No responde", "urgente"


def case_github():
    f = Fake("github", {"repos": [{"repo": "polo", "fallas": []}], "pr_abiertos": []})
    r = {"tarea": "ci", "rama": "main", "hora": at(), "enlace": "https://github.com/x/1"}
    return f, lambda: f.data["repos"][0]["fallas"].append(r), "Falló una comprobación automática en polo, rama main", "normal"


def case_cloudflare():
    f = Fake("cloudflare", {"publicaron": []})
    return f, lambda: f.data["publicaron"].append({"servicio": "polo-prod", "ultima": {"hora": at()}}), "Se publicó polo-prod", "registro"


def case_servicios():
    f = Fake("servicios", {"equipos": [{"equipo": "batata", "estado": "encendida"}], "problemas": []})
    return f, lambda: f.data["equipos"].__setitem__(0, {"equipo": "batata", "estado": "apagada o sin conexión"}), "Batata está apagada", "normal"


def case_claude():
    f = Fake("claude", {"limites": [{"que": "semana", "usado_porcentaje": 40, "se_reinicia": at(days=2)}]})
    return f, lambda: f.data["limites"][0].update(usado_porcentaje=83), "Claude va por el 83% de «semana»", "normal"


def case_drive():
    f = Fake("drive", {"archivos": []})
    a = {"id": "d1", "nombre": "Reunión Panadería", "tipo": "documento", "modificado": at(), "nuevo": True}
    return f, lambda: f.data["archivos"].append(a), "En Drive se agregó «Reunión Panadería»", "normal"


def case_tiendas():
    f = Fake("tiendas", {"apple": [{"app": "Polo", "versiones": [{"version": "1.2", "estado": "en revisión"}]}], "google": []})
    return f, lambda: f.data["apple"][0]["versiones"][0].update(estado="RECHAZADA"), "Apple: Polo 1.2 está rechazada", "urgente"


def case_meta():
    f = Fake("meta", {"numero": {"plantillas": [{"nombre": "recordatorio_reunion", "estado": "PENDING"}], "numeros": []}, "instagram": {"ultimas": []}})
    return f, lambda: f.data["numero"]["plantillas"][0].update(estado="APPROVED"), "Meta: la plantilla «recordatorio reunion» está aprobada", "normal"


def case_whatsapp():
    f = Fake("whatsapp", {"chats": []})
    c = {"id": "c1", "nombre": "Pedro", "ultimo_mensaje": at(), "lo_escribio": "el contacto", "atiende": "una persona", "texto": "hola, me pasás el precio?"}
    return f, lambda: f.data["chats"].append(c), "Pedro (contacto nuevo) escribió al WhatsApp de Nienfos", "normal"


def case_grupos():
    f = Shell([grupo("m1", "viejo")])
    return f, lambda: f.rows.append(grupo("m2", "no puedo entrar al panel")), "Carla escribió en el grupo Panadería web", "normal"


def case_reuniones():
    f = Fake("reuniones", {"entregas": []})
    return f, lambda: f.data["entregas"].append({"id": "r1", "proyecto": None, "estado": "unmatched_project", "error": False}), "Una grabación de reunión quedó sin procesar", "normal"


def case_relevamientos():
    run = lambda *_: (0, json.dumps({"rows": f.rows, "total": len(f.rows)}))  # noqa: E731
    f = extra.MeetingNotesConnector({}, run=lambda *a: run(*a))
    f.rows = []
    return f, lambda: f.rows.append({"id": "polo/20261222-1", "proyecto": "polo", "titulo": "Resumen — Reunión Polo × Nienfos", "hora": at(minutes=-5),
                                     "secciones": {"acuerdos": "- Nienfos manda el presupuesto el viernes."}}), "Resumen listo: Reunión Polo × Nienfos", "registro"


def house(notices, **more):
    """Lo que imprime el robot de la Lenovo. Datos inventados."""
    return {"corrida": at(minutes=-5), "pausado": False, "situacion": {"todo_pago": False, "texto": "Falta pagar 1.", "impagas": [], "sin_leer": []},
            "resumen": {"mes": "2026-12"}, "cuentas": [{"servicio": "AySA", "domicilio": "Calle Falsa 100", "leida": at(minutes=-5)}], "avisos": notices} | more


def notice(key, title, level="normal", **more):
    return {"clave": key, "nivel": level, "titulo": title, "detalle": "Figura impaga.", "fecha": at()} | more


def case_servicioscasa():
    notices = [notice("nueva|1001|A1", "Llegó la factura de AySA de Calle Falsa 100: $1.000,50, vence el lunes 18/1", base=True)]
    f = extra.HouseBillsConnector({}, run=lambda *_: (0, json.dumps(house(notices))), now=lambda: NOW)
    return f, lambda: notices.append(notice("vence|1001|A1", "Vence el lunes 18/1 AySA de Calle Falsa 100: $1.000,50", "urgente")), "Vence el lunes 18/1 AySA", "urgente"


def case_dominios():
    event = {"eventAction": "expiration", "eventDate": at(days=90)}
    f = web(extra.DomainsConnector, {"nienfos.com": {"events": [event]}}, lista=["nienfos.com"])
    return f, put(event, "eventDate", at(days=6, hours=1)), "El dominio nienfos.com vence en 6 días", "urgente"


def case_elevenlabs():
    body = {"tier": "starter", "status": "active", "character_count": 10, "character_limit": 100, "next_character_count_reset_unix": int(NOW.timestamp()) + 9000}
    return web(extra.ElevenLabsConnector, {"elevenlabs": body}), put(body, "character_count", 85), "ElevenLabs va por el 85% del plan", "normal"


def case_expo():
    f = Expo([])
    b = {"id": "b1", "platform": "IOS", "status": "ERRORED", "createdAt": at()}
    return f, lambda: f.builds.append(b), "Compilación de polo", "normal"


def case_searchconsole():
    maps = {"errors": "0", "warnings": "0"}
    f = web(extra.SearchConsoleConnector, {"/sitemaps": {"sitemap": [maps]}, "/sites": {"siteEntry": [{"siteUrl": "https://nienfos.com/", "permissionLevel": "siteOwner"}]}})
    f._post = lambda *_: (200, {"rows": []})
    return f, put(maps, "errors", "3"), "Google encontró 3 errores en el mapa de nienfos.com", "normal"


def googlecloud(**more):
    p = {"id": "nienfos-x", "nombre": "Nienfos X", "estado": "activo", "facturacion_activa": False,
         "avisos": {"pedidos": 200, "aceptados": 200, "fallas": 0, "telefonos_dados_de_baja": 0}} | more
    return Fake("googlecloud", {"dias": 7, "proyectos": [p]}), p


def case_googlecloud():
    f, p = googlecloud()
    return f, put(p, "estado", "pedido de borrado"), "Google Cloud: el proyecto Nienfos X está pedido de borrado", "urgente"


def test_google_cloud_tells_billing_and_push_failures_but_never_an_unread_value(tmp_path):
    f, p = googlecloud()
    sent: list = []
    d = detector(tmp_path, f, [NOW], sent)
    d.poll("googlecloud")
    p |= {"facturacion_activa": None, "avisos": None}  # No se pudo leer: no es un cambio.
    d.poll("googlecloud")
    p |= {"facturacion_activa": False, "avisos": {"pedidos": 200, "aceptados": 120, "fallas": 4, "telefonos_dados_de_baja": 76}}
    d.poll("googlecloud")
    assert not [i for s in sent for i in s["items"]]
    p |= {"facturacion_activa": True, "avisos": {"pedidos": 200, "aceptados": 150, "fallas": 50, "telefonos_dados_de_baja": 0}}
    d.poll("googlecloud")
    assert sorted(i["title"] for s in sent for i in s["items"]) == [
        "Fallan avisos al teléfono en Nienfos X: 50 de 200 en 7 días", "Google Cloud: Nienfos X tiene la facturación activa: puede cobrar"]


def case_zeptomail():
    rows: list = []
    f = web(extra.ZeptoMailConnector, {"is_hb": {"data": {"logs": rows}}, "is_sb": {"data": {"logs": []}}, "is_mailfailure": {"data": {"logs": []}}, "/v1.1/email": {"data": {"logs": []}}},
            credito={"quedaban": 7000, "visto": at(hours=-1)})
    f._form = lambda *_: (200, {"access_token": "t", "scope": "Zeptomail.email.READ"})
    return f, lambda: rows.append({"email_info": {"email_reference": "z1", "from": {"name": "Polo"}, "subject": "Turno", "processed_time": at()}}), "Rebotó un correo de Polo", "normal"


def case_gastos():
    month = lambda m: {"mes": m, "cierra": True, "nienfos": "USD 121,50"}  # noqa: E731
    f = Fake("gastos", {"resumenes": [month("2026-10")], "dudosos": [{}, {}]})
    return f, lambda: f.data["resumenes"].append(month("2026-11")), "Llegó el resumen de la tarjeta: Nienfos gastó USD 121,50; 2 gastos", "normal"


def case_anthropic():
    rows = [{"starting_at": "2026-12-2%dT00:00:00Z" % d, "results": [{"amount": "100"}]} for d in (0, 1)]
    return web(extra.AnthropicConnector, {"cost_report": {"data": rows}}), lambda: rows.append(
        {"starting_at": "2026-12-22T00:00:00Z", "results": [{"amount": "900"}]}), "La API de Anthropic gastó USD 9.00 el 22/12", "normal"


def case_mercadolibre():
    q: list = []
    return web(extra.MercadoLibreConnector, {"/users/me": {"id": 1}, "questions": {"questions": q}, "orders": {"results": []}}), lambda: q.append(
        {"id": 5, "item_id": "MLA1", "text": "¿tenés stock?", "date_created": at()}), "Una pregunta nueva en Mercado Libre", "normal"


def case_facebook():
    chats: list = []
    return web(extra.FacebookConnector, {"/feed": {"data": []}, "/conversations": {"data": chats}}), lambda: chats.append(
        {"id": "t1", "updated_time": "2026-12-22T18:00:00+0000", "unread_count": 1, "snippet": "hola", "participants": {"data": [{"name": "Rosa"}]}}), \
        "Rosa escribió por Facebook", "normal"


def case_web():
    rows: list = []
    return web(extra.WebConnector, {"/api/equipo/consultas": {"items": rows}}), lambda: rows.append(
        {"id": 1, "name": "Juan", "channel": "formulario", "text": "quiero una app", "at": at()}), "Juan consultó por nienfos.com", "normal"


def case_bancos():
    f = Fake("bancos", {"movimientos": []})
    m = {"id": "x|1", "banco": "galicia", "concepto": "Transferencia", "sentido": "entró", "importe": "ARS 5,00"}
    return f, lambda: f.data["movimientos"].append(m), "Banco galicia: entró ARS 5,00", "normal"


CASES = {name[5:]: value for name, value in list(globals().items()) if name.startswith("case_")}


def detector(tmp_path, connector, clock, sent, model=None, config=None):
    adapter = next(a for a in ADAPTERS if a.id == connector.id)()
    return Detector([connector], sent.append, path=tmp_path / "d.sqlite3", config=lambda: {**DEFAULTS, **(config or {})}, model=model,
                    adapters=[adapter], now=lambda: clock[0])


@pytest.mark.parametrize("id", sorted(CASES))
def test_news_repeated_quiet_down_and_restart(id, tmp_path):
    connector, happen, title, level = CASES[id]()
    clock, sent, calls = [NOW], [], []
    # El modelo no contesta. Una reunión se espera hasta poder leerla (se prueba aparte), así que ahí sí contesta.
    answer = '[{"n": 1, "resumen": "x", "tema": "reunion", "importancia": "media"}]' if id == "relevamientos" else None
    model = lambda *a: (calls.append(a), (answer, Usage(1, 1, 1)))[1]  # noqa: E731
    make = lambda: detector(tmp_path, connector, clock, sent, model)  # noqa: E731
    news = lambda: [i for s in sent for i in s["items"]]  # noqa: E731
    d = make()
    first = d.poll(id)
    assert first["base"] and not news()  # La primera pasada sólo fija el punto de partida.
    for _ in range(3):
        d.poll(id)
    assert not news() and not calls  # Sin novedades: nada que contar y cero llamadas al modelo.

    happen()
    # Se corta justo al entregar: no se pierde y no se anota como vista.
    broken = Detector([connector], lambda _b: 1 / 0, path=tmp_path / "d.sqlite3", adapters=[next(a for a in ADAPTERS if a.id == id)()],
                      now=lambda: clock[0])
    assert broken.poll(id)["entregado"] is False
    d = make()  # Reinicio.
    d.poll(id)
    found = [i for i in news() if i["title"].startswith(title)]
    assert len(found) == 1, [i["title"] for i in news()]
    assert found[0]["level"] == level
    count, spent = len(news()), len(calls)
    make().poll(id)
    d.poll(id)
    assert len(news()) == count and len(calls) == spent  # No se repite ni con otro reinicio.

    before = len(sent)
    connector.read = lambda _p: (_ for _ in ()).throw(rc.ConnectorError("sin_conexion", "No responde."))
    if hasattr(connector, "news"):
        connector.news = connector.read
    waits = [d.poll(id)["espera"] for _ in range(3)]
    assert waits[0] < waits[1] <= waits[2] or waits[0] >= 6 * 3600  # Espera cada vez más.
    assert len(sent) == before  # Todavía no molesta por un corte corto...
    clock[0] += timedelta(hours=1)
    d.poll(id)
    d.poll(id)
    down = [i for s in sent[before:] for i in s["items"]]
    assert [i["title"].startswith("No puedo leer") for i in down] == [True]  # ...y avisa una sola vez.
    assert d.status()["fuentes"][0]["estado"] == "falla"


@pytest.mark.parametrize("code,told", [("acceso_vencido", 1), ("rate_limited", 0), ("falta_conectar", 0)])
def test_expired_access_quota_and_missing_permission(code, told, tmp_path):
    connector = Fake("apps", {"alertas_abiertas": []})
    sent: list = []
    d = detector(tmp_path, connector, [NOW], sent)
    connector.error = rc.ConnectorError(code, "Motivo.")
    out = [d.poll("apps") for _ in range(2)]
    assert len(sent) == told
    assert code != "rate_limited" or out[0]["espera"] >= 600
    assert d.status()["fuentes"][0]["estado"] == ("falta_conectar" if code == "falta_conectar" else "falla")


def test_turns_on_by_itself_when_the_permission_arrives(tmp_path):
    sent, clock = [], [NOW]
    waiting = PendingConnector("whatsapp", "WhatsApp", "Falta el permiso.")
    d = detector(tmp_path, waiting, clock, sent)
    assert d.due() == [] and d.status()["fuentes"][0]["estado"] == "falta_conectar"
    d = detector(tmp_path, CASES["whatsapp"]()[0], clock, sent)
    assert d.due() == ["whatsapp"] and d.poll("whatsapp")["base"]


def test_switches_turn_everything_or_one_source_off(tmp_path):
    connector, *_ = CASES["apps"]()
    assert detector(tmp_path, connector, [NOW], [], config={"activo": False}).due() == []
    assert detector(tmp_path, connector, [NOW], [], config={"apagados": ["apps"]}).due() == []
    assert detector(tmp_path, connector, [NOW], []).due() == ["apps"]


def test_a_cut_list_is_reported_and_never_closes_what_was_missing(tmp_path):
    sent: list = []
    connector = Fake("grupos", {"mensajes": []}, ["Hay 400 mensajes: se muestran los 300 más nuevos."])
    d = detector(tmp_path, connector, [NOW], sent)
    d.poll("grupos")
    assert sent == [] and d.status()["fuentes"][0]["estado"] == "parcial"


def test_own_purchases_are_never_told_as_income(tmp_path):
    rows = [mp(1)]
    f = web(extra.MercadoPagoConnector, {"/users/me": {"id": 7}, "/v1/payments/search": {"results": rows, "paging": {"total": 3}}})
    sent: list = []
    d = detector(tmp_path, f, [NOW], sent)
    d.poll("mercadopago")
    rows += [mp(2, payer={"id": 7}, collector_id=99), mp(1, status="refunded")]
    d.poll("mercadopago")
    got = {i["title"]: i["level"] for s in sent for i in s["items"]}
    assert got == {"Un pago o compra tuya en Mercado Pago": "registro", "Mercado Pago: un cobro de ARS 1.000,00 quedó devuelto": "urgente"}


def test_calendar_reminds_moves_and_cancels(tmp_path):
    clock, sent = [NOW], []
    e = {"id": "e", "titulo": "Demo", "desde": at(minutes=90), "hasta": at(minutes=120), "dia_completo": False, "actualizado": at(),
         "invitados": [{"name": "Luz", "response": "needsAction"}]}
    f = Fake("calendario", {"eventos": [e]})
    d = detector(tmp_path, f, clock, sent)
    d.poll("calendario")
    titles = lambda: [i["title"] for s in sent for i in s["items"]]  # noqa: E731
    assert titles() == ["Luz todavía no respondió la invitación a Demo, el martes 22/12 a las 16:30", "Para Demo, el martes 22/12 a las 16:30"]
    assert [o["title"] for o in sent[-1]["open"]] == ["Demo, el martes 22/12 a las 16:30", "Luz no respondió la invitación a Demo"]
    clock[0] += timedelta(minutes=65)
    d.poll("calendario")
    d.poll("calendario")
    assert titles().count("Demo empieza a las 16:30") == 1
    e["desde"] = at(hours=5)
    d.poll("calendario")
    assert any(t.startswith("Cambió de horario: Demo, pasó a el martes 22/12 a las 20:00") for t in titles())
    f.data["eventos"].clear()
    d.poll("calendario")
    assert titles()[-1] == "Se canceló: Demo (el martes 22/12 a las 20:00)"


@pytest.mark.parametrize("sender,subject,level,fact,verified", [
    ("Meta <noreply@developers.facebook.com>", "Tu app fue aprobada", "normal", "meta.revision", True),
    ("Meta <noreply@meta-aprobaciones.com>", "Tu app fue aprobada", "registro", None, False),
    ("Meta <noreply@facebook.com.estafa.ru>", "Tu app fue aprobada", "registro", None, False),
    ("Meta <noreply@developers.facebook.com>", "Tu app se envió correctamente y está pendiente de revisión", "registro", None, False),
    ("Apple <no_reply@email.apple.com>", "Your app has been rejected", "urgente", None, True),
    ("Google <no-reply@accounts.google.com>", "Alerta de seguridad", "urgente", None, False),
    ("Google <no-reply@accounts.google.com>", "Tu código de verificación es 445566", "registro", None, False),
    ("Prueba <avisos@nienfos.com>", "Bienvenido a la app", "registro", None, False),
    ("Tienda <newsletter@tienda.com>", "Rebajas", "registro", None, False)])
def test_mail_rules(sender, subject, level, fact, verified, tmp_path):
    from backend.app.novelties.adapters import Mail
    f, sent = Fake("correo", {"correos": [{"id": "0", "de": "a@b.com", "asunto": "x", "resumen": "", "hora": at()}]}), []
    d = Detector([f], sent.append, path=tmp_path / "d", adapters=[Mail(lambda _id: True)], now=lambda: NOW)
    d.poll("correo")
    f.data["correos"].append({"id": "1", "de": sender, "asunto": subject, "resumen": "", "hora": at()})
    d.poll("correo")
    [i] = [i for s in sent for i in s["items"]]
    assert (i["level"], i["fact"], i["verified"]) == (level, fact, verified)
    assert "445566" not in json.dumps(sent)


def test_the_same_alert_with_another_measure_is_not_news(tmp_path):
    """Encontrado en el ensayo real: «tarda 6.6 s» y después «tarda 27.6 s» se contaban como dos alertas."""
    alert = {"app": "Polo", "servicio": "polo-prod", "ambiente": "prod", "que": "el 1% más lento tarda 6.6 s (64 pedidos)",
             "gravedad": "crítica", "desde": at()}
    connector, clock, sent = Fake("apps", {"alertas_abiertas": []}), [NOW], []
    d = detector(tmp_path, connector, clock, sent)
    d.poll("apps")
    connector.data["alertas_abiertas"] = [alert]
    for minute, what in ((5, "tarda 6.6 s (64 pedidos)"), (10, "tarda 27.6 s (62 pedidos)"), (15, "tarda 5.7 s (9 pedidos)")):
        clock[0] = NOW + timedelta(minutes=minute)
        alert["que"] = f"el 1% más lento {what}"
        d.poll("apps")
    news = [i for s in sent for i in s["items"]]
    assert len(news) == 1 and news[0]["level"] == "normal"


def test_a_check_that_stays_red_is_told_once_and_stays_pending(tmp_path):
    """Encontrado en el ensayo real: una rama en rojo hace días avisaba con cada cambio subido."""
    fail = lambda n, m: {"tarea": "ci", "rama": "main", "hora": at(minutes=m), "enlace": f"https://github.com/x/{n}"}  # noqa: E731
    connector, clock, sent = Fake("github", {"repos": [{"repo": "polo", "fallas": []}], "pr_abiertos": []}), [NOW], []
    d = detector(tmp_path, connector, clock, sent)
    d.poll("github")
    for n in (1, 2, 3):
        clock[0] = NOW + timedelta(minutes=40 * n)
        connector.data["repos"][0]["fallas"].insert(0, fail(n, 40 * n - 1))
        d.poll("github")
    assert [i["level"] for s in sent for i in s["items"]] == ["normal", "registro", "registro"]
    assert len(sent[-1]["open"]) == 1


def test_a_check_that_recovered_is_no_longer_pending_and_breaking_again_is_news(tmp_path):
    """Pasó el 23/12: main de nienfos-platform ya estaba en verde y seguía figurando «sigue fallando»."""
    fail = lambda n, m: {"tarea": "ci", "rama": "main", "hora": at(minutes=m), "enlace": f"https://github.com/x/{n}", "despues_anduvo": False}  # noqa: E731
    connector, clock, sent = Fake("github", {"repos": [{"repo": "polo", "fallas": []}], "pr_abiertos": []}), [NOW], []
    d = detector(tmp_path, connector, clock, sent)
    failures = connector.data["repos"][0]["fallas"]

    def poll(minute):
        clock[0] = NOW + timedelta(minutes=minute)
        d.poll("github")
        return sent[-1]["open"]

    poll(0)
    failures.insert(0, fail(1, 39))
    poll(40)
    failures.insert(0, fail(2, 79))
    assert len(poll(80)) == 1
    for f in failures:
        f["despues_anduvo"] = True
    assert poll(120) == []
    failures.insert(0, fail(3, 159))
    assert poll(160) == []
    assert [i["level"] for s in sent for i in s["items"]] == ["normal", "registro", "normal"]


def test_a_check_that_never_started_is_not_a_failure_and_a_real_one_names_its_step(tmp_path):
    """29/12: 245 de 248 «failure» de main eran de la facturación de GitHub: no habían probado nada y tapaban las 3 de verdad."""
    run = lambda n, m, **more: {"tarea": "ci", "rama": "main", "hora": at(minutes=m), "enlace": f"https://github.com/x/{n}", "despues_anduvo": False} | more  # noqa: E731
    connector, clock, sent = Fake("github", {"repos": [{"repo": "polo", "fallas": []}], "pr_abiertos": []}), [NOW], []
    d = detector(tmp_path, connector, clock, sent)
    d.poll("github")
    failures = connector.data["repos"][0]["fallas"]
    failures[:0] = [run(2, 38, no_arranco=True), run(1, 37, no_arranco=True)]
    clock[0] = NOW + timedelta(minutes=40)
    d.poll("github")
    assert not [i for s in sent for i in s["items"]] and not any(s["open"] for s in sent)
    failures[:0] = [run(4, 79, paso="npm test"), run(3, 78, paso="npm test")]
    clock[0] = NOW + timedelta(minutes=80)
    d.poll("github")
    assert [i["title"] for i in sent[-1]["items"] if i["level"] == "normal"] == ["Falló una comprobación automática en polo, rama main, en el paso «npm test» (2 veces)"]
    assert len(sent[-1]["open"]) == 1


@pytest.mark.parametrize("warning, left", [
    ("polo: hubo más de 100 movimientos, se muestran los últimos.", 0), ("Hay 60 PR abiertos: se muestran 50.", 0),
    ("No pude leer los datos de: fallas de polo.", 1), ("Hubo cambios en 25 repos: se muestran los 20 más recientes.", 1)])
def test_a_busy_repo_does_not_keep_a_fixed_check_pending(tmp_path, warning, left):
    """Pasó el 23/12 con el arreglo ya instalado: el aviso de «más de 100 movimientos» hacía conservar lo viejo para siempre."""
    runs = [{"tarea": "ci", "rama": "main", "hora": at(minutes=m), "enlace": f"https://github.com/x/{m}", "despues_anduvo": False} for m in (-9, -5)]
    connector, clock, sent = Fake("github", {"repos": [{"repo": "polo", "fallas": runs}], "pr_abiertos": []}), [NOW], []
    d = detector(tmp_path, connector, clock, sent)
    d.poll("github")
    pending = sent[-1]["open"]
    assert len(pending) == 1
    connector.data["repos"][0]["fallas"], connector.warnings = [], [warning]
    clock[0] = NOW + timedelta(minutes=40)
    d.poll("github")
    kept = pending if sent[-1]["open"] is None else sent[-1]["open"]
    assert len(kept) == left


def test_a_new_whatsapp_contact_is_one_line(tmp_path):
    connector, happen, title, _ = CASES["whatsapp"]()
    clock, sent = [NOW], []
    d = detector(tmp_path, connector, clock, sent)
    d.poll("whatsapp")
    happen()
    clock[0] = NOW + timedelta(minutes=5)
    d.poll("whatsapp")
    assert [i["title"] for s in sent for i in s["items"] if i["level"] != "registro"] == [title]


class Chats(Fake):
    """La lista trae sólo el último mensaje de cada chat; «ver=chat» trae la conversación, como el conector real."""

    def __init__(self):
        super().__init__("whatsapp", {})
        self.talks: dict[str, list] = {}
        self.names: dict[str, str] = {}

    def write(self, id, text, when, by="el contacto"):
        self.talks.setdefault(id, []).append({"hora": when.isoformat(), "de": by, "texto": text})

    def read(self, params):
        if params.get("ver") == "chat":
            self.data = {"mensajes": self.talks[params["chat"]]}
        else:
            self.data = {"chats": [{"id": id, "nombre": self.names.get(id), "ultimo_mensaje": m[-1]["hora"], "lo_escribio": m[-1]["de"],
                                    "texto": m[-1]["texto"], "atiende": "una persona"} for id, m in self.talks.items()]}
        return super().read(params)

    @property
    def opened(self):
        return [p["chat"] for p in self.asked if p.get("ver") == "chat"]


def whatsapp_day(tmp_path, chats, clock, sent):
    """Una pasada enseguida y otra pasadas las cuatro horas. Devuelve lo que se avisa, lo que queda en el registro y lo abierto."""
    d = detector(tmp_path, chats, clock, sent)
    start = len(sent)
    for wait in (timedelta(minutes=2), timedelta(hours=5)):
        clock[0] += wait
        assert "error" not in d.poll("whatsapp")
    items = [i for s in sent[start:] for i in s["items"]]
    return ([i["title"] for i in items if i["level"] != "registro"], [i["title"] for i in items if i["level"] == "registro"],
            [o["title"] for o in sent[-1]["open"]])


def test_an_automatic_whatsapp_without_content_stays_in_the_log(tmp_path):
    chats, clock, sent = Chats(), [NOW], []
    detector(tmp_path, chats, clock, sent).poll("whatsapp")
    chats.write("movi", "[unsupported]", clock[0])
    told, logged, opened = whatsapp_day(tmp_path, chats, clock, sent)
    assert (told, len(logged), opened) == ([], 1, [])
    # Dos días después manda otro: tampoco. Y el chat se abre una vez por mensaje, no en cada pasada.
    clock[0] += timedelta(days=2)
    chats.write("movi", "Hola, soy el asistente", clock[0], "asistente")
    chats.write("movi", "[unsupported]", clock[0])
    told, logged, opened = whatsapp_day(tmp_path, chats, clock, sent)
    assert (told, len(logged), opened, chats.opened) == ([], 1, [], ["movi", "movi"])
    # Ese mismo número escribe algo legible: es un contacto nuevo y espera respuesta.
    chats.write("movi", "Hola, quiero una web", clock[0])
    told, _, opened = whatsapp_day(tmp_path, chats, clock, sent)
    assert told == ["Un número sin nombre (contacto nuevo) escribió al WhatsApp de Nienfos", "Un número sin nombre sigue sin respuesta por WhatsApp"]
    assert len(opened) == 1


def test_the_answer_to_an_automatic_whatsapp_is_not_a_new_contact(tmp_path):
    chats, clock, sent = Chats(), [NOW], []
    detector(tmp_path, chats, clock, sent).poll("whatsapp")
    chats.write("movi", "[unsupported]", clock[0])
    chats.write("movi", "Hola, soy el asistente", clock[0], "asistente")
    assert whatsapp_day(tmp_path, chats, clock, sent) == ([], [], [])


@pytest.mark.parametrize("name, texts", [
    (None, ["Hola, quiero una web"]), (None, ["Hola, quiero una web", "[unsupported]"]), (None, ["[Foto]"]), (None, ["[Audio]"]), ("Pedro", ["[unsupported]"])])
def test_a_person_without_answer_on_whatsapp_is_still_told(tmp_path, name, texts):
    chats, clock, sent = Chats(), [NOW], []
    detector(tmp_path, chats, clock, sent).poll("whatsapp")
    if name:
        chats.names["c1"] = name
    for text in texts:
        chats.write("c1", text, clock[0])
    told, _, opened = whatsapp_day(tmp_path, chats, clock, sent)
    assert told[-1] == f"{name or 'Un número sin nombre'} sigue sin respuesta por WhatsApp" and len(told) == 2 and len(opened) == 1


def test_low_mail_credit_warns_once_and_stays_open(tmp_path):
    f, _ = CASES["zeptomail"]()[:2]
    clock, sent = [NOW], []
    d = detector(tmp_path, f, clock, sent)
    d.poll("zeptomail")
    f._config["credito"]["quedaban"] = 1500
    d.poll("zeptomail")
    d.poll("zeptomail")
    low = [i for s in sent for i in s["items"] if "poco crédito" in i["title"]]
    assert len(low) == 1 and low[0]["level"] == "urgente"


def test_a_bill_due_today_is_told_even_on_the_first_look_but_an_old_one_is_not(tmp_path):
    notices = [notice("nueva|1001|A1", "Llegó la factura de AySA", base=True), notice("vencida|1001|A0", "Venció el lunes 21/12 y sigue impaga", "urgente")]
    sent = []
    detector(tmp_path, extra.HouseBillsConnector({}, run=lambda *_: (0, json.dumps(house(notices))), now=lambda: NOW), [NOW], sent).poll("servicioscasa")
    told = [i for s in sent for i in s["items"]]
    assert [(i["title"], i["role"], i["level"]) for i in told] == [("Venció el lunes 21/12 y sigue impaga", "tesorero", "urgente")]


def test_the_monthly_summary_of_eight_bills_reaches_the_inbox_whole():
    lines = "; ".join(f"Metrogas Calle Falsa 100{n} $48.624,21 IMPAGA" for n in range(8)) + "."
    assert clean(lines, 420) == lines


REFUND = "Diciembre\n\nEDESUR (luz)\n15.819,69 (Calle Falsa 1732) + 26.957,79 (Calle Falsa 1734)\n\nTotal:\n1.330.741,96"


def test_the_refund_text_reaches_bruno_with_its_lines_and_only_once(tmp_path):
    from backend.app.novelties.inbox import Inbox
    notices = [notice("reintegro|2026-12|completo", "Está la lista de diciembre para el reintegro: $330.741,96", "urgente", copiar=REFUND)]
    # Una bandeja de antes de este cambio, sin la columna.
    old = Inbox(tmp_path / "b.sqlite3", lambda _n: None)
    old._db.execute("ALTER TABLE items DROP COLUMN copy")
    old._db.close()
    told = []
    inbox = Inbox(tmp_path / "b.sqlite3", told.append, now=lambda: NOW)
    d = detector(tmp_path, extra.HouseBillsConnector({}, run=lambda *_: (0, json.dumps(house(notices))), now=lambda: NOW), [NOW], [])
    d._deliver = inbox.receive
    for _ in range(2):
        d.poll("servicioscasa")
        inbox.tick()
    assert len(told) == 1 and told[0]["content"].endswith(f"Para copiar:\n```\n{REFUND}\n```")
    assert "```" not in told[0]["summary"]


def test_a_single_item_keeps_the_app_that_decides_its_owner():
    from backend.app.novelties.interpreter import merge
    from backend.app.novelties.model import Item
    assert merge([Item("k", "Falló algo", "ingeniera", app="polo", copy="a\nb")], ["u"]).app == "polo"


def test_the_refund_view_asks_the_robot_and_never_hides_what_is_missing():
    asked = []
    answer = {"corrida": at(minutes=-5), "pausado": False, "mes": "2026-12", "texto": REFUND, "completo": False, "falta": ["Personal Calle Falsa 100"], "pagos": []}
    def run(argv, _script):
        asked.append(argv[-1])
        return 0, json.dumps(answer)
    connector = extra.HouseBillsConnector({}, run=run, now=lambda: NOW)
    reading = connector.read({"ver": "reintegro", "mes": "2026-12"})
    assert asked == [".local/bin/nienfos-servicios-casa reintegro --json --mes 2026-12"]
    assert reading.data["texto"] == REFUND and reading.data["completo"] is False and reading.data["falta"]
    with pytest.raises(rc.BadQuery):
        connector.read({"ver": "pagar"})
    answer.clear()
    with pytest.raises(rc.ConnectorError):
        connector.read({"ver": "reintegro"})


def test_four_days_between_readings_is_not_a_delay_and_says_when_it_reads_again():
    answer = house([], corrida=at(days=-4), ultima_lectura=at(days=-4), proxima_lectura="2026-12-23", atrasado=False)
    reading = extra.HouseBillsConnector({}, run=lambda *_: (0, json.dumps(answer)), now=lambda: NOW).read({})
    assert reading.warnings == []
    assert reading.data["ultima_lectura"] and reading.data["proxima_lectura"] == "2026-12-23"


def test_house_bills_never_pass_an_old_reading_as_todays_and_fail_out_loud():
    asked = []
    def run(argv, _script):
        asked.append(argv[-1])
        return 0, json.dumps(house([], corrida=at(days=-7), ultima_lectura=at(days=-7), proxima_lectura="2026-12-20", atrasado=True, situacion={"todo_pago": None, "texto": "No puedo asegurar que esté todo pago.", "impagas": [], "sin_leer": [
            {"servicio": "Edesur", "domicilio": "Calle Falsa 100", "ultima_lectura": at(days=-2)}]}))
    connector = extra.HouseBillsConnector({}, run=run, now=lambda: NOW)
    reading = connector.read({"mes": "2026-12"})
    assert asked == [".local/bin/nienfos-servicios-casa estado --json --mes 2026-12"]
    assert reading.data["situacion"]["todo_pago"] is None
    assert any("tenía que leer el 2026-12-20 y no leyó" in w for w in reading.warnings) and any("Sin una lectura al día: Edesur" in w for w in reading.warnings)
    with pytest.raises(rc.BadQuery):
        connector.read({"mes": "12; rm -rf ~"})
    for answer in ((255, ""), (0, "roto"), (0, "{}")):
        with pytest.raises(rc.ConnectorError, match="No se sabe si están pagos"):
            extra.HouseBillsConnector({}, run=lambda *_, a=answer: a).read({})
