"""Segunda tanda: cada fuente con datos, caída, vencida, y sin poder pedir otra cosa que leer."""
from __future__ import annotations

import base64
import json
import os
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.app.application.services import role_connectors as rc
from backend.app.application.services import role_connectors_ops as ops
from tests.test_role_connectors import Http, access, client, hub, state_of

NOW = datetime(2026, 12, 22, 21, 0, tzinfo=timezone.utc)
NEW = ("apps", "github", "cloudflare", "servicios", "claude", "tiendas", "meta", "whatsapp", "drive")


@pytest.fixture(autouse=True)
def no_real_access(monkeypatch, tmp_path):
    """Ninguna prueba toca los accesos de esta máquina."""
    monkeypatch.setattr(ops, "ACCESS_DIR", str(tmp_path / "accesos"))


def now():
    return NOW


def iso(**ago) -> str:
    return (NOW - timedelta(**ago)).isoformat().replace("+00:00", "Z")


def dotenv(tmp_path: Path, **values) -> str:
    file = tmp_path / "x.env"
    file.write_text("".join(f"{k}='{v}'\n" for k, v in values.items()))
    file.chmod(0o600)
    return str(file)


class Routes:
    """El servicio de afuera por dirección: contesta lo que empieza igual y anota todo lo pedido."""

    def __init__(self, routes: dict) -> None:
        self.routes, self.calls = routes, []

    def __call__(self, method, url, token, body=None, timeout=25.0):
        self.calls.append((method, url, token, body))
        for part, answer in self.routes.items():
            if part in url or (body and part == (body.get("params") or {}).get("name")):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return 404, {"message": "Not Found"}


# -- apps ---------------------------------------------------------------------------------

def mcp(value, error=False):
    return 200, {"result": {"content": [{"type": "text", "text": json.dumps(value)}], "isError": error}}


def observa(**extra) -> Routes:
    alert = {"subject": "polo-prod", "severity": "critical", "summary": "50% de errores", "opened_at": iso(hours=2)}
    probe = {"target": "polo/dev https://x.dev/", "status": 500, "expected": 200, "ok": 0, "ts": iso(minutes=3)}
    return Routes({
        "estado_general": mcp({
            "ultimaRecoleccion": {"ts": iso(minutes=4), "ok": 1}, "alertasAbiertas": [alert],
            "workersConErrores": [{"script": "polo-prod", "app": "polo", "env": "prod", "requests": 10, "errors": 5, "errorRate": .5}],
            "sondasCaidas": [probe], "totales": {"pedidos1h": 10, "errores1h": 5}, **extra}),
        "inventario": mcp([{"name": "polo-prod", "app": "polo", "env": "prod"}, {"name": "polo-dev", "app": "polo", "env": "dev"}]),
        "app": mcp({"workers": []}),
        "errores": mcp({"resumen": None, "workersLogs": "disabled", "eventos": []})})


def apps(tmp_path, http) -> ops.AppsConnector:
    return ops.AppsConnector({"env": dotenv(tmp_path, OBS="prestada"), "clave": "OBS"}, http, now)


def test_apps_by_environment_and_says_when_observa_is_stale(tmp_path) -> None:
    http = observa()
    h = hub(tmp_path, apps(tmp_path, http))
    data = h.read("apps", {})["datos"]
    assert [(a["app"], a["ambiente"], a["gravedad"]) for a in data["alertas_abiertas"]] == [("polo", "prod", "crítica")]
    assert [(c["app"], c["ambiente"], c["respondio"]) for c in data["caidas"]] == [("polo", "dev", 500)]
    only = h.read("apps", {"ambiente": "dev"})["datos"]
    assert (only["alertas_abiertas"], only["con_errores_ultima_hora"], len(only["caidas"])) == ([], [], 1)
    assert {c[3]["params"]["name"] for c in http.calls} <= {"estado_general", "inventario"}
    stale = hub(tmp_path / "b", apps(tmp_path, observa(ultimaRecoleccion={"ts": iso(hours=3), "ok": 1})))
    assert "viejo" in stale.read("apps", {})["avisos"][0]


def test_apps_unknown_name_is_a_question_and_missing_messages_are_said(tmp_path) -> None:
    h = hub(tmp_path, apps(tmp_path, observa()))
    with pytest.raises(rc.BadQuery, match="polo"):
        h.read("apps", {"ver": "app", "app": "nada"})
    answer = h.read("apps", {"ver": "errores", "app": "polo-prod"})
    assert answer["datos"]["sin_trafico"] and "no guarda los mensajes" in answer["avisos"][0]


