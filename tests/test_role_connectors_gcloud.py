"""Google Cloud y Firebase: cuenta propia de sólo lectura, lista cerrada, y nada sin leer que parezca cero. Datos inventados."""
from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from backend.app.application.services.role_connectors import BadQuery, ConnectorError
from backend.app.application.services.role_connectors_gcloud import GoogleCloudConnector

NOW = datetime(2027, 1, 1, 18, 0, tzinfo=timezone.utc)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()


def series(labels, *values, resource=None):
    return {"metric": {"labels": labels}, "resource": {"labels": resource or {}}, "points": [{"value": {"int64Value": str(v)}} for v in values]}


def cloud(answers=None, allowed=(), **config):
    """El conector contra un Google simulado. ``answers`` pisa la respuesta de lo que contenga ese texto."""
    seen = {"gets": [], "scopes": [], "posts": []}
    push = [series({"response_code": "200"}, 90), series({"response_code": "404"}, 6), series({"response_code": "403"}, 4)]
    base = {
        "billingInfo": {"name": "projects/nienfos-uno/billingInfo", "projectId": "nienfos-uno", "billingAccountName": "billingAccounts/ABC-123", "billingEnabled": True},
        "/services?": {"services": [{"name": "projects/1/services/firebase.googleapis.com", "config": {"title": "Firebase"}},
                                    {"name": "projects/1/services/fcm.googleapis.com", "config": {"title": "FCM"}}]},
        "deliveryData": {"androidDeliveryData": [{"date": {"year": 2026, "month": 12, "day": 27}, "data": {
            "countMessagesAccepted": "80", "messageOutcomePercents": {"delivered": 91.26, "droppedDeviceInactive": 8.74}}}]},
        "androidApps": {"apps": [{"appId": "1:22:android:aa", "packageName": "com.nienfos.x"}]},
        "timeSeries": {"timeSeries": push, "unit": "1"},
        "/v1/projects?": {"projects": [{"projectId": "nienfos-uno", "name": "Uno", "lifecycleState": "ACTIVE"}]},
    }
    table = {**(answers or {}), **{k: v for k, v in base.items() if k not in (answers or {})}}

    def get(url, headers):
        seen["gets"].append(url)
        body = next(v for k, v in table.items() if k in url)
        body = body(url) if callable(body) else body
        return body if isinstance(body, tuple) else (200, body)

    def form(url, fields):
        claims = fields["assertion"].split(".")
        signed = base64.urlsafe_b64decode(claims[2] + "==")
        KEY.public_key().verify(signed, ".".join(claims[:2]).encode(), padding.PKCS1v15(), hashes.SHA256())
        seen["scopes"].append(json.loads(base64.urlsafe_b64decode(claims[1] + "=="))["scope"])
        return 200, {"access_token": "sesion"}

    def ask(method, url, token, body):
        seen["posts"].append((url, body))
        return 200, {"permissions": list(allowed)} if allowed else {}

    c = GoogleCloudConnector(config, get=get, form=form, now=lambda: NOW, ask=ask)
    c.access = lambda: {"token": PEM, "client_email": "lectura@x.iam.gserviceaccount.com", "key_id": "k1"}
    return c, seen


def test_summary_tells_billing_services_and_push_results():
    c, seen = cloud()
    r = c.read({})
    p = r.data["proyectos"][0]
    assert (p["id"], p["estado"], p["facturacion_activa"], p["servicios_habilitados"], p["firebase"]) == ("nienfos-uno", "activo", True, 2, True)
    assert {k: p["avisos"][k] for k in ("pedidos", "aceptados", "telefonos_dados_de_baja", "fallas")} == {
        "pedidos": 100, "aceptados": 90, "telefonos_dados_de_baja": 6, "fallas": 4}
    assert any("importe gastado no se puede leer" in w for w in r.warnings)
    assert "ABC-123" not in str(r.data)  # La cuenta de facturación no se muestra.
    assert all(s.endswith(("read-only", "readonly", "monitoring.read")) for s in seen["scopes"])
    off = cloud({"billingInfo": {"name": "projects/nienfos-uno/billingInfo", "projectId": "nienfos-uno"}})[0].read({})
    assert off.data["proyectos"][0]["facturacion_activa"] is False


def test_an_account_that_can_do_more_is_never_used():
    for extra in ("cloudmessaging.messages.create", "datastore.entities.get"):
        c, seen = cloud(allowed=[extra])
        with pytest.raises(ConnectorError) as failure:
            c.read({})
        assert failure.value.code == "permiso_excesivo" and len(seen["gets"]) == 1
    c, seen = cloud()
    c.read({})
    c.read({})
    assert len(seen["posts"]) == 1 and seen["posts"][0][0].endswith("nienfos-uno:testIamPermissions")


def test_only_the_closed_list_can_be_read():
    c, seen = cloud()
    for url in ("https://fcm.googleapis.com/v1/projects/nienfos-uno/messages:send", "https://firestore.googleapis.com/v1/projects/nienfos-uno",
                "https://serviceusage.googleapis.com/v1/projects/nienfos-uno/services/x:enable", "https://cloudresourcemanager.googleapis.com/v1/projects/../x"):
        with pytest.raises(ConnectorError) as failure:
            c._read(url)
        assert failure.value.code == "solo_lectura"
    assert not seen["gets"]


