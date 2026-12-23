"""ZeptoMail, Search Console y PayPal: permiso exacto, sólo lectura, y nada cortado o sin leer que parezca vacío."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from backend.app.application.services import role_connectors_extra as extra
from backend.app.application.services.role_connectors import BadQuery, ConnectorError

NOW = datetime(2026, 12, 23, 1, 0, tzinfo=timezone.utc)  # Martes 22, 22:00 en Argentina.


def zepto(answer, scope="Zeptomail.email.READ", status=200, **config):
    seen: list[str] = []
    c = extra.ZeptoMailConnector(config, get=lambda url, headers: (seen.append(url), answer(url))[1], now=lambda: NOW,
                                 form=lambda *_: (status, {"access_token": "t", "scope": scope}))
    c.access = lambda: {"token": "r"}
    return c, seen


def letter(ref, sent="2026-12-22T23:00:00-03:00", app="Polo", **more):
    return {"request_id": f"r-{ref}", "email_info": {"email_reference": ref, "from": {"name": app, "address": "x@nienfos.com"}, "processed_time": sent, **more}}


def logs(*rows):
    return {"metadata": {"offset": 0, "count": 50}, "data": {"logs": list(rows)}, "status": "success"}


def test_zeptomail_counts_bounces_and_estimates_credit():
    # Los primeros 30 son de antes del último dato del panel. «m49» se repite: entró un correo mientras se leía.
    mails = [letter(f"m{i}", "2026-12-22T21:00:00-03:00" if i < 30 else "2026-12-22T23:00:00-03:00") for i in range(130)]
    mails.insert(50, mails[49])
    bounced = mails[0] | {"email_info": mails[0]["email_info"] | {"subject": "Turno"},
                          "email_delivery_details": {"hardbounce": [{"category": "User not found", "reason": "5.1.1 ana@x.test", "recipient": "ana@x.test"}]}}

    def answer(url):
        if "is_hb" in url:
            return 200, logs(bounced)
        if "is_sb" in url:
            return 200, logs(bounced)
        if "is_" in url:
            return 200, logs()
        start = int(url.split("offset=")[1].split("&")[0])
        return 200, logs(*mails[start:start + 50])

    c, seen = zepto(answer, credito={"quedaban": 7093, "visto": "2026-12-22T22:00:00-03:00", "vence": "2027-04-12T23:59:00-03:00"})
    r = c.read({})
    assert r.data["enviados"] == 130 and r.data["por_app"] == {"Polo": 130}
    assert r.data["rebotes"] == [{"id": "m0", "app": "Polo", "tipo": "rebote definitivo", "motivo": "User not found", "asunto": "Turno", "hora": r.data["rebotes"][0]["hora"]}]
    assert r.data["credito"] == {"quedan_aprox": 6993, "poco": False, "vence": r.data["credito"]["vence"]}
    assert any("El crédito es una cuenta" in w for w in r.warnings) and "ana@" not in str(r.data)
    assert len(seen) == 8 and all("limit=50" in u for u in seen)  # El crédito sale de lo ya leído.
    full = [letter(f"n{i}") for i in range(400)]  # Justo ocho páginas: la siguiente viene vacía y ahí termina.
    exact = zepto(lambda url: (200, logs()) if "is_" in url else (200, logs(*full[(at := int(url.split("offset=")[1].split("&")[0])):at + 50])))[0].read({})
    assert exact.data["enviados"] == 400 and not any("cortada" in w for w in exact.warnings)
    before = zepto(answer, credito={"quedaban": 7093, "visto": "2026-12-01T22:00:00-03:00"})[0].read({})
    assert before.data["credito"]["quedan_aprox"] == 6963
    assert all(u.startswith("https://cpaas.zoho.com/v1.1/email?") for u in seen)


def test_zeptomail_refuses_wider_access_and_says_when_it_ignores_the_credit():
    for scope in ("Zeptomail.email.ALL", "Zeptomail.email.READ,ZohoMail.messages.CREATE", ""):
        c, seen = zepto(lambda _u: (200, logs()), scope=scope)
        with pytest.raises(ConnectorError) as failure:
            c.read({})
        assert failure.value.code == "permiso_excesivo" and not seen
    old = {"quedaban": 9000, "visto": (NOW - timedelta(days=61)).isoformat()}
    r = zepto(lambda _u: (200, logs()), credito=old)[0].read({})
    assert r.data["credito"] is None and any("No sé cuánto crédito" in w for w in r.warnings)
    with pytest.raises(ConnectorError):
        zepto(lambda _u: (200, logs()), status=400)[0].read({})
    with pytest.raises(ConnectorError):
        zepto(lambda _u: (200, logs()))[0]._get("/v1.1/email/template")


EL_404 = {"error": {"code": "EL_404", "message": "Email log not found"}, "status": "failure"}


def test_zeptomail_without_bounces_is_zero():
    mail = letter("m")
    for empty in ((200, logs()), (400, EL_404), (200, EL_404)):
        r = zepto(lambda url, empty=empty: empty if "is_" in url else (200, logs(mail)))[0].read({})
        assert r.data["enviados"] == 1 and r.data["rebotes"] == []
        assert zepto(lambda _u, empty=empty: empty)[0].read({}).data["enviados"] == 0


def test_zeptomail_never_takes_the_unknown_for_zero(caplog):
    mail = letter("m", subject="Turno de Ana", to=[{"address": "ana@x.test"}])
    for answer, code in (((200, {"status": "success"}), "respuesta"), ((200, {"data": None}), "respuesta"), ((200, {"data": {"ana@x.test": mail}}), "respuesta"),
                         ((200, {"data": []}), "respuesta"), ((200, {"data": {}}), "respuesta"), ((200, logs("x")), "respuesta"), ((200, logs({"request_id": "r"})), "respuesta"), ((200, None), "respuesta"), ((200, logs() | {"error": {"code": "XX_1"}}), "respuesta"),
                         ((400, {"error": {"code": "LE_101", "message": "ana@x.test"}}), "servicio"), ((500, EL_404), "servicio"),
                         ((401, None), "acceso_rechazado"), ((403, EL_404), "sin_permiso"), ((429, None), "rate_limited")):
        # También cuando sólo falla el filtro de rebotes: no se informa «sin rebotes».
        for only in ("", "is_mailfailure"):
            c, _ = zepto(lambda url, answer=answer, only=only: answer if only in url else (200, logs(mail)))
            with pytest.raises(ConnectorError) as failure:
                c.read({})
            assert failure.value.code == code
    assert "lista de 1" in caplog.text and "LE_101" in caplog.text
    assert "ana@" not in caplog.text and "Turno" not in caplog.text


def console(sites=None):
    asked: list[tuple] = []

    def ask(method, url, token, body):
        asked.append((url, body))
        if "inspect" in url:
            return 200, {"inspectionResult": {"indexStatusResult": {"verdict": "NEUTRAL", "coverageState": "Rastreada: actualmente sin indexar"}}}
        key = {"query": "peluquería", "page": "https://nienfos.com/precios"}.get((body.get("dimensions") or [None])[0])
        return 200, {"rows": [{**({"keys": [key]} if key else {}), "clicks": 5, "impressions": 100, "ctr": 0.05, "position": 8.26}]}

    def get(url, _h):
        if url.endswith("/sites"):
            return 200, {"siteEntry": sites if sites is not None else [
                {"siteUrl": "https://nienfos.com/", "permissionLevel": "siteOwner"}, {"siteUrl": "sc-domain:nienfos.com", "permissionLevel": "siteUnverifiedUser"}]}
        assert "sc-domain" not in url, "No se pide lo que Google no deja leer."
        return 200, {"sitemap": [{"path": "https://nienfos.com/sitemap.xml", "errors": "1", "warnings": "0", "contents": [{"submitted": "12"}]}]}

    c = extra.SearchConsoleConnector({}, get=get, form=lambda *_: (200, {"access_token": "t", "scope": extra.SearchConsoleConnector.SCOPE}), now=lambda: NOW, ask=ask)
    c.access = lambda: {"token": "r"}
    return c, asked


def test_search_console_performance_sitemaps_and_index():
    c, asked = console()
    r = c.read({})
    good, unverified = r.data["sitios"]
    assert good["ultimos"] == {"clics": 5, "impresiones": 100, "ctr": "5,0 %", "posicion": 8.3} and good["errores"] == 1 and good["mapas"][0]["paginas_enviadas"] == 12
    assert unverified["verificado"] is False and unverified["ultimos"] is None and any("sin verificar" in w for w in r.warnings)
    assert (r.data["desde"], r.data["hasta"]) == ("2026-11-24", "2026-12-21")
    assert asked[1][1]["endDate"] == "2026-11-23"  # El período anterior no se pisa con este.
    assert c.read({"ver": "busquedas", "sitio": "nienfos.com"}).data["busquedas"][0]["que"] == "peluquería"
    index = c.read({"ver": "indexacion", "sitio": "https://nienfos.com"})
    assert [p["pagina"] for p in index.data["paginas"]] == ["https://nienfos.com/", "https://nienfos.com/precios"]
    assert index.data["paginas"][0]["en_google"] == "no (excluida)" and any("no deja leer por programa el total" in w for w in index.warnings)


def test_search_console_only_asks_what_it_must():
    c, _ = console()
    for bad in ({"ver": "paginas"}, {"ver": "indexacion", "sitio": "otro.com"}, {"ver": "indexacion", "sitio": "nienfos.com", "url": "https://malo.com/"},
                {"ver": "busquedas", "sitio": "sc-domain:nienfos.com"}):
        with pytest.raises(BadQuery):
            c.read(bad)
    for url in ("https://www.googleapis.com/webmasters/v3/sites/x", "https://indexing.googleapis.com/v3/urlNotifications:publish"):
        with pytest.raises(ConnectorError):
            c._ask(url, {})


def test_paypal_says_when_the_list_is_cut():
    move = {"transaction_info": {"transaction_id": "T1", "transaction_status": "S", "transaction_amount": {"value": "-3.00", "currency_code": "USD"}, "transaction_updated_date": "2026-12-20T10:00:00Z"}}
    c = extra.PayPalConnector({}, get=lambda url, _h: (200, {"items": []} if "disputes" in url else {"transaction_details": [move], "total_pages": 3, "total_items": 240}),
                              enter=lambda *_: (200, {"access_token": "t"}), now=lambda: NOW)
    c.access = lambda: {"token": "x", "client_id": "c"}
    r = c.read({})
    assert r.data["movimientos"][0]["sentido"] == "salió" and any("cortada" in w and "240" in w for w in r.warnings)


def test_paypal_without_movements_is_zero_only_when_paypal_says_so():
    def reader(body):
        c = extra.PayPalConnector({}, get=lambda url, _h: (200, {"items": []} if "disputes" in url else body),
                                  enter=lambda *_: (200, {"access_token": "t"}), now=lambda: NOW)
        c.access = lambda: {"token": "x", "client_id": "c"}
        return c

    # Así contesta PayPal cuando no hubo nada: sin la lista.
    assert reader({"total_items": 0, "total_pages": 0}).read({}).data["movimientos"] == []
    for odd in ({}, {"total_items": 4, "total_pages": 1}, {"total_items": 0, "transaction_details": None}):
        with pytest.raises(ConnectorError):
            reader(odd).read({})