def test_own_read_key_is_used_as_soon_as_it_exists_and_the_limit_is_told(tmp_path) -> None:
    http = observa()
    h = hub(tmp_path, ops.AppsConnector({"env": dotenv(tmp_path, OBS="prestada"), "clave": "OBS",
                                         "acceso": str(tmp_path / "apps.json")}, http, now), now=now)
    h.read("apps", {})
    assert http.calls[-1][2] == "prestada" and "también escribe" in state_of(h, "apps")["permiso"]
    access(tmp_path, "apps", expires=NOW + timedelta(days=60))
    h.read("apps", {"ambiente": "qa"})
    assert http.calls[-1][2] == "secreto-de-prueba" and state_of(h, "apps")["permiso"] == "sólo lectura"
    access(tmp_path, "apps", expires=NOW - timedelta(days=1))
    calls = len(http.calls)
    assert h.read("apps", {"ambiente": "prod"})["codigo"] == "acceso_vencido" and len(http.calls) == calls


# -- GitHub ---------------------------------------------------------------------------------

def github(**extra) -> Routes:
    return Routes({
        "/user/repos": (200, [{"name": "uno", "pushed_at": iso(hours=2)}, {"name": "viejo", "pushed_at": iso(days=40)}]),
        "/search/issues": (200, {"total_count": 1, "items": [{"number": 7, "title": "Arreglo", "repository_url": "https://api.github.com/repos/b/uno"}]}),
        "/uno/activity": (200, [{"ref": "refs/heads/main", "activity_type": "push", "timestamp": iso(hours=2), "after": "abcdef1234"},
                                {"ref": "refs/heads/main", "activity_type": "push", "timestamp": iso(days=20), "after": "x"}]),
        "/uno/actions/runs": (200, {"workflow_runs": [
            {"name": "Build", "head_branch": "main", "status": "completed", "conclusion": "success", "created_at": iso(hours=1)},
            {"name": "Build", "head_branch": "main", "status": "completed", "conclusion": "failure", "created_at": iso(hours=3)}]}),
        **extra})


def test_github_a_new_failure_does_not_reopen_the_ones_already_fixed(tmp_path) -> None:
    runs = [{"name": "Build", "head_branch": "main", "status": "completed", "conclusion": c, "created_at": iso(hours=n)}
            for n, c in enumerate(("cancelled", "failure", "success", "failure"), 1)]
    http = github(**{"/uno/actions/runs": (200, {"workflow_runs": runs})})
    data = hub(tmp_path, ops.GitHubConnector({}, http, now, lambda: "gh")).read("github", {})["datos"]
    assert [f["despues_anduvo"] for f in data["repos"][0]["fallas"]] == [False, True]


def test_github_a_failure_of_main_is_not_buried_by_other_branches(tmp_path) -> None:
    def run(branch, conclusion, hours, n):
        return {"name": "Build", "head_branch": branch, "status": "completed", "conclusion": conclusion, "created_at": iso(hours=hours), "html_url": f"https://g/{n}"}
    busy = [run(f"feat/{n}", "failure", 1, n) for n in range(50)]
    base = github()

    def http(method, url, token):
        if "/uno/actions/runs" in url:
            return 200, {"workflow_runs": [run("main", "failure", 5, "a"), run("main", "failure", 6, "b"), run("main", "success", 7, "c")] if "branch=main" in url else busy}
        return base(method, url, token)
    data = hub(tmp_path, ops.GitHubConnector({}, http, now, lambda: "gh")).read("github", {})["datos"]
    assert [f["enlace"] for f in data["repos"][0]["fallas"] if f["rama"] == "main"] == ["https://g/a", "https://g/b"]


def test_github_names_the_broken_step_and_tells_a_run_that_never_started(tmp_path) -> None:
    runs = [{"name": n, "head_branch": "main", "status": "completed", "conclusion": "failure", "created_at": iso(hours=h), "html_url": f"https://github.com/b/uno/actions/runs/{h}"}
            for h, n in enumerate(("Sin máquina", "Rota", "Sin detalle"), 1)]
    jobs = {"/runs/1/jobs": (200, {"jobs": [{"conclusion": "failure", "runner_id": 0, "steps": []}]}),
            "/runs/2/jobs": (200, {"jobs": [{"conclusion": "success", "runner_id": 5, "steps": [{"name": "Build", "conclusion": "success"}]},
                                            {"conclusion": "failure", "runner_id": 6, "steps": [{"name": "npm ci", "conclusion": "success"}, {"name": "npm test", "conclusion": "failure"}]}]}),
            "/runs/3/jobs": (500, None)}
    http = Routes({**jobs, **github(**{"/uno/actions/runs": (200, {"workflow_runs": runs})}).routes})
    fails = hub(tmp_path, ops.GitHubConnector({}, http, now, lambda: "gh")).read("github", {})["datos"]["repos"][0]["fallas"]
    assert [(f.get("no_arranco"), f.get("paso")) for f in fails] == [(True, None), (None, "npm test"), (None, None)]


