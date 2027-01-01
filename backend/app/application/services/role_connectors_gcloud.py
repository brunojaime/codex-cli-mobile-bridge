"""Google Cloud y Firebase: proyectos, servicios, avisos al teléfono, cupos y facturación. Sólo lectura.

Usa una cuenta de servicio propia con dos roles de lectura por proyecto (docs/conectores.md), ajena al permiso de Google con que se
leen Drive, Gmail y las reuniones. Antes de leer le pregunta a Google qué puede hacer esa cuenta: si puede cambiar algo o
ver datos de clientes, no se usa. Nunca se piden mensajes, destinatarios, claves ni usuarios: sólo nombres y cantidades.

Contar pedidos, fallas y cupos va por Cloud Monitoring, que exige facturación en el proyecto de la cuenta aunque el uso sea gratis. Por eso está
apagado (``contar``) y, encendido, frena solo al llegar a ``MONTH_LIMIT``: una décima parte de lo que Google regala por mes.
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import urllib.parse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from backend.app.application.services.role_connectors import BadQuery, ConnectorError, Reading, _int, http_json, local
from backend.app.application.services.role_connectors_extra import Closed, Get, get_json
from backend.app.application.services.role_connectors_ops import READ_ONLY, http_form, rejected, together, utcnow, view

AUTH = "https://www.googleapis.com/auth/"
TOKEN_URL = "https://oauth2.googleapis.com/token"
PROJECT = r"[a-z][a-z0-9-]{4,28}[a-z0-9]"
API = "serviceruntime.googleapis.com"
NO_LIMIT = 2 ** 62
MONTH_LIMIT, PAGE = 100_000, 1000
NOT_COUNTED = ("Cuántos pedidos hubo, cuántos fallaron y cuánto cupo se usó no se lee todavía: Google exige facturación para contarlo. "
               "«null» es «no se sabe», no cero.")


def service_assertion(access: dict, scope: str, now: float) -> str:
    """El pedido de sesión firmado con la clave de la cuenta. La clave no sale de esta máquina."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    enc = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=")  # noqa: E731
    try:
        head = enc(json.dumps({"alg": "RS256", "typ": "JWT", "kid": access["key_id"]}).encode())
        body = enc(json.dumps({"iss": access["client_email"], "scope": scope, "aud": TOKEN_URL, "iat": int(now), "exp": int(now) + 3600}).encode())
        key = serialization.load_pem_private_key(access["token"].encode(), password=None)
        return b".".join((head, body, enc(key.sign(head + b"." + body, padding.PKCS1v15(), hashes.SHA256())))).decode()
    except (KeyError, ValueError, TypeError, AttributeError):
        raise ConnectorError("sin_acceso", "El acceso guardado está incompleto.") from None


def number(value: Any) -> float:
    """El valor de un punto de Monitoring. Los enteros llegan como texto."""
    value = value if isinstance(value, dict) else {}
    found = next((value[k] for k in ("int64Value", "doubleValue") if k in value), None)
    if found is None:
        raise ConnectorError("respuesta", "Google Cloud respondió algo que no entiendo.")
    return float(found)