def test_what_failed_is_told_and_never_looks_like_zero():
    two = {"/v1/projects?": {"projects": [{"projectId": i, "name": i, "lifecycleState": "ACTIVE"} for i in ("nienfos-uno", "nienfos-dos")]}}
    r = cloud({**two, "timeSeries": lambda url: (403, {"error": {"details": [{"reason": "SERVICE_DISABLED"}]}}) if "nienfos-dos" in url else {"timeSeries": []}})[0].read({})
    dos, uno = r.data["proyectos"]
    assert dos["avisos"] is None and uno["avisos"]["pedidos"] == 0
    assert any("nienfos-dos (Esa lectura no está habilitada" in w for w in r.warnings)
    for answer, code in (((403, None), "sin_permiso"), ((429, None), "rate_limited"), ((500, None), "servicio"), ((200, None), "respuesta"),
                         ({"timeSeries": "x"}, "respuesta"), ({"executionErrors": [{}]}, "respuesta"), ({"timeSeries": [series({}, 1) | {"points": [{"value": {}}]}]}, "respuesta")):
        with pytest.raises(ConnectorError) as failure:
            cloud({"timeSeries": answer})[0].read({"ver": "avisos"})
        assert failure.value.code == code
    with pytest.raises(ConnectorError) as failure:
        cloud({"/v1/projects?": {}})[0].read({})
    assert failure.value.code == "sin_permiso"  # Ningún proyecto a la vista es falta de permiso, no «no hay proyectos».


def test_a_project_that_disappears_is_told():
    r = cloud(proyectos=["nienfos-uno", "nienfos-perdido"])[0].read({})
    assert any("nienfos-perdido" in w and "No pude leer" in w for w in r.warnings)


def test_pushes_explain_reasons_and_delivery():
    c, seen = cloud()
    p = c.read({"ver": "avisos"}).data["proyectos"][0]
    assert [(m["codigo"], m["cantidad"]) for m in p["avisos"]["motivos"]] == [("404", 6), ("403", 4)]
    assert p["entrega_android"] == [{"app": "com.nienfos.x", "dias": [{"dia": "2026-12-27", "aceptados": 80, "porcentajes": {
        "entregados": 91.3, "descartados: teléfono inactivo": 8.7}}]}]
    quiet, asked = cloud({"timeSeries": {}})
    p = quiet.read({"ver": "avisos"}).data["proyectos"][0]
    assert p["avisos"]["pedidos"] == 0 and p["entrega_android"] is None and not any("androidApps" in u for u in asked["gets"])


def test_services_with_their_use():
    def used(_url):
        return {"timeSeries": [series({"response_code_class": "2xx"}, 50, resource={"service": "fcm.googleapis.com"}),
                               series({"response_code_class": "4xx"}, 5, resource={"service": "fcm.googleapis.com"})]}
    p = cloud({"timeSeries": used})[0].read({"ver": "servicios", "proyecto": "nienfos-uno"}).data["proyectos"][0]
    assert [(s["servicio"], s["pedidos"], s["con_error"]) for s in p["servicios"]] == [("fcm.googleapis.com", 55, 5), ("firebase.googleapis.com", 0, 0)]


def test_quotas_compare_each_use_with_its_own_period():
    where = {"service": "fcm.googleapis.com", "location": "global"}
    asked = []

    def answer(url):
        q = {k: v for k, v in parse_qs(urlsplit(url).query).items()}
        kind = q["filter"][0].split("/quota/")[1].split('"')[0]
        asked.append(kind)
        row = lambda name, *v, **m: series({"quota_metric": name, **m}, *v, resource=where)  # noqa: E731
        if kind == "rate/net_usage":
            return {"timeSeries": [row("envios", 300 if q["aggregation.alignmentPeriod"] == ["60s"] else 5000), row("raro", 2)]}
        if kind == "allocation/usage":
            return {"timeSeries": [row("apps", 27)]}
        if kind == "limit":
            return {"timeSeries": [row("envios", 600, limit_name="EnviosPerMinutePerProject"), row("envios", 10000, limit_name="EnviosPerDayPerProject"),
                                   row("envios", 1, limit_name="EnviosPerMinutePerProjectPerUser"), row("apps", 30, limit_name="AppsPerProject"),
                                   row("sin-uso", 5, limit_name="OtroPerDay")]}
        return {"timeSeries": [row("envios", 1, limit_name="EnviosPerMinutePerProject"), row("apps", 0, limit_name="AppsPerProject")]}

    p = cloud({"timeSeries": answer})[0].read({"ver": "consumo"}).data["proyectos"][0]["consumo"]
    assert [(c["cupo"], c["periodo"], c["porcentaje"]) for c in p["cupos"]] == [("apps", "en total", 90.0), ("envios", "por minuto", 50.0), ("envios", "por día", 50.0)]
    assert [x["cupo"] for x in p["se_pasaron"]] == ["envios"] and p["sin_comparar"] == 1


def test_pages_are_followed_and_a_bad_question_is_not_a_failure():
    page = lambda url: {"projects": [{"projectId": "nienfos-dos" if "pageToken=b" in url else "nienfos-uno", "lifecycleState": "DELETE_REQUESTED"}],  # noqa: E731
                        **({} if "pageToken=b" in url else {"nextPageToken": "b"})}
    c, seen = cloud({"/v1/projects?": page})
    r = c.read({})
    assert [(p["id"], p["estado"]) for p in r.data["proyectos"]] == [("nienfos-dos", "pedido de borrado"), ("nienfos-uno", "pedido de borrado")]
    assert any("No leí el detalle" in w for w in r.warnings) and not seen["posts"]
    for bad in ({"proyecto": "otro-proyecto"}, {"ver": "claves"}, {"dias": "99"}):
        with pytest.raises(BadQuery):
            cloud()[0].read(bad)


def test_an_incomplete_access_is_told():
    c, _ = cloud()
    c.access = lambda: {"token": "no es una clave", "client_email": "x", "key_id": "k"}
    with pytest.raises(ConnectorError) as failure:
        c.read({})
    assert failure.value.code == "sin_acceso"