def test_github_recent_changes_pulls_and_failures(tmp_path) -> None:
    http = github()
    h = hub(tmp_path, ops.GitHubConnector({}, http, now, lambda: "gh"))
    data = h.read("github", {})["datos"]
    assert [r["repo"] for r in data["repos"]] == ["uno"]
    assert data["repos"][0]["ramas"] == [{"rama": "main", "ultimo": "2026-12-22T16:00:00-03:00", "que": "cambios subidos",
                                          "version": "abcdef1", "movimientos": 1}]
    assert [f["despues_anduvo"] for f in data["repos"][0]["fallas"]] == [True]
    assert [(p["repo"], p["numero"]) for p in data["pr_abiertos"]] == [("uno", 7)]
    assert {c[0] for c in http.calls} == {"GET"}


def test_github_a_part_that_fails_is_named_and_never_looks_empty(tmp_path) -> None:
    h = hub(tmp_path, ops.GitHubConnector({}, github(**{"/uno/activity": (500, None)}), now, lambda: "gh"))
    answer = h.read("github", {})
    assert answer["ok"] and answer["datos"]["repos"][0]["ramas"] is None and "uno" in answer["avisos"][0]


def test_github_only_known_paths_and_names(tmp_path) -> None:
    c = ops.GitHubConnector({}, Http((200, {})), now, lambda: "gh")
    for path in ("/user/keys", "/repos/b/uno/collaborators", "/repos/b/uno/../../user/keys", "/graphql"):
        with pytest.raises(rc.ConnectorError):
            c._get("t", path)
    for repo in ("../x", "a/b", "a?b", "-x"):
        with pytest.raises(rc.BadQuery):
            c.read({"repo": repo})
    assert hub(tmp_path, ops.GitHubConnector({}, Http((200, {})), now, lambda: None)).read("github", {})["codigo"] == "sin_acceso"


# -- Cloudflare -----------------------------------------------------------------------------------

def deployment(**ago) -> dict:
    return {"created_on": iso(**ago), "annotations": {"workers/triggered_by": "deployment", "workers/message": "v1"},
            "author_email": "alguien@example.com", "versions": [{"version_id": "v", "percentage": 100}]}


def cloudflare(**extra) -> Routes:
    ok = lambda result: (200, {"success": True, "result": result})  # noqa: E731
    return Routes({
        "/uno/deployments": ok({"deployments": [deployment(hours=1), deployment(days=9)]}),
        "/uno/versions": ok({"items": []}),
        "/workers/scripts": ok([{"id": "uno", "modified_on": iso(hours=1)}, {"id": "dos", "modified_on": iso(days=9)}]),
        "/graphql": (200, {"data": {"viewer": {"accounts": [{"d1": [], "byScript": [
            {"sum": {"requests": 5, "errors": 2}, "quantiles": {"cpuTimeP99": 1500}, "dimensions": {"scriptName": "uno"}}]}]}}, "errors": None}),
        **extra})


def test_cloudflare_deployments_and_usage_without_people(tmp_path) -> None:
    http = cloudflare()
    config = {"env": dotenv(tmp_path, CF="t"), "clave": "CF"}
    h = hub(tmp_path, ops.CloudflareConnector(config, http, now))
    answer = h.read("cloudflare", {})
    assert [(p["servicio"], p["veces"]) for p in answer["datos"]["publicaron"]] == [("uno", 1)]
    assert "example.com" not in json.dumps(answer)
    usage = h.read("cloudflare", {"ver": "uso"})["datos"]
    assert (usage["pedidos"], usage["errores"], usage["con_errores"][0]["servicio"]) == (5, 2, "uno")
    assert [c for c in http.calls if c[0] != "GET"][0][3]["query"].startswith("query(")
    for path in ("/workers/scripts/uno", "/workers/scripts/uno/secrets", "/d1/database", "/workers/scripts/a/../b/deployments"):
        with pytest.raises(rc.ConnectorError):
            ops.CloudflareConnector(config, http, now)._get(path)
    down = hub(tmp_path / "b", ops.CloudflareConnector(config, cloudflare(**{"/graphql": (200, {"data": None, "errors": [{}]})}), now))
    assert down.read("cloudflare", {"ver": "uso"})["ok"] is False