class GoogleCloudConnector(Closed):
    id, name, service = "googlecloud", "Google Cloud y Firebase", "Google Cloud"
    permission = READ_ONLY
    params = frozenset({"ver", "proyecto", "dias"})
    cache_seconds = 900.0
    usage = ("googlecloud: proyectos de Google Cloud y Firebase y si tienen facturación activa; ver=servicios (qué usa cada uno), ver=avisos (entrega de "
             "los avisos en Android y fallas por motivo), ver=consumo (uso frente a los cupos, dias=7); con proyecto=<id> mira uno solo")
    # Lista cerrada: dirección y el permiso más chico que Google acepta para ella.
    READS = (
        (rf"https://cloudresourcemanager\.googleapis\.com/v1/projects(/{PROJECT})?", "cloud-platform.read-only"),
        (rf"https://cloudbilling\.googleapis\.com/v1/projects/{PROJECT}/billingInfo", "cloud-billing.readonly"),
        (rf"https://serviceusage\.googleapis\.com/v1/projects/{PROJECT}/services", "cloud-platform.read-only"),
        (rf"https://monitoring\.googleapis\.com/v3/projects/{PROJECT}/timeSeries", "monitoring.read"),
        (rf"https://firebase\.googleapis\.com/v1beta1/projects/{PROJECT}/androidApps", "firebase.readonly"),
        # Google no ofrece un permiso de lectura para ésta: el límite lo ponen los roles de la cuenta.
        (rf"https://fcmdata\.googleapis\.com/v1beta1/projects/{PROJECT}/androidApps/[\w:]+/deliveryData", "cloud-platform"),
    )
    # Lo que esta cuenta no tiene que poder: cambiar algo, mandar avisos o ver datos de clientes y claves.
    FORBIDDEN = ("resourcemanager.projects.setIamPolicy", "resourcemanager.projects.delete", "serviceusage.services.enable",
                 "iam.serviceAccountKeys.create", "cloudmessaging.messages.create", "firebaseauth.users.get", "datastore.entities.get",
                 "storage.objects.get", "secretmanager.versions.access")
    STATES = {"ACTIVE": "activo", "DELETE_REQUESTED": "pedido de borrado", "DELETE_IN_PROGRESS": "borrándose"}
    CODES = {"400": "pedido mal armado o teléfono inválido", "401": "credencial rechazada", "403": "sin permiso para enviar",
             "404": "el teléfono ya no está registrado (app borrada o permiso retirado)", "429": "demasiados envíos seguidos",
             "500": "falla de Google", "502": "falla de Google", "503": "Google no disponible", "504": "Google tardó demasiado"}
    OUTCOMES = {"delivered": "entregados", "pending": "pendientes", "collapsed": "reemplazados por otro más nuevo",
                "droppedTooManyPendingMessages": "descartados: demasiados pendientes", "droppedAppForceStopped": "descartados: app detenida a la fuerza",
                "droppedDeviceInactive": "descartados: teléfono inactivo", "droppedTtlExpired": "descartados: vencieron"}
    DELIVERY = "fcmdata.deliverydata.list"
    PAGES = 20

    def __init__(self, config: dict, get: Get = get_json, form=http_form, now: Callable[[], datetime] = utcnow, ask=http_json) -> None:
        super().__init__(config, get, now)
        self._form, self._post = form, ask
        listed = config.get("proyectos")
        self._expected = [p for p in listed if isinstance(p, str)] if isinstance(listed, list) else []
        self._sessions: dict[tuple[str, str], tuple[datetime, str]] = {}
        self._safe: dict[tuple[str, str], tuple[datetime, bool]] = {}
        self._counting = config.get("contar") is True
        self._used = Path(self._file).expanduser().with_suffix(".uso")
        self._lock = threading.Lock()

    # -- pedidos ----------------------------------------------------------------------------------------
    def _session(self, scope: str) -> str:
        access = self.access()
        key = (str(access.get("key_id")), scope)
        with self._lock:
            held = self._sessions.get(key)
            if held and held[0] > self._now():
                return held[1]
            status, body = self._form(TOKEN_URL, {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                                  "assertion": service_assertion(access, AUTH + scope, self._now().timestamp())})
            if status in (400, 401):
                raise ConnectorError("acceso_rechazado", "Google no acepta el acceso: venció o fue revocado.")
            if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
                raise rejected("Google", status if status != 200 else 502)
            self._sessions[key] = (self._now() + timedelta(minutes=50), body["access_token"])
            return body["access_token"]

    def _read(self, url: str, **query: Any) -> dict:
        scope = next((s for pattern, s in self.READS if re.fullmatch(pattern, url)), None)
        if scope is None:
            raise ConnectorError("solo_lectura", "Este acceso sólo lee.")
        clean = {k: v for k, v in query.items() if v not in (None, "")}
        status, body = self._request(url + ("?" + urllib.parse.urlencode(clean, doseq=True) if clean else ""),
                                     {"Authorization": f"Bearer {self._session(scope)}"})
        if status != 200:
            raise self._rejected(status, body)
        if not isinstance(body, dict):
            raise self._unknown(status, body)
        return body

    def _rejected(self, status: int, body: Any) -> ConnectorError:
        error = body.get("error") if isinstance(body, dict) else None
        details = error.get("details") if isinstance(error, dict) else None
        if status == 403 and isinstance(error, dict) and "requires billing" in str(error.get("message")):
            return ConnectorError("falta_facturacion", "Google exige facturación activa para esa lectura.")
        if status == 403 and any(isinstance(d, dict) and d.get("reason") == "SERVICE_DISABLED" for d in details or []):
            return ConnectorError("sin_habilitar", "Esa lectura no está habilitada en Google Cloud.")
        return rejected(self.service, status)

    def _all(self, url: str, key: str, **query: Any) -> list[dict]:
        """Todas las páginas. Google omite la lista cuando no hay nada, pero una forma rara no es «nada»."""
        rows: list[dict] = []
        page = ""
        for _ in range(self.PAGES):
            if key == "timeSeries":
                self._spend(PAGE, PAGE)  # Se reserva la página entera: dos lecturas a la vez no pasan juntas el tope.
            body = self._read(url, **query, pageToken=page)
            found = body.get(key, [])
            if key == "timeSeries" and isinstance(found, list):
                self._spend(max(1, len(found)) - PAGE)
            if not isinstance(found, list) or (key not in body and set(body) - {"nextPageToken", "unit"}):
                raise self._unknown(200, body)
            rows += found
            page = body.get("nextPageToken") or ""
            if not page:
                return rows
        raise ConnectorError("respuesta", "Google Cloud tiene más datos de los que puedo leer de una vez: pedí un solo proyecto.")

    def _check(self, project: str) -> bool:
        """Le pregunta a Google qué puede hacer esta cuenta ahí, y devuelve si ve la entrega de avisos. No cambia nada, y se repite cada hora."""
        key = (str(self.access().get("key_id")), project)
        held = self._safe.get(key)
        if held and held[0] > self._now():
            return held[1]
        status, body = self._post("POST", f"https://cloudresourcemanager.googleapis.com/v1/projects/{project}:testIamPermissions",
                                  self._session("cloud-platform.read-only"), {"permissions": [*self.FORBIDDEN, self.DELIVERY]})
        if status != 200:
            raise self._rejected(status, body)
        if not isinstance(body, dict) or set(body) - {"permissions"}:
            raise self._unknown(status, body)
        can = set(body.get("permissions") or [])
        if can - {self.DELIVERY}:
            raise ConnectorError("permiso_excesivo", "El acceso permite más que leer: no lo uso.")
        self._safe[key] = (self._now() + timedelta(hours=1), bool(can))
        return bool(can)

    def _spend(self, series: int, reserve: int = 0) -> None:
        """Anota lo leído en el mes. Sin lugar para otra página entera, o sin poder anotar, no se pide: así no puede salir del tramo gratis."""
        with self._lock:
            month = self._now().strftime("%Y-%m")
            try:
                held = json.loads(self._used.read_text(encoding="utf-8"))
                used = int(held["series"]) if held["mes"] == month else 0
            except FileNotFoundError:
                used = 0
            except (OSError, ValueError, KeyError, TypeError):
                raise ConnectorError("tope_propio", "No pude leer cuánto se usó este mes de lo que Google regala: no cuento más.") from None
            if used + reserve > MONTH_LIMIT:
                raise ConnectorError("tope_propio", "Se llegó al tope propio de este mes para no salir de lo que Google regala: se vuelve a contar el mes que viene.")
            try:
                tmp = self._used.with_suffix(".uso.tmp")
                tmp.write_text(json.dumps({"mes": month, "series": used + series}), encoding="utf-8")
                os.replace(tmp, self._used)
            except OSError:
                raise ConnectorError("tope_propio", "No pude anotar cuánto se usa de lo que Google regala: no cuento más.") from None

    def _series(self, project: str, filter: str, days: int, align: str, by: tuple[str, ...], reduce: str = "REDUCE_SUM",
                seconds: int | None = None, **more: Any) -> list[dict]:
        if not self._counting:
            raise ConnectorError("falta_facturacion", NOT_COUNTED)
        end = self._now().replace(microsecond=0)
        stamp = lambda at: at.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        return self._all(f"https://monitoring.googleapis.com/v3/projects/{project}/timeSeries", "timeSeries", **{
            "filter": filter, "interval.startTime": stamp(end - timedelta(days=days)), "interval.endTime": stamp(end),
            "aggregation.alignmentPeriod": f"{seconds or days * 86400}s", "aggregation.perSeriesAligner": align,
            "aggregation.crossSeriesReducer": reduce, "aggregation.groupByFields": list(by), "pageSize": PAGE, **more})

    @staticmethod
    def _labels(row: dict) -> dict[str, str]:
        return {**((row.get("resource") or {}).get("labels") or {}), **((row.get("metric") or {}).get("labels") or {})}

    # -- lecturas ---------------------------------------------------------------------------------------
    def projects(self, wanted: str | None, warnings: list[str]) -> list[dict]:
        rows = self._all("https://cloudresourcemanager.googleapis.com/v1/projects", "projects", pageSize=200)
        found = [{"id": p["projectId"], "nombre": p.get("name"), "estado": self.STATES.get(p.get("lifecycleState"), p.get("lifecycleState"))} for p in rows]
        seen = {p["id"] for p in found}
        lost = [p for p in self._expected if p not in seen]
        if lost:
            warnings.append("No pude leer estos proyectos (se borraron o se quitó el permiso): " + ", ".join(lost) + ".")
        if not found:
            raise ConnectorError("sin_permiso", "El acceso no ve ningún proyecto: falta darle los roles de lectura.")
        if wanted:
            found = [p for p in found if p["id"] == wanted]
            if not found:
                raise BadQuery("No veo ese proyecto. Se puede: " + ", ".join(sorted(seen)) + ".")
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(self._check, [p["id"] for p in found if p["estado"] == "activo"]))
        return sorted(found, key=lambda p: p["id"])

    def _services(self, project: str) -> list[dict]:
        rows = self._all(f"https://serviceusage.googleapis.com/v1/projects/{project}/services", "services",
                         filter="state:ENABLED", pageSize=200, fields="nextPageToken,services(name,config(name,title))")
        return [{"servicio": s["name"].rsplit("/", 1)[-1], "nombre": (s.get("config") or {}).get("title")} for s in rows]

    def _billing(self, project: str) -> tuple[bool, bool]:
        """Si puede cobrar, y si tiene una cuenta de facturación vinculada: con la cuenta cerrada, hay vínculo y no cobra."""
        # Google omite el campo cuando es «no».
        body = self._read(f"https://cloudbilling.googleapis.com/v1/projects/{project}/billingInfo")
        if "name" not in body and "projectId" not in body:
            raise self._unknown(200, body)
        return body.get("billingEnabled", False) is True, bool(body.get("billingAccountName"))

    def _requests(self, project: str, days: int, by: tuple[str, ...], service: str | None = None) -> list[tuple[dict, int]]:
        only = f' AND resource.labels.service="{service}"' if service else ""
        rows = self._series(project, f'metric.type="{API}/api/request_count" AND resource.type="consumed_api"{only}', days, "ALIGN_SUM", by)
        return [(self._labels(r), int(sum(number(p.get("value")) for p in r.get("points") or []))) for r in rows]

    def _pushes(self, project: str, days: int) -> dict[str, Any]:
        """Cómo respondió Google a cada envío. Aceptado no es recibido: eso sólo se sabe en Android, y tarde."""
        codes: dict[str, int] = defaultdict(int)
        for labels, count in self._requests(project, days, ("metric.labels.response_code",), "fcm.googleapis.com"):
            codes[labels.get("response_code") or "sin código"] += count
        total, good = sum(codes.values()), sum(n for c, n in codes.items() if c.startswith("2"))
        gone = codes.get("404", 0)
        return {"pedidos": total, "aceptados": good, "telefonos_dados_de_baja": gone, "fallas": total - good - gone,
                "motivos": [{"codigo": c, "motivo": self.CODES.get(c, "otro motivo"), "cantidad": n}
                            for c, n in sorted(codes.items(), key=lambda x: -x[1]) if n and not c.startswith("2")]}

    def _delivery(self, project: str) -> list[dict]:
        apps = self._all(f"https://firebase.googleapis.com/v1beta1/projects/{project}/androidApps", "apps", pageSize=100)
        out = []
        for app in apps:
            rows = self._all(f"https://fcmdata.googleapis.com/v1beta1/projects/{project}/androidApps/{app['appId']}/deliveryData",
                             "androidDeliveryData", pageSize=1000)
            days, unknown = [], 0
            for r in rows:
                data, day = r.get("data") or {}, r.get("date") or {}
                if "countMessagesAccepted" not in data:
                    unknown += 1  # Google manda el día vacío cuando no da el número. No es cero.
                    continue
                percents = data.get("messageOutcomePercents") or {}
                days.append({"dia": f"{day.get('year', 0):04}-{day.get('month', 0):02}-{day.get('day', 0):02}", "aceptados": int(data["countMessagesAccepted"]),
                             "porcentajes": {self.OUTCOMES[k]: round(float(v), 1) for k, v in percents.items() if k in self.OUTCOMES and v}})
            out.append({"app": app.get("packageName") or app.get("displayName"), "dias": sorted(days, key=lambda d: d["dia"]), "dias_sin_dato": unknown})
        return out

    @staticmethod
    def _period(limit: str) -> str | None:
        """Cada cuánto se renueva un cupo, según su nombre. Los cupos por persona no se comparan con el total del proyecto."""
        if re.search(r"per-?(user|visitor)", limit, re.I):
            return None
        if re.search(r"per-?minute", limit, re.I):
            return "por minuto"
        if re.search(r"per-?day", limit, re.I):
            return "por día"
        return None if re.search(r"per-?\d*(second|hour|week|month)", limit, re.I) else "en total"

    def _quotas(self, project: str, days: int) -> dict[str, Any]:
        keys = ("resource.labels.service", "resource.labels.location", "metric.labels.quota_metric")
        name = lambda labels: (labels.get("service"), labels.get("location"), labels.get("quota_metric"))  # noqa: E731
        kind = lambda metric: f'metric.type="{API}/quota/{metric}" AND resource.type="consumer_quota"'  # noqa: E731
        top = lambda rows: {name(self._labels(r)): max((number(p.get("value")) for p in r.get("points") or []), default=0.0) for r in rows}  # noqa: E731
        peak = {"secondaryAggregation.alignmentPeriod": f"{days * 86400}s", "secondaryAggregation.perSeriesAligner": "ALIGN_MAX"}
        used = {
            "por minuto": top(self._series(project, kind("rate/net_usage"), days, "ALIGN_SUM", keys, seconds=60, **peak)),
            "por día": top(self._series(project, kind("rate/net_usage"), days, "ALIGN_SUM", keys, seconds=86400)),
            "en total": top(self._series(project, kind("allocation/usage"), days, "ALIGN_MAX", keys, seconds=86400))}
        services = sorted({str(k[0]) for group in used.values() for k, v in group.items() if v})
        rows, unmatched = [], {(p, k) for p in ("por minuto", "en total") for k, v in used[p].items() if v}
        if services:
            only = " AND resource.labels.service=one_of(" + ",".join(f'"{s}"' for s in services) + ")"
            for r in self._series(project, kind("limit") + only, 1, "ALIGN_MAX", (*keys, "metric.labels.limit_name"), "REDUCE_MAX"):
                labels = self._labels(r)
                period, limit = self._period(labels.get("limit_name") or ""), max((number(p.get("value")) for p in r.get("points") or []), default=-1.0)
                use = used[period].get(name(labels)) if period else None
                if not use:
                    continue
                unmatched -= {("por minuto" if period == "por día" else period, name(labels))}
                if 0 < limit < NO_LIMIT:
                    rows.append({"servicio": labels.get("service"), "cupo": labels.get("quota_metric"), "periodo": period, "region": labels.get("location"),
                                 "uso_maximo": int(use), "limite": int(limit), "porcentaje": round(use * 100 / limit, 1)})
        over = self._series(project, kind("exceeded"), days, "ALIGN_COUNT_TRUE", (*keys, "metric.labels.limit_name"))
        passed = [{"servicio": x.get("service"), "cupo": x.get("quota_metric"), "limite": x.get("limit_name")}
                  for r in over if any(number(p.get("value")) for p in r.get("points") or []) for x in [self._labels(r)]]
        return {"cupos": sorted(rows, key=lambda r: -r["porcentaje"])[:15], "se_pasaron": passed, "sin_comparar": len(unmatched)}

    def probe(self) -> dict[str, str]:
        return {"dias": "1"}

    def read(self, params: dict[str, str]) -> Reading:
        what = view(params, ("resumen", "servicios", "avisos", "consumo"))
        days = _int(params, "dias", 7, 1, 30)
        warnings: list[str] = []
        projects = self.projects(params.get("proyecto"), warnings)
        active = {p["id"]: p for p in projects if p["estado"] == "activo"}
        every = lambda job, label: together({i: lambda i=i: job(i) for i in active}, warnings, label) if active else {}  # noqa: E731

        def counted(job, label):
            """Lo que se cuenta aparte: si falla en todos, se dice una vez y el resto de la lectura sale igual."""
            try:
                return every(job, label) if self._counting else {}
            except ConnectorError as exc:
                warnings.append(f"No pude leer {label}: {exc.reason}")
                return {}

        data: dict[str, Any] = {"dias": days, "proyectos": projects}
        if what == "resumen":
            services, billing = every(self._services, "los servicios"), every(self._billing, "la facturación")
            pushes = counted(lambda i: self._pushes(i, days), "los avisos al teléfono")
            for i, p in active.items():
                names = {s["servicio"] for s in services[i]} if i in services else None
                p |= {"facturacion_activa": billing[i][0] if i in billing else None, "cuenta_de_facturacion_vinculada": billing[i][1] if i in billing else None,
                      "servicios_habilitados": None if names is None else len(names),
                      "firebase": None if names is None else "firebase.googleapis.com" in names, "avisos": pushes.get(i)}
            warnings.append("El importe gastado no se puede leer: Google sólo lo entrega si se exporta a BigQuery, que puede cobrar. Está en su consola.")
        elif what == "servicios":
            services = every(self._services, "los servicios")
            used = counted(lambda i: self._requests(i, days, ("resource.labels.service", "metric.labels.response_code_class")), "el uso de los servicios")
            for i, p in active.items():
                calls: dict[str, list[int]] = defaultdict(lambda: [0, 0])
                for labels, count in used.get(i, []):
                    calls[labels.get("service") or ""][0] += count
                    calls[labels.get("service") or ""][1] += 0 if (labels.get("response_code_class") or "").startswith("2") else count
                p["servicios"] = None if i not in services else sorted(
                    ({**s, "pedidos": calls[s["servicio"]][0] if i in used else None, "con_error": calls[s["servicio"]][1] if i in used else None}
                     for s in services[i]), key=lambda s: (-(s["pedidos"] or 0), s["servicio"]))
            if self._counting:
                warnings.append("Un servicio sin pedidos puede estar en uso desde la consola: Google cuenta sólo los que se hacen por programa.")
        elif what == "avisos":
            pushes = counted(lambda i: self._pushes(i, days), "los avisos al teléfono")
            firebase = [i for i in active if self._check(i)]
            arrived = together({i: lambda i=i: self._delivery(i) for i in firebase}, warnings, "la entrega en Android") if firebase else {}
            for i, p in active.items():
                p |= {"avisos": pushes.get(i), "entrega_android": arrived.get(i)}
            if any(app["dias_sin_dato"] for apps in arrived.values() for app in apps):
                warnings.append("Google no dio el número de algunos días («dias_sin_dato»): no significa que no hubo avisos ni que llegaron.")
            warnings += ["«Aceptado» es que Google lo tomó, no que llegó.",
                         "La entrega sólo se conoce en Android, con hasta 5 días de demora y de teléfonos que comparten datos de uso. En iPhone y web Google no la informa por acá."]
        else:
            quotas = every(lambda i: self._quotas(i, days), "el consumo") if self._counting else {}
            for i, p in active.items():
                p["consumo"] = quotas.get(i)
            if any(q["sin_comparar"] for q in quotas.values()):
                warnings.append("Algunos usos no tienen un cupo comparable (son por persona o Google no lo informa): van contados en «sin_comparar».")
            if self._counting:
                warnings.append("Son los 15 cupos más usados de cada proyecto, con su pico en esos días.")
        if not self._counting:
            warnings.insert(0, NOT_COUNTED)
        off = [p["id"] for p in projects if p["id"] not in active]
        if off:
            warnings.append("No leí el detalle de los proyectos que no están activos: " + ", ".join(off) + ".")
        return Reading(source="Google Cloud y Firebase", warnings=warnings, data={"desde": local(self._now() - timedelta(days=days)), **data})