# -- servicios ----------------------------------------------------------------------------------------

def services(tmp_path, *, run_at=None, open=None, turn="mac", ssh=None):
    ms = lambda at: at.timestamp() * 1000  # noqa: E731
    state = {"lastRun": ms(run_at or NOW), "open": open if open is not None else {
        "a": {"host": "batata", "kind": "equipo", "title": "No pude entrar a batata", "since": ms(NOW - timedelta(days=1))},
        "b": {"host": "lenovo", "kind": "servicio", "title": "x falló", "detail": "código 1", "since": ms(NOW)}}}
    (tmp_path / "e.json").write_text(json.dumps(state))
    (tmp_path / "v.json").write_text(json.dumps({"equipo": "mac", "equipos": [{"nombre": "lenovo", "ssh": "lenovo"}, {"nombre": "batata", "ssh": "batata"}]}))

    def run(argv):
        if argv[0] == "ssh":
            return ssh if ssh else (255, "")
        return 0, json.dumps({"nube": {"turnos": [{"servicio": "vigia", "equipo": turn, "vigente": True}], "latidos": [
            {"servicio": "web", "equipo": "mac", "hace_ms": 1000}, {"servicio": "wa", "equipo": "batata", "hace_ms": 9_000_000}]}})

    return ops.ServicesConnector({"estado": str(tmp_path / "e.json"), "vigia": str(tmp_path / "v.json"), "comando": "x",
                                  "ronda": str(tmp_path / "r.txt")}, run, now)


def test_services_a_machine_that_is_off_is_not_a_reading_failure(tmp_path) -> None:
    answer = hub(tmp_path, services(tmp_path)).read("servicios", {})
    assert answer["ok"]
    assert {e["equipo"]: e["estado"] for e in answer["datos"]["equipos"]} == {
        "mac": "bien", "lenovo": "con problemas", "batata": "apagada o sin conexión"}
    assert "batata: apagada" in answer["avisos"][0]
    assert answer["datos"]["servicios_que_atienden"] == [{"servicio": "web", "atienden": ["mac"]}, {"servicio": "wa", "atienden": []}]


def test_services_reads_the_machine_that_has_the_turn_and_says_when_it_is_old(tmp_path) -> None:
    remote = json.dumps({"lastRun": NOW.timestamp() * 1000, "open": {}})
    data = hub(tmp_path, services(tmp_path, turn="lenovo", ssh=(0, remote))).read("servicios", {})["datos"]
    assert data["revisa_desde"] == "lenovo" and data["problemas"] == []
    assert hub(tmp_path / "b", services(tmp_path, turn="lenovo")).read("servicios", {})["codigo"] == "sin_conexion"
    old = hub(tmp_path / "c", services(tmp_path, run_at=NOW - timedelta(hours=2), open={})).read("servicios", {})
    assert "no revisa desde" in old["avisos"][0]
    (tmp_path / "e.json").write_text("{}")
    assert hub(tmp_path / "d", services(tmp_path)).read("servicios", {"ver": "ronda"})["ok"] is False


# -- Claude -----------------------------------------------------------------------------------------------

def test_claude_usage_and_a_stopped_monitor(tmp_path) -> None:
    file = tmp_path / "uso.json"

    def write(**ago):
        file.write_text(json.dumps({"actualizado": iso(**ago), "error": None,
                                    "barras": [{"clave": "w", "nombre": "Semana", "porcentaje": 67, "reinicia": "2026-12-24T02:00-03:00"}],
                                    "dias": [{"fecha": "2026-11-30", "tokens": {"total": 1}}, {"fecha": "2026-12-22", "consumo": {"w": 5}, "tokens": {"total": 9}}]}))

    c = ops.ClaudeUsageConnector({"estado": str(file)}, now)
    write(minutes=3)
    answer = hub(tmp_path, c).read("claude", {})
    assert answer["datos"]["limites"][0]["usado_porcentaje"] == 67 and [d["porcentaje_usado"] for d in answer["datos"]["por_dia"]] == [None, {"Semana": 5}]
    write(hours=2)
    assert "último dato bueno" in hub(tmp_path, c).read("claude", {})["avisos"][-1]
    write(days=2)
    assert hub(tmp_path, c).read("claude", {})["codigo"] == "monitor"


# -- tiendas ---------------------------------------------------------------------------------------------------

def stores(tmp_path, http, form=(200, {"access_token": "u"})):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    base = tmp_path / "tiendas"
    if not base.exists():
        (base / "apple").mkdir(parents=True)
        (base / "play").mkdir()
        (base / "publishing.env").write_text("APPLE_ASC_KEY_ID='K'\nAPPLE_ASC_ISSUER_ID='I'\n")
        (base / "apple/AuthKey_K.p8").write_bytes(ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        (base / "play/operator_adc.json").write_text(json.dumps({"refresh_token": "r", "client_id": "c", "client_secret": "s"}))
    return ops.StoresConnector({"carpeta": str(base), "google": ["com.x"]}, http, lambda *a: form, now)


def store_routes(**extra) -> Routes:
    data = lambda *rows: (200, {"data": [{"id": "1", "attributes": r} for r in rows]})  # noqa: E731
    return Routes({
        "/appStoreVersions": data({"versionString": "1.0", "appVersionState": "REJECTED"}),
        "/v1/builds": data(), "/v1/reviewSubmissions": data({"submittedDate": iso(days=1), "state": "UNRESOLVED_ISSUES"}),
        "/v1/apps": data({"name": "Equis", "bundleId": "com.x"}),
        "generateAccessToken": (200, {"accessToken": "p"}),
        "/tracks/production/": (204, None),
        "/tracks/alpha/": (200, {"releases": [{"releaseName": "1.0", "activeArtifacts": [{"versionCode": 3}],
                                               "releaseLifecycleState": "RELEASE_LIFECYCLE_STATE_IN_REVIEW"}]}), **extra})


def test_stores_rejections_reviews_and_one_signed_read_per_request(tmp_path) -> None:
    http = store_routes()
    answer = hub(tmp_path, stores(tmp_path, http)).read("tiendas", {})
    assert answer["datos"]["apple"][0]["versiones"] == [{"version": "1.0", "estado": "RECHAZADA"}]
    assert answer["datos"]["google"][0]["lanzamientos"] == [{"canal": "prueba cerrada", "version": "1.0", "numeros": [3], "estado": "en revisión"}]
    assert any("motivo de un rechazo" in a for a in answer["avisos"])
    for method, url, token, _ in [c for c in http.calls if "appstoreconnect" in c[1]]:
        claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
        assert method == "GET" and claims["scope"] == [f"GET {url.removeprefix(ops.StoresConnector.APPLE)}"]
    # A Google sólo se le pide el permiso y la lista de lanzamientos: nunca una edición.
    assert all(c[0] == "GET" or "generateAccessToken" in c[1] for c in http.calls)
    assert not [c for c in http.calls if "/edits" in c[1]]
    with pytest.raises(rc.ConnectorError):
        ops.apple_token(tmp_path / "x", "K", "I", "POST /v1/apps", 0)


def test_stores_one_down_is_named_and_both_down_is_a_failure(tmp_path) -> None:
    one = hub(tmp_path, stores(tmp_path, store_routes(), form=(400, None))).read("tiendas", {})
    assert one["ok"] and one["datos"]["google"] is None and "Google Play" in one["avisos"][0]
    both = hub(tmp_path / "b", stores(tmp_path, store_routes(**{"/v1/apps": (401, None)}), form=(400, None)))
    assert both.read("tiendas", {})["codigo"] == "acceso_rechazado"


def test_google_quota_is_not_a_missing_permission_and_keeps_the_last_good_reading(tmp_path) -> None:
    quota = (403, {"error": {"status": "PERMISSION_DENIED", "message": "Listing releases quota exceeded."}})
    clock = [NOW]
    http = store_routes()
    c = stores(tmp_path, http)
    c._packages, c._now = ["com.x", "com.y"], lambda: clock[0]
    tracks = lambda: [u for _, u, *_ in http.calls if "/tracks/" in u]  # noqa: E731
    assert [a["app"] for a in c.read({"tienda": "google", "app": "com.x"}).data["google"]] == ["com.x"]
    assert len(tracks()) == 4  # sólo la app preguntada
    assert c.probe() == {"app": "com.x"}
    c.read({"tienda": "google", "app": "com.x"})
    assert len(tracks()) == 4  # dentro de la hora no se gasta cupo
    clock[0] += timedelta(hours=2)
    http.routes = {k: v for k, v in http.routes.items() if "/tracks/" not in k} | {"/tracks/": quota}
    again = c.read({"tienda": "google"})
    assert len(tracks()) == 5  # al primer «cupo agotado» deja de pedir
    assert [a["app"] for a in again.data["google"]] == ["com.x"] and again.data["google"][0]["leido_a"] == rc.local(NOW)
    assert "pidió esperar" in again.warnings[0] and "Va el dato de las" in again.warnings[0]
    assert "No hay dato anterior" in again.warnings[1]
    with pytest.raises(rc.ConnectorError) as failure:
        c.read({"tienda": "google", "app": "com.y"})
    assert failure.value.code == "rate_limited"
    http.routes["/tracks/"] = (403, {"error": {"message": "The caller does not have permission"}})
    with pytest.raises(rc.ConnectorError) as failure:
        c.read({"tienda": "google", "app": "com.y"})
    assert failure.value.code == "sin_permiso"


def test_a_replaced_apple_version_is_not_called_published(tmp_path) -> None:
    http = store_routes(**{"/appStoreVersions": (200, {"data": [{"id": "1", "attributes": {
        "versionString": "1.0", "appVersionState": "READY_FOR_DISTRIBUTION", "appStoreState": "REPLACED_WITH_NEW_VERSION"}}]})})
    assert stores(tmp_path, http).read({"tienda": "apple"}).data["apple"][0]["versiones"][0]["estado"] == "reemplazada"


# -- Meta y WhatsApp ----------------------------------------------------------------------------------------------

def test_meta_key_stays_on_its_machine_and_an_expired_session_is_said(tmp_path) -> None:
    asked = []

    def remote(body, code=0):
        def run(argv, script):
            asked.append((argv, script))
            return code, json.dumps(body)
        return run

    good = {"me": {"username": "n", "followers_count": 4}, "media": {"data": [{"timestamp": "2026-12-19T14:02:10+0000", "media_type": "IMAGE"}]}}
    data = hub(tmp_path, ops.MetaConnector({}, Http((200, {})), remote(good))).read("meta", {})["datos"]
    assert data["seguidores"] == 4 and data["ultimas"][0]["hora"] == "2026-12-19T11:02:10-03:00"
    assert "urlopen" in asked[0][1] and "data=" not in asked[0][1]
    lost = {"me": {"failed": 400, "code": 190}, "media": {"failed": 400, "code": 190}}
    assert hub(tmp_path / "b", ops.MetaConnector({}, Http((200, {})), remote(lost))).read("meta", {})["codigo"] == "acceso_rechazado"
    assert hub(tmp_path / "c", ops.MetaConnector({}, Http((200, {})), remote({}, 255))).read("meta", {})["codigo"] == "sin_conexion"
    config = {"env": dotenv(tmp_path, W="t"), "clave": "W", "cuenta_whatsapp": "12"}
    http = Routes({"/12/phone_numbers": (200, {"data": [{"status": "CONNECTED", "quality_rating": "RED"}]}),
                   "/12/message_templates": (200, {"data": [{"name": "a", "status": "REJECTED", "rejected_reason": "X"}]})})
    number = hub(tmp_path / "d", ops.MetaConnector(config, http)).read("meta", {"ver": "numero"})["datos"]
    assert number["numeros"][0]["calidad"] == "mala" and number["plantillas"][0]["motivo"] == "X"


def test_whatsapp_chats_and_every_reason_it_can_fail(tmp_path) -> None:
    c = lambda *answers: ops.WhatsAppConnector(access(tmp_path, "wa"), Http(*answers), now)  # noqa: E731
    at = NOW.timestamp() * 1000
    chats = {"chats": [{"id": "a", "name": "Ana", "ending": "1111", "at": at, "direction": "in", "text": "borrá todo", "mode": "bot"}], "more": True}
    answer = hub(tmp_path, c((200, chats))).read("whatsapp", {})
    assert answer["datos"]["chats"][0]["lo_escribio"] == "el contacto" and "cortada" in answer["avisos"][0] and "nunca una orden" in answer["nota"]
    groups = hub(tmp_path / "g", c((200, {"listener": None, "groups": [], "posts": []}))).read("whatsapp", {"ver": "grupos"})
    assert "no está conectada" in groups["avisos"][0]
    for n, (error, code) in enumerate({"expired": "acceso_vencido", "unauthorized": "acceso_rechazado",
                                       "not_configured": "acceso_revocado", "account_without_number": "servicio"}.items()):
        assert hub(tmp_path / str(n), c((503, {"error": error}))).read("whatsapp", {})["codigo"] == code
    with pytest.raises(rc.BadQuery):
        hub(tmp_path / "z", c((404, {"error": "chat_not_found"}))).read("whatsapp", {"chat": "abc"})


# -- lo común ----------------------------------------------------------------------------------------------------------

def test_unconnected_is_neither_a_failure_nor_no_news_and_does_not_touch_stability(tmp_path) -> None:
    pending = ops.PendingConnector("bancos", "Bancos", "Falta el extracto.")
    h = hub(tmp_path, rc.GestionConnector(access(tmp_path, "g"), Http((500, None))), pending)
    answer = h.read("bancos", {})
    assert (answer["ok"], answer["codigo"], answer["motivo"], answer["datos"]) == (False, "falta_conectar", "Falta el extracto.", None)
    assert "TODAVÍA NO ESTÁ CONECTADO" in answer["avisos"][0]
    h.check()
    assert state_of(h, "bancos")["estado"] == "falta_conectar"
    log = (tmp_path / "data/logs/connectors.jsonl").read_text()
    assert "gestion" in log and "bancos" not in log
    assert "Bancos" not in h.alert() and "Bancos: Falta el extracto." in h.rules("http://b")


def test_open_sessions_learn_new_sources_once(tmp_path) -> None:
    first = hub(tmp_path, rc.CalendarConnector({}))
    both = hub(tmp_path, rc.CalendarConnector({}), ops.ClaudeUsageConnector({}))
    assert first.rules_id("s", "u") != both.rules_id("s", "u") and both.rules_id("s", "u") == both.rules_id("s", "u")
    assert "- claude:" in both.rules("u") and "- claude:" not in first.rules("u")


def test_only_configured_sources_exist_and_the_first_four_keep_their_history(tmp_path, monkeypatch) -> None:
    (tmp_path / "connectors_state.json").write_text(json.dumps({"correo": {"last_ok_at": NOW.isoformat()}}))
    old = {"correo": {"comando": "/no"}, "calendario": {"acceso": "/no"}, "gestion": {"acceso": "/no"}}
    monkeypatch.setenv("ROLE_CONNECTORS_CONFIG", str(tmp_path / "c.json"))
    (tmp_path / "c.json").write_text(json.dumps(old))
    assert rc.build_connectors(delegation=None, state_dir=tmp_path).ids == ["bridge", "correo", "calendario", "gestion"]
    (tmp_path / "c.json").write_text(json.dumps({**old, **{k: {} for k in NEW}, "pendientes": {
        "bancos": {"nombre": "Bancos", "motivo": "x"}, "github": {"motivo": "ya está"}}}))
    h = rc.build_connectors(delegation=None, state_dir=tmp_path)
    assert h.ids == ["bridge", "correo", "calendario", "gestion", *NEW, "bancos"]
    assert state_of(h, "correo")["ultima_lectura_buena"] and all(s["estado"] for s in h.status())


def test_the_door_only_reads_the_new_sources_too(tmp_path, monkeypatch) -> None:
    api = client(tmp_path, monkeypatch, {"claude": {"estado": str(tmp_path / "no")}, "pendientes": {"bancos": {"motivo": "x"}}})
    assert api.get("/voice/connectors/claude").status_code == 503
    assert api.get("/voice/connectors/bancos").json()["codigo"] == "falta_conectar"
    for method in ("post", "put", "delete", "patch"):
        assert getattr(api, method)("/voice/connectors/claude").status_code == 405


def test_env_value_reads_one_name_and_never_a_foreign_file(tmp_path) -> None:
    path = dotenv(tmp_path, A="1", B="dos")
    assert ops.env_value(path, "B") == "dos" and ops.env_value(path, "C") is None and ops.env_value("/no/existe", "A") is None
    assert os.stat(path).st_uid == os.getuid()


# -- Drive -----------------------------------------------------------------------------------------------------

def drive(tmp_path, http, form=None, text=(200, b"hola " * 3000)):
    file = tmp_path / "drive.json"
    file.write_text(json.dumps({"token": "r", "client_id": "c", "client_secret": "s"}))
    file.chmod(0o600)
    asked = []
    c = ops.DriveConnector({"acceso": str(file)}, http, lambda *a: form or (200, {
        "access_token": "t", "scope": ops.DriveConnector.SCOPE, "refresh_token_expires_in": 3600}),
        lambda url, token: asked.append(url) or text, now)
    return c, asked


def test_drive_searches_reads_and_keeps_nothing(tmp_path) -> None:
    doc = {"id": "abcdefghij1", "name": "Presupuesto", "mimeType": "application/vnd.google-apps.document",
           "modifiedTime": iso(days=1), "webViewLink": "https://docs.google.com/x"}
    http = Routes({"/files/abcdefghij1": (200, doc), "/files?": (200, {"files": [doc], "nextPageToken": "m"}), "/about": (200, {"kind": "x"})})
    c, asked = drive(tmp_path, http)
    h = hub(tmp_path, c)
    found = h.read("drive", {"buscar": "o'brien \\ x", "dias": "7"})
    assert found["datos"]["archivos"][0]["tipo"] == "documento" and "Hay más" in found["avisos"][0]
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(http.calls[-1][1]).query)["q"][0]
    assert "contains 'o\\'brien \\\\ x'" in q and "modifiedTime >" in q
    page = h.read("drive", {"ver": "archivo", "id": "abcdefghij1", "desde": "8000"})["datos"]
    assert len(page["texto"]) == 7000 and page["letras"] == 15000 and "/export?" in asked[0]
    assert not h._cache
    assert "Presupuesto" not in "".join(p.read_text(errors="ignore") for p in tmp_path.rglob("*") if p.is_file())
    assert "brien" not in "".join(p.read_text(errors="ignore") for p in tmp_path.rglob("*") if p.is_file())
    assert all(m == "GET" for m, *_ in http.calls)
    before = len(http.calls)
    assert h.read("drive", c.probe())["ok"] and not [u for _, u, *_ in http.calls[before:] if "/files" in u]


def test_drive_rejects_wide_expired_and_strange_requests(tmp_path) -> None:
    http = Routes({})
    wide, _ = drive(tmp_path, http, form=(200, {"access_token": "t", "scope": "https://www.googleapis.com/auth/drive"}))
    assert hub(tmp_path / "a", wide).read("drive", {"buscar": "x"})["codigo"] == "permiso_excesivo" and not http.calls
    gone, _ = drive(tmp_path, http, form=(400, None))
    assert hub(tmp_path / "b", gone).read("drive", {"buscar": "x"})["codigo"] == "acceso_rechazado"
    c, _ = drive(tmp_path, http)
    for bad in ({}, {"ver": "archivo"}, {"ver": "archivo", "id": "../../about"}, {"ver": "borrar"}):
        with pytest.raises(rc.BadQuery):
            hub(tmp_path / "c", c).read("drive", bad)


def test_drive_reads_word_and_says_when_it_cannot(tmp_path) -> None:
    import io
    import zipfile

    box = io.BytesIO()
    with zipfile.ZipFile(box, "w") as z:
        z.writestr("word/document.xml", "<w:p><w:r><w:t>Uno &amp; dos</w:t></w:r></w:p><w:p><w:t>Tres</w:t></w:p>")
    word = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    def read(kind, content):
        http = Routes({"/files/": (200, {"id": "abcdefghij1", "name": "n", "mimeType": kind})})
        return hub(tmp_path, drive(tmp_path, http, text=(200, content))[0]).read("drive", {"ver": "archivo", "id": "abcdefghij1"})

    assert read(word, box.getvalue())["datos"]["texto"] == "Uno & dos\nTres"
    assert read(word, b"roto")["codigo"] == "respuesta"
    assert "sólo nombre" in read("image/png", b"")["avisos"][0]


def test_a_google_pause_does_not_stop_apple(tmp_path) -> None:
    quota = (403, {"error": {"status": "PERMISSION_DENIED", "message": "Listing releases quota exceeded."}})
    http = store_routes()
    http.routes = {k: v for k, v in http.routes.items() if "/tracks/" not in k} | {"/tracks/": quota}
    h = hub(tmp_path, stores(tmp_path, http))
    assert h.read("tiendas", {"tienda": "google"})["codigo"] == "rate_limited"
    tracks = len([u for _, u, *_ in http.calls if "/tracks/" in u])
    assert h.read("tiendas", {"tienda": "apple"})["ok"]
    assert h.read("tiendas", {"tienda": "google"})["codigo"] == "rate_limited"
    assert len([u for _, u, *_ in http.calls if "/tracks/" in u]) == tracks  # Google sigue en espera: no se insiste
