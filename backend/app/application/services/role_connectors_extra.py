"""Tercera tanda de fuentes de los roles: plata, grupos de WhatsApp, dominios y las que esperan permiso.

Misma puerta y misma respuesta que ``role_connectors``. Las credenciales que existen para cobrar o publicar (Mercado
Pago, Whop, PayPal, Expo) también escriben: acá sólo se puede armar un ``GET`` a una dirección de la lista cerrada de
cada conector, y el rol nunca recibe la credencial. Cada acceso vive en ``~/.private/nienfos-conectores/<id>.json``.

Las fuentes sin permiso todavía (``WAITING``) están programadas igual: se encienden al agregar su sección en
``conectores.json`` y su acceso, sin tocar código.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import logging
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from backend.app.application.services.role_connectors import (
    ART,
    MAX_BODY,
    BadQuery,
    ConnectorError,
    Reading,
    _int,
    _no_redirect,
    day_text,
    http_json,
    local,
    parse_at,
    read_access,
)
from backend.app.application.services.role_connectors_ops import (
    ACCESS_DIR,
    CLOSED_LIST,
    READ_ONLY,
    http_form,
    rejected,
    utcnow,
    view,
)

Get = Callable[[str, dict[str, str]], tuple[int, Any]]
logger = logging.getLogger(__name__)


def get_json(url: str, headers: dict[str, str], timeout: float = 25.0) -> tuple[int, Any]:
    """Un GET y nada más: por acá no se puede cobrar, devolver ni publicar."""
    if urllib.parse.urlsplit(url).scheme != "https":
        raise ConnectorError("configuracion", "La dirección no es segura (https).")
    request = urllib.request.Request(url, method="GET", headers={
        "Accept": "application/json", "User-Agent": "nienfos-bridge-conectores/1", **headers})
    try:
        with _no_redirect().open(request, timeout=timeout) as response:
            status, raw = response.status, response.read(MAX_BODY + 1)
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read(MAX_BODY + 1)
    except (OSError, ValueError):
        raise ConnectorError("sin_conexion", "No responde (red o servicio caído).") from None
    if len(raw) > MAX_BODY:
        raise ConnectorError("respuesta", "Respondió demasiados datos: hay que pedir menos.")
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, None


class Closed:
    """Credencial propia y lista cerrada de direcciones, todas de lectura."""

    id = name = service = ""
    HOST = ""
    PATHS: tuple[str, ...] = ()
    cache_seconds = 60.0
    permission = CLOSED_LIST

    def __init__(self, config: dict, get: Get = get_json, now: Callable[[], datetime] = utcnow) -> None:
        self._config = config
        self._file = config.get("acceso") or f"{ACCESS_DIR}/{self.id}.json"
        self._request = get
        self._now = now

    def access(self) -> dict[str, Any]:
        return read_access(self._file)

    def probe(self) -> dict[str, str]:
        return {}

    def _headers(self, access: dict) -> dict[str, str]:
        return {"Authorization": f"Bearer {access['token']}"}

    def _get(self, path: str, **query: Any) -> Any:
        if not any(re.fullmatch(p, path) for p in self.PATHS):
            raise ConnectorError("solo_lectura", "Este acceso sólo lee.")
        clean = {k: v for k, v in query.items() if v not in (None, "")}
        url = self.HOST + path + ("?" + urllib.parse.urlencode(clean, doseq=True, quote_via=urllib.parse.quote) if clean else "")
        status, body = self._request(url, self._headers(self.access()))
        if status != 200:
            raise self._rejected(status, body)
        if body is None:
            raise self._unknown(status, body)
        return body

    def _unknown(self, status: int, body: Any) -> ConnectorError:
        return ConnectorError("respuesta", f"{self.service} respondió algo que no entiendo.")

    def _rejected(self, status: int, body: Any) -> ConnectorError:
        return rejected(self.service, status)

    def _rows(self, body: Any, key: str) -> list[dict]:
        rows = body.get(key) if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise ConnectorError("respuesta", f"{self.service} respondió algo que no entiendo.")
        return rows


def amount(value: Any, currency: str | None) -> str:
    number = f"{float(value or 0):,.2f}".replace(",", "·").replace(".", ",").replace("·", ".")
    return f"{(currency or '').upper()} {number}".strip()


def paypal_session(host: str, client: str, secret: str) -> tuple[int, Any]:
    """El único POST de PayPal: canjear la clave por una sesión. No mueve nada."""
    request = urllib.request.Request(f"{host}/v1/oauth2/token", data=b"grant_type=client_credentials", method="POST", headers={
        "Authorization": "Basic " + base64.b64encode(f"{client}:{secret}".encode()).decode(), "Accept": "application/json"})
    try:
        with _no_redirect().open(request, timeout=25) as response:
            return response.status, json.loads(response.read(200_000))
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (OSError, ValueError):
        raise ConnectorError("sin_conexion", "PayPal no responde.") from None


# -- Mercado Pago -----------------------------------------------------------------------------------

class MercadoPagoConnector(Closed):
    id, name, service = "mercadopago", "Mercado Pago (cuenta de Bruno)", "Mercado Pago"
    HOST = "https://api.mercadopago.com"
    PATHS = (r"/users/me", r"/v1/payments/search")
    params = frozenset({"dias", "ver", "limite"})
    usage = ("mercadopago: lo que entró en la cuenta (dias=7); ver=todo suma los pagos y compras que hizo Bruno, que "
             "son gastos y no ingresos. Un ingreso no es siempre un cobro de un cliente: puede ser plata propia")
    KINDS = {"regular_payment": "cobro", "recurring_payment": "suscripción", "money_transfer": "transferencia",
             "account_fund": "ingreso a la cuenta", "pos_payment": "cobro con QR o punto de venta"}
    STATES = {"approved": "acreditado", "refunded": "devuelto", "charged_back": "contracargo", "rejected": "rechazado",
              "cancelled": "cancelado", "pending": "pendiente", "in_process": "en revisión", "in_mediation": "en reclamo",
              "authorized": "autorizado, sin cobrar"}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._me: int | None = None

    def read(self, params: dict[str, str]) -> Reading:
        everything = view(params, ("ingresos", "todo")) == "todo"
        days, limit = _int(params, "dias", 7, 1, 60), _int(params, "limite", 100, 1, 300)
        if self._me is None:
            me = self._get("/users/me").get("id")
            if not me:
                raise ConnectorError("respuesta", "Mercado Pago no dijo de quién es la cuenta.")
            self._me = int(me)
        rows: list[dict] = []
        total = 0
        # Por última modificación: una devolución o un contracargo de un pago viejo también cuenta.
        while len(rows) < limit:
            body = self._get("/v1/payments/search", sort="date_last_updated", criteria="desc", range="date_last_updated",
                             begin_date=f"NOW-{days}DAYS", end_date="NOW", limit=min(100, limit - len(rows)), offset=len(rows))
            page = self._rows(body, "results")
            total = int((body.get("paging") or {}).get("total") or 0)
            rows += page
            if not page or len(rows) >= total:
                break
        out = []
        for p in rows:
            collector = (p.get("collector") or {}).get("id") or p.get("collector_id")
            income = str(collector) == str(self._me)
            if not income and not everything:
                continue
            kind = self.KINDS.get(p.get("operation_type"), p.get("operation_type"))
            out.append({
                "id": str(p["id"]), "sentido": "entró" if income else "salió",
                "tipo": kind if income else {"cobro": "compra o pago"}.get(kind, kind),
                "estado": self.STATES.get(p.get("status"), p.get("status")),
                "importe": amount(p.get("transaction_amount"), p.get("currency_id")),
                "devuelto": amount(p["transaction_amount_refunded"], p.get("currency_id"))
                if p.get("transaction_amount_refunded") else None,
                "concepto": (p.get("description") or "")[:120] or None, "por_sistema": bool(p.get("external_reference")),
                "hora": local(p.get("date_approved") or p.get("date_created")), "cambio": local(p.get("date_last_updated")),
            })
        warnings = [f"Hay {total} movimientos: se leyeron los {len(rows)} más nuevos."] if total > len(rows) else []
        if not everything:
            warnings.append("Sólo ingresos: los pagos y compras de Bruno no se listan (ver=todo).")
        return Reading(source=f"Mercado Pago (cuenta terminada en {str(self._me)[-4:]})", warnings=warnings,
                       data={"dias": days, "cantidad": len(out), "movimientos": out}, expires_at=self.access().get("expiresAt"))


# -- Whop ----------------------------------------------------------------------------------------------

class WhopConnector(Closed):
    id, name, service = "whop", "Whop (cobros con tarjeta)", "Whop"
    HOST = "https://api.whop.com"
    PATHS = (r"/api/v5/company/payments",)
    params = frozenset({"limite"})
    usage = "whop: últimos cobros con tarjeta y su estado (limite=20)"

    def read(self, params: dict[str, str]) -> Reading:
        rows = self._rows(self._get("/api/v5/company/payments", per=_int(params, "limite", 20, 1, 50)), "data")
        stamp = lambda s: local(datetime.fromtimestamp(s, timezone.utc)) if s else None  # noqa: E731
        return Reading(source="Whop (empresa de Nienfos)", expires_at=self.access().get("expiresAt"), data={
            "cantidad": len(rows), "cobros": [{
                "id": p["id"], "estado": "devuelto" if p.get("refunded_at") else {"paid": "cobrado", "open": "sin pagar",
                    "void": "anulado", "draft": "borrador"}.get(p.get("status"), p.get("status")),
                "importe": amount(p.get("final_amount"), p.get("currency")), "suscripcion": p.get("membership_id"),
                "hora": stamp(p.get("paid_at") or p.get("created_at")),
                "proximo_intento": stamp(p.get("next_payment_attempt"))} for p in rows]})


# -- PayPal --------------------------------------------------------------------------------------------------

class PayPalConnector(Closed):
    id, name, service = "paypal", "PayPal", "PayPal"
    HOST = "https://api-m.paypal.com"
    PATHS = (r"/v1/customer/disputes", r"/v1/reporting/transactions")
    params = frozenset({"dias"})
    usage = "paypal: reclamos abiertos y, si PayPal lo habilitó, movimientos (dias=7)"

    def __init__(self, config: dict, get: Get = get_json, enter=paypal_session, now: Callable[[], datetime] = utcnow) -> None:
        super().__init__(config, get, now)
        self._enter = enter
        self._session: tuple[datetime, str] | None = None

    def _headers(self, access: dict) -> dict[str, str]:
        if self._session is None or self._session[0] <= self._now():
            status, body = self._enter(self.HOST, str(access.get("client_id")), access["token"])
            if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
                raise rejected("PayPal", status if status != 200 else 502)
            self._session = (self._now() + timedelta(seconds=int(body.get("expires_in", 600)) - 60), body["access_token"])
        return {"Authorization": f"Bearer {self._session[1]}"}

    def read(self, params: dict[str, str]) -> Reading:
        days = _int(params, "dias", 7, 1, 30)
        disputes = self._get("/v1/customer/disputes", page_size=20).get("items") or []
        warnings, moves = [], None
        stamp = lambda at: at.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        try:
            body = self._get("/v1/reporting/transactions", start_date=stamp(self._now() - timedelta(days=days)),
                             end_date=stamp(self._now()), fields="transaction_info", page_size=100)
            # Sin movimientos, PayPal no manda la lista: sólo vale como vacío si además dice que son cero.
            if isinstance(body, dict) and "transaction_details" not in body and body.get("total_items") == 0:
                body = {**body, "transaction_details": []}
            moves = [t["transaction_info"] for t in self._rows(body, "transaction_details")]
            if int(body.get("total_pages") or 1) > 1:
                warnings.append(f"Hay {body.get('total_items')} movimientos: esta lista está cortada en {len(moves)}. Pedí menos días.")
            warnings.append("PayPal muestra los movimientos con hasta 3 horas de demora.")
        except ConnectorError as exc:
            if exc.code != "sin_permiso":
                raise
            warnings.append("PayPal no deja leer los movimientos: falta activar «Transaction Search» en la aplicación. "
                            "No significa que no haya movimientos.")
        return Reading(source="PayPal (cuenta de Nienfos)", warnings=warnings, data={
            "reclamos": [{"id": d["dispute_id"], "estado": d.get("status"), "motivo": d.get("reason"),
                          "importe": amount((d.get("dispute_amount") or {}).get("value"), (d.get("dispute_amount") or {}).get("currency_code")),
                          "responder_antes_de": local(d.get("seller_response_due_date")), "hora": local(d.get("update_time"))} for d in disputes],
            "movimientos": None if moves is None else [{
                "id": m["transaction_id"], "estado": {"S": "completo", "P": "pendiente", "V": "devuelto", "D": "rechazado"}.get(
                    m.get("transaction_status"), m.get("transaction_status")),
                "sentido": "salió" if str((m.get("transaction_amount") or {}).get("value", "")).startswith("-") else "entró",
                "importe": amount((m.get("transaction_amount") or {}).get("value"), (m.get("transaction_amount") or {}).get("currency_code")),
                "hora": local(m.get("transaction_updated_date"))} for m in moves]})


# -- ElevenLabs y Expo ------------------------------------------------------------------------------------------

class ElevenLabsConnector(Closed):
    id, name, service = "elevenlabs", "ElevenLabs (voz)", "ElevenLabs"
    HOST = "https://api.elevenlabs.io"
    PATHS = (r"/v1/user/subscription",)
    params: frozenset[str] = frozenset()
    usage = "elevenlabs: cuánto se usó del plan de voz y cuándo se renueva"

    def _headers(self, access: dict) -> dict[str, str]:
        return {"xi-api-key": access["token"]}

    def read(self, params: dict[str, str]) -> Reading:
        s = self._get("/v1/user/subscription")
        used, limit = int(s.get("character_count") or 0), int(s.get("character_limit") or 0)
        reset = s.get("next_character_count_reset_unix")
        return Reading(source="ElevenLabs", data={
            "plan": s.get("tier"), "estado": s.get("status"), "usado": used, "tope": limit,
            "porcentaje": round(100 * used / limit) if limit else None,
            "se_renueva": local(datetime.fromtimestamp(reset, timezone.utc)) if reset else None})


class ExpoConnector(Closed):
    id, name, service = "expo", "Expo (compilaciones)", "Expo"
    HOST = "https://api.expo.dev"
    params: frozenset[str] = frozenset()
    usage = "expo: últimas compilaciones de cada app"
    cache_seconds = 300.0
    # Expo sólo atiende por POST: lo único que sale es esta consulta fija, sin nada que venga de afuera.
    QUERY = ("{meActor{... on UserActor{accounts{apps(limit:20,offset:0){name builds(limit:3,offset:0)"
             "{id status platform createdAt}}}} ... on Robot{accounts{apps(limit:20,offset:0){name builds(limit:3,offset:0)"
             "{id status platform createdAt}}}}}}")

    def __init__(self, config: dict, post=http_json, now: Callable[[], datetime] = utcnow) -> None:
        super().__init__(config, now=now)
        self._post = post

    def read(self, params: dict[str, str]) -> Reading:
        status, body = self._post("POST", f"{self.HOST}/graphql", self.access()["token"], {"query": self.QUERY})
        if status != 200:
            raise rejected("Expo", status)
        try:
            apps = [a for account in body["data"]["meActor"]["accounts"] for a in account["apps"]]
        except (KeyError, TypeError):
            raise ConnectorError("respuesta", "Expo respondió algo que no entiendo.") from None
        names = {"FINISHED": "terminada", "ERRORED": "falló", "IN_PROGRESS": "compilando", "IN_QUEUE": "en cola",
                 "NEW": "en cola", "CANCELED": "cancelada"}
        return Reading(source="Expo", data={"compilaciones": [{
            "id": b["id"], "app": a["name"], "plataforma": b["platform"], "estado": names.get(b["status"], b["status"]),
            "hora": local(b["createdAt"])} for a in apps for b in a["builds"]]})


# -- dominios (consulta pública, sin credencial) -----------------------------------------------------------------------

class DomainsConnector:
    id, name = "dominios", "Dominios (vencimientos)"
    params: frozenset[str] = frozenset()
    cache_seconds = 3600.0
    permission = READ_ONLY
    usage = "dominios: cuándo vence cada dominio de Nienfos y sus clientes"
    _NAME = re.compile(r"[a-z0-9][a-z0-9.-]{1,80}\.[a-z]{2,10}")

    def __init__(self, config: dict, get: Get = get_json, now: Callable[[], datetime] = utcnow) -> None:
        self._names = [d for d in config.get("lista") or [] if isinstance(d, str) and self._NAME.fullmatch(d)]
        self._request, self._now = get, now

    def probe(self) -> dict[str, str]:
        return {}

    @staticmethod
    def _server(name: str) -> str:
        if name.endswith(".ar"):
            return "https://rdap.nic.ar"
        return {"com": "https://rdap.verisign.com/com/v1", "net": "https://rdap.verisign.com/net/v1"}.get(
            name.rsplit(".", 1)[-1], "")

    def read(self, params: dict[str, str]) -> Reading:
        if not self._names:
            raise ConnectorError("configuracion", "Falta la lista de dominios.")
        rows, warnings, last = [], [], None
        for name in self._names:
            server = self._server(name)
            try:
                if not server:
                    raise ConnectorError("configuracion", "no sé consultar esa terminación")
                status, body = self._request(f"{server}/domain/{name}", {})
                if status == 404:
                    rows.append({"dominio": name, "vence": None, "registrado": False})
                    continue
                if status != 200 or not isinstance(body, dict):
                    raise rejected("El registro de dominios", status if status != 200 else 502)
                ends = next((e["eventDate"] for e in body.get("events", []) if e.get("eventAction") == "expiration"), None)
                rows.append({"dominio": name, "vence": local(ends), "registrado": True})
            except ConnectorError as exc:
                last = exc
                warnings.append(f"{name}: no pude consultarlo ({exc.reason}).")
        if not rows and last:
            raise last
        return Reading(source="Registro público de dominios (RDAP)", data={"dominios": rows}, warnings=warnings)


# -- grupos de WhatsApp (lo que recibió la cuenta que escucha) -------------------------------------------------------------

class GroupsConnector:
    """Lee, en la máquina donde vive la cuenta que está en los grupos, los mensajes que esa cuenta ya guardó.

    Son archivos: no se abre WhatsApp, no se marca nada como leído y no se puede enviar.
    """

    id, name = "grupos", "Grupos de WhatsApp (mensajes)"
    params = frozenset({"horas", "grupo", "limite"})
    cache_seconds = 20.0
    permission = READ_ONLY
    usage = "grupos: lo que se escribió en los grupos de WhatsApp (horas=24, grupo=<nombre>)"
    REMOTE = r'''
import json,os,sys,time,urllib.request
root,hours,limit=os.path.expanduser(sys.argv[1]),float(sys.argv[2]),int(sys.argv[3])
cut=time.time()-hours*3600; found=[]
inbox=os.path.join(root,"inbox")
os.listdir(inbox)
for base,dirs,files in os.walk(inbox):
    if "READY" in files:
        dirs[:]=[]
        at=os.stat(os.path.join(base,"READY")).st_mtime
        if at>=cut: found.append((at,base))
found.sort(reverse=True); rows=[]
keep=("message_id","group_id","group_subject","push_name","sender_role","sender_team_member","kind","text","received_at","whatsapp_timestamp","project","source","voice_note","original_filename")
for at,base in found[:limit]:
    with open(os.path.join(base,"message.json"),encoding="utf-8") as f: d=json.load(f)
    rows.append({k:(d.get(k)[:1500] if isinstance(d.get(k),str) else d.get(k)) for k in keep})
try: health=json.load(urllib.request.urlopen("http://127.0.0.1:8787/health",timeout=5)).get("connection")
except Exception: health=None
print(json.dumps({"rows":rows,"total":len(found),"connection":health}))
'''

    def __init__(self, config: dict, run: Callable[[list[str], str], tuple[int, str]] | None = None) -> None:
        self._host = config.get("equipo") or "batata"
        self._root = config.get("carpeta") or "~/Projects/codex-cli-mobile-bridge/.data/whatsapp_ingest"
        self._run = run or self._ssh

    @staticmethod
    def _ssh(argv: list[str], script: str) -> tuple[int, str]:
        import subprocess
        try:
            done = subprocess.run(argv, input=script, capture_output=True, text=True, timeout=40, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return 127, ""
        return done.returncode, done.stdout

    def probe(self) -> dict[str, str]:
        return {"horas": "1", "limite": "1"}

    def read(self, params: dict[str, str]) -> Reading:
        hours, limit = _int(params, "horas", 24, 1, 336), _int(params, "limite", 100, 1, 300)
        if not re.fullmatch(r"[A-Za-z][\w.-]*", self._host) or not re.fullmatch(r"[\w~/.-]+", self._root):
            raise ConnectorError("configuracion", "La configuración de los grupos no es válida.")
        code, out = self._run(["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", self._host,
                               f"python3 - '{self._root}' {hours} {limit}"], self.REMOTE)
        try:
            body = json.loads(out) if code == 0 else None
            rows = body["rows"]
        except (ValueError, KeyError, TypeError):
            raise ConnectorError("sin_conexion", f"No pude leer los grupos en {self._host.capitalize()}: está apagada o "
                                                 "no contesta.") from None
        warnings = []
        if body.get("connection") != "connected":
            warnings.append("La cuenta que escucha los grupos no está conectada: lo último puede faltar.")
        if body["total"] > len(rows):
            warnings.append(f"Hay {body['total']} mensajes: se muestran los {len(rows)} más nuevos.")
        wanted = (params.get("grupo") or "").casefold()
        data = [{
            "id": r["message_id"], "grupo_id": r.get("group_id"), "grupo": r.get("group_subject") or "chat directo",
            "de": r.get("push_name") or "alguien", "equipo": "Bruno" if r.get("source") == "whatsapp-direct" else (
                r.get("sender_team_member") or (r.get("sender_role") == "equipo") or None),
            "tipo": "audio" if r.get("voice_note") else {"text": "texto", "image": "foto", "document": "archivo"}.get(r.get("kind"), r.get("kind")),
            "texto": r.get("text") or r.get("original_filename"), "proyecto": r.get("project"),
            "hora": local(r.get("whatsapp_timestamp") or r.get("received_at")), "guardado": local(r.get("received_at")),
        } for r in rows if wanted in (r.get("group_subject") or "").casefold()]
        return Reading(source=f"Cuenta que escucha los grupos ({self._host.capitalize()})", warnings=warnings,
                       data={"horas": hours, "conectada": body.get("connection") == "connected", "completo": body["total"] <= len(rows),
                             "cantidad": len(data), "mensajes": data})


class HouseBillsConnector:
    """AySA, Edesur, Metrogas, ADT, Personal y Movistar de las casas de Bruno, tal como las leyó el robot de la Lenovo (platform, packages/servicios-casa).

    Es personal: no son gastos de Nienfos. Acá sólo se lee lo que ese programa guardó; no entra a ninguna página ni puede pagar.
    """

    id, name = "servicioscasa", "Servicios de las casas de Bruno"
    params = frozenset({"mes", "ver"})
    cache_seconds = 20.0
    permission = READ_ONLY
    usage = ("servicioscasa: servicios de las casas de Bruno (personal, no es gasto de Nienfos): qué está pago, qué falta, cuánto y cuándo vence "
             "(mes=2026-12, por vencimiento). El robot entra a las páginas cada 5 días: decí siempre de qué fecha es el dato (`ultima_lectura`) y cuándo se vuelve a leer "
             "(`proxima_lectura`). Con un dato de otro día no digas que algo sigue impago ni que está pago: «al 5/1 figuraba sin pagar». «todo_pago: null» es que no se sabe hoy. "
             "No fuerces una lectura salvo que Bruno la pida. "
             "ver=reintegro (mes=2026-12, por emisión): `texto` es el mensaje para pedir el reintegro; pasalo tal cual en un bloque para copiar, y aparte `pagos` "
             "y `aclaraciones`. Sólo a Bruno: no se manda a nadie. Si `completo` es false decí qué falta; nunca lo completes con otro mes. "
             "En la Lenovo (`ssh lenovo .local/bin/nienfos-servicios-casa …`): `entrar adt|personal|movistar` da el enlace para que entre Bruno; el robot anota el importe "
             "solo, así que cuando diga «listo» volvé a consultar y nada más. `entrar aysa|edesur|metrogas` es igual, y después `leer --sitio` con el mismo nombre. "
             "Si te dicta un importe: `informar <servicio> 2026-12 28.250,89 --pago|--impago` (queda «informado por Bruno»). `facturas` trae la ruta de cada PDF "
             "(copialo con `scp lenovo:<ruta>`); la de Edesur la baja Bruno del enlace `edesur`. Nunca pagues, ni pidas ni escribas documentos o claves")

    def __init__(self, config: dict, run: Callable[[list[str], str], tuple[int, str]] | None = None, now: Callable[[], datetime] = utcnow) -> None:
        self._host = config.get("equipo") or "lenovo"
        self._run, self._now = run or GroupsConnector._ssh, now

    def probe(self) -> dict[str, str]:
        return {}

    def read(self, params: dict[str, str]) -> Reading:
        month = params.get("mes") or ""
        if month and not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month):
            raise BadQuery("El mes va como 2026-12.")
        if params.get("ver") not in (None, "", "reintegro"):
            raise BadQuery("Se puede ver=reintegro.")
        refund = params.get("ver") == "reintegro"
        if not re.fullmatch(r"[A-Za-z][\w.-]*", self._host):
            raise ConnectorError("configuracion", "La configuración de los servicios de la casa no es válida.")
        code, out = self._run(["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", self._host,
                               f".local/bin/nienfos-servicios-casa {'reintegro' if refund else 'estado'} --json" + (f" --mes {month}" if month else "")], "")
        try:
            body = json.loads(out) if code == 0 else None
            if refund:
                body["texto"], body["completo"], body["pagos"]
            else:
                situation, accounts, notices = body["situacion"], body["cuentas"], body["avisos"]
        except (ValueError, KeyError, TypeError):
            raise ConnectorError("sin_conexion", f"No pude leer los servicios de la casa en {self._host.capitalize()}: está apagada o no contesta. "
                                                 "No se sabe si están pagos.") from None
        warnings = []
        if body.get("pausado"):
            warnings.append("El robot está en pausa: no lee ni avisa.")
        # El robot sabe qué día tocaba leer: entre una lectura y otra pasan varios días y eso no es un atraso.
        if body.get("atrasado") or parse_at(body.get("corrida")) is None:
            warnings.append(f"El robot tenía que leer el {body.get('proxima_lectura') or '(sin fecha)'} y no leyó (última: {local(body.get('ultima_lectura')) or 'nunca'}): puede faltar lo último.")
        rhythm = {"ultima_lectura": local(body.get("ultima_lectura")), "proxima_lectura": body.get("proxima_lectura")}
        if refund:
            return Reading(source=f"Robot de servicios de la casa ({self._host.capitalize()})", warnings=warnings, data=body | rhythm | {"corrida": local(body.get("corrida"))})
        # Las que no se pudieron leer van también en los avisos: así nadie toma un dato viejo por uno de hoy.
        warnings += [f"Sin una lectura al día: {x['servicio']} de {x['domicilio']} (última: {local(x['ultima_lectura']) or 'nunca'})." for x in situation["sin_leer"]]
        return Reading(source=f"Robot de servicios de la casa ({self._host.capitalize()})", warnings=warnings, data={
            **rhythm, "corrida": local(body.get("corrida")), "situacion": situation, "mes": body["resumen"],
            "cuentas": [{**a, "leida": local(a["leida"])} for a in accounts], "vigentes": notices})


# -- entregas de reuniones (sistema propio) -------------------------------------------------------------------------------

class MeetingsConnector:
    id, name = "reuniones", "Grabaciones de reuniones"
    params: frozenset[str] = frozenset()
    cache_seconds = 30.0
    permission = READ_ONLY
    usage = "reuniones: grabaciones que entraron por Drive y en qué quedó cada una"

    def __init__(self, config: dict) -> None:
        self._path = Path(config.get("base") or "~/.local/share/nienfos-reuniones/inbox.sqlite3").expanduser()

    def probe(self) -> dict[str, str]:
        return {}

    def read(self, params: dict[str, str]) -> Reading:
        try:
            with sqlite3.connect(f"file:{self._path}?mode=ro", uri=True, timeout=5) as db:
                rows = db.execute("SELECT folder_id, state, record FROM deliveries ORDER BY rowid DESC LIMIT 40").fetchall()
                projects = dict(db.execute("SELECT folder_id, name FROM projects").fetchall())
        except sqlite3.Error:
            raise ConnectorError("reuniones", "No pude abrir la entrada de reuniones en esta máquina.") from None
        out = []
        for key, state, raw in rows:
            try:
                record = json.loads(raw)
            except ValueError:
                record = {}
            project = record.get("project") or record.get("project_name") or projects.get(record.get("project_id") or "")
            out.append({"id": key, "proyecto": project if isinstance(project, str) else None, "estado": state,
                        "error": bool(record.get("error") or record.get("last_error"))})
        return Reading(source="Entrada de reuniones", data={"entregas": out})


class MeetingNotesConnector:
    """Los resúmenes que deja el programa de reuniones en la máquina donde se graban. Son archivos: sólo se leen.

    De cada resumen salen cuatro partes (participantes, acuerdos, próximos pasos y dudas). La transcripción no se toca.
    """

    id, name = "relevamientos", "Resúmenes de reuniones"
    params = frozenset({"dias", "limite", "proyecto"})
    cache_seconds = 60.0
    permission = READ_ONLY
    usage = "relevamientos: qué se acordó en las reuniones grabadas: participantes, acuerdos y próximos pasos (dias=30, proyecto=<nombre>)"
    REMOTE = r"""
import json,os,re,sys,time,glob
root,days,limit=os.path.expanduser(sys.argv[1]),float(sys.argv[2]),int(sys.argv[3])
os.listdir(root)
cut=time.time()-days*86400; found=[]
for f in glob.glob(os.path.join(root,"*","*","entrega","resumen.md")):
    at=os.stat(f).st_mtime
    if at>=cut: found.append((at,f))
found.sort(reverse=True); rows=[]
want=(("participantes","participantes"),("acuerdos","acuerdos"),("proximos pasos","proximos"),("dudas","dudas"),("pendiente","dudas"))
fold=lambda t: t.lower().replace("ó","o").replace("á","a").replace("é","e").replace("í","i").replace("ú","u").strip()
for at,f in found[:limit]:
    with open(f,encoding="utf-8",errors="replace") as h: text=h.read(200000)
    parts=re.split(r"(?m)^##\s+(.+)$",text); sections={}
    for name,body in zip(parts[1::2],parts[2::2]):
        name=re.sub(r"^[\d.\s]+","",fold(name))
        key=next((k for start,k in want if name.startswith(start)),None)
        if key and key not in sections: sections[key]=body.strip()[:4000]
    job=os.path.dirname(os.path.dirname(f)); title=re.search(r"(?m)^#\s+(.+)$",text)
    rows.append({"id":os.path.basename(os.path.dirname(job))+"/"+os.path.basename(job),"proyecto":os.path.basename(os.path.dirname(job)),
                 "titulo":title.group(1)[:200] if title else None,"hora":time.strftime("%Y-%m-%dT%H:%M:%S%z",time.localtime(at)),"secciones":sections})
print(json.dumps({"rows":rows,"total":len(found)}))
"""

    def __init__(self, config: dict, run: Callable[[list[str], str], tuple[int, str]] | None = None) -> None:
        self._host = config.get("equipo") or "lenovo"
        self._root = config.get("carpeta") or "~/.local/state/relevamiento-reunion"
        self._run = run or GroupsConnector._ssh

    def probe(self) -> dict[str, str]:
        return {"dias": "1", "limite": "1"}

    def read(self, params: dict[str, str]) -> Reading:
        days, limit = _int(params, "dias", 30, 1, 120), _int(params, "limite", 10, 1, 30)
        if not re.fullmatch(r"[A-Za-z][\w.-]*", self._host) or not re.fullmatch(r"[\w~/.-]+", self._root):
            raise ConnectorError("configuracion", "La configuración de los resúmenes de reuniones no es válida.")
        argv = ["python3", "-", self._root, str(days), str(limit)] if self._host == "local" else [
            "ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", self._host, f"python3 - '{self._root}' {days} {limit}"]
        code, out = self._run(argv, self.REMOTE)
        try:
            body = json.loads(out) if code == 0 else None
            rows = body["rows"]
        except (ValueError, KeyError, TypeError):
            raise ConnectorError("sin_conexion", f"No pude leer los resúmenes de reuniones en {self._host.capitalize()}: está apagada o "
                                                 "no contesta.") from None
        wanted = (params.get("proyecto") or "").casefold()
        data = [{"id": r["id"], "proyecto": r.get("proyecto"), "titulo": r.get("titulo"), "hora": local(r.get("hora")),
                 **{k: (r.get("secciones") or {}).get(k) for k in ("participantes", "acuerdos", "proximos", "dudas")}}
                for r in rows if wanted in (r.get("proyecto") or "").casefold()]
        return Reading(source=f"Resúmenes de reuniones ({self._host.capitalize()})", data={"dias": days, "cantidad": len(data), "reuniones": data},
                       warnings=[f"Hay {body['total']} resúmenes: se muestran los {len(rows)} más nuevos."] if body["total"] > len(rows) else [])


# -- fuentes que esperan permiso ---------------------------------------------------------------------------------------------

def zoho_session(form, access: dict, scopes: set[str], service: str) -> str:
    """Una sesión de Zoho con ese permiso exacto; si permite más, no se usa."""
    status, body = form("https://accounts.zoho.com/oauth/v2/token", {
        "grant_type": "refresh_token", "refresh_token": access["token"],
        "client_id": str(access.get("client_id")), "client_secret": str(access.get("client_secret"))})
    body = body if isinstance(body, dict) else {}
    if status in (400, 401) or body.get("error"):
        # Zoho limita las renovaciones: insistir lo empeora.
        if "too many" in str(body.get("error_description", "")).lower():
            raise ConnectorError("rate_limited", f"{service} pidió esperar: demasiadas consultas seguidas.")
        raise ConnectorError("acceso_rechazado", f"{service} no acepta el acceso: fue revocado o está mal cargado.")
    if status != 200 or not body.get("access_token"):
        raise rejected(service, status if status != 200 else 502)
    if set(re.split(r"[\s,]+", str(body.get("scope", "")).lower().strip())) != scopes:
        raise ConnectorError("permiso_excesivo", "El acceso no tiene el permiso exacto: no lo uso.")
    return body["access_token"]


class GoogleReader(Closed):
    """Una lectura de Google con permiso de sólo lectura propio (cliente y permiso guardados juntos)."""

    SCOPE = ""
    permission = READ_ONLY

    def __init__(self, config: dict, get: Get = get_json, form=http_form, now: Callable[[], datetime] = utcnow) -> None:
        super().__init__(config, get, now)
        self._form = form
        self._session: tuple[datetime, str] | None = None

    def _headers(self, access: dict) -> dict[str, str]:
        if self._session is None or self._session[0] <= self._now():
            status, body = self._form("https://oauth2.googleapis.com/token", {
                "grant_type": "refresh_token", "refresh_token": access["token"],
                "client_id": str(access.get("client_id")), "client_secret": str(access.get("client_secret"))})
            if status in (400, 401):
                raise ConnectorError("acceso_rechazado", "Google no acepta el acceso: venció o fue revocado.")
            if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
                raise rejected("Google", status if status != 200 else 502)
            if set(str(body.get("scope", "")).split()) != {self.SCOPE}:
                raise ConnectorError("permiso_excesivo", "El acceso permite más que leer: no lo uso.")
            self._session = (self._now() + timedelta(minutes=50), body["access_token"])
        return {"Authorization": f"Bearer {self._session[1]}"}


class SearchConsoleConnector(GoogleReader):
    """Con permiso de sólo lectura Google rechaza cualquier cambio. El rendimiento y la inspección se piden con POST, pero sólo leen."""

    id, name, service = "searchconsole", "Google Search Console", "Search Console"
    HOST = "https://www.googleapis.com"
    INSPECT = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
    PATHS = (r"/webmasters/v3/sites", r"/webmasters/v3/sites/[^/]+/sitemaps")
    SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
    params = frozenset({"ver", "sitio", "dias", "url"})
    cache_seconds = 900.0
    usage = ("searchconsole: cómo aparecen las webs en Google (dias=28): clics, impresiones y mapas; ver=busquedas o ver=paginas con sitio=…; "
             "ver=indexacion con sitio=… (y url=… para una página)")
    BY = {"busquedas": "query", "paginas": "page"}
    VERDICT = {"PASS": "sí", "NEUTRAL": "no (excluida)", "FAIL": "no (con error)", "PARTIAL": "a medias"}

    def __init__(self, config: dict, get: Get = get_json, form=http_form, now: Callable[[], datetime] = utcnow, ask=http_json) -> None:
        super().__init__(config, get, form, now)
        self._post = ask

    def _ask(self, url: str, body: dict) -> dict:
        if url != self.INSPECT and not re.fullmatch(re.escape(self.HOST) + r"/webmasters/v3/sites/[^/]+/searchAnalytics/query", url):
            raise ConnectorError("solo_lectura", "Este acceso sólo lee.")
        status, answer = self._post("POST", url, self._headers(self.access())["Authorization"].removeprefix("Bearer "), body)
        if status != 200:
            raise self._rejected(status, answer)
        if not isinstance(answer, dict):
            raise ConnectorError("respuesta", "Search Console respondió algo que no entiendo.")
        return answer

    def _numbers(self, site: str, start: date, end: date, by: str | None = None, limit: int = 25) -> list[dict]:
        body = {"startDate": start.isoformat(), "endDate": end.isoformat(), "rowLimit": limit, **({"dimensions": [by]} if by else {})}
        rows = self._ask(f"{self.HOST}/webmasters/v3/sites/{urllib.parse.quote(site, safe='')}/searchAnalytics/query", body).get("rows") or []
        return [{**({"que": r["keys"][0]} if by else {}), "clics": int(r["clicks"]), "impresiones": int(r["impressions"]),
                 "ctr": f"{r['ctr'] * 100:.1f} %".replace(".", ","), "posicion": round(r["position"], 1)} for r in rows]

    def read(self, params: dict[str, str]) -> Reading:
        what = view(params, ("resumen", *self.BY, "indexacion"))
        days = _int(params, "dias", 28, 1, 480)
        sites = [(s["siteUrl"], s.get("permissionLevel") != "siteUnverifiedUser") for s in self._get("/webmasters/v3/sites").get("siteEntry") or []]
        end = self._now().astimezone(ART).date() - timedelta(days=1)
        start = end - timedelta(days=days - 1)
        warnings = ["Google tarda 2 o 3 días en cerrar los números: los últimos días pueden faltar."]
        zero = {"clics": 0, "impresiones": 0, "ctr": None, "posicion": None}
        if what == "resumen":
            rows = []
            for url, verified in sites:
                if not verified:
                    warnings.append(f"{url} está sin verificar: Google no deja leer sus datos.")
                    rows.append({"sitio": url, "verificado": False, "errores": None, "avisos": None, "mapas": None, "ultimos": None, "anteriores": None})
                    continue
                maps = self._get(f"/webmasters/v3/sites/{urllib.parse.quote(url, safe='')}/sitemaps").get("sitemap") or []
                rows.append({"sitio": url, "verificado": True,
                             "errores": sum(int(m.get("errors") or 0) for m in maps), "avisos": sum(int(m.get("warnings") or 0) for m in maps),
                             "mapas": [{"mapa": m.get("path"), "leido_por_google": local(m.get("lastDownloaded")), "pendiente": bool(m.get("isPending")),
                                        "paginas_enviadas": sum(int(c.get("submitted") or 0) for c in m.get("contents") or [])} for m in maps],
                             "ultimos": (self._numbers(url, start, end) or [zero])[0],
                             "anteriores": (self._numbers(url, start - timedelta(days=days), start - timedelta(days=1)) or [zero])[0]})
            return Reading(source="Google Search Console", warnings=warnings, data={"desde": start.isoformat(), "hasta": end.isoformat(), "sitios": rows})
        wanted = (params.get("sitio") or "").strip().rstrip("/").removeprefix("https://").lower()
        site = next((u for u, ok in sites if ok and wanted and u.rstrip("/").removeprefix("https://") == wanted), None)
        if site is None:
            raise BadQuery("Falta «sitio», o no está verificado. Se puede: " + ", ".join(u for u, ok in sites if ok) + ".")
        if what in self.BY:
            rows = self._numbers(site, start, end, self.BY[what])
            if len(rows) == 25:
                warnings.append("Son los 25 primeros por clics.")
            return Reading(source="Google Search Console", warnings=warnings, data={"sitio": site, "desde": start.isoformat(), "hasta": end.isoformat(), what: rows})
        pages = [params["url"]] if params.get("url") else list(dict.fromkeys(
            [site, *(r["que"] for r in self._numbers(site, start, end, "page", 5))]))[:6]
        if any(not p.startswith(site) for p in pages):
            raise BadQuery(f"La página tiene que ser de {site}")
        warnings.append("Google no deja leer por programa el total de páginas indexadas: se revisan una por una. El total está en su panel.")
        out = []
        for page in pages:
            state = (self._ask(self.INSPECT, {"inspectionUrl": page, "siteUrl": site, "languageCode": "es-AR"}).get("inspectionResult") or {}).get("indexStatusResult") or {}
            out.append({"pagina": page, "en_google": self.VERDICT.get(state.get("verdict"), "sin dato"), "motivo": state.get("coverageState"),
                        "ultima_visita_de_google": local(state.get("lastCrawlTime"))})
        return Reading(source="Google Search Console", warnings=warnings, data={"sitio": site, "paginas": out})


class GoogleCloudConnector(GoogleReader):
    id, name, service = "googlecloud", "Google Cloud y Firebase", "Google Cloud"
    HOST = "https://cloudresourcemanager.googleapis.com"
    PATHS = (r"/v1/projects",)
    SCOPE = "https://www.googleapis.com/auth/cloudplatformprojects.readonly"
    params: frozenset[str] = frozenset()
    usage = "googlecloud: proyectos y su estado"

    def read(self, params: dict[str, str]) -> Reading:
        return Reading(source="Google Cloud", data={"proyectos": [
            {"id": p["projectId"], "nombre": p.get("name"), "estado": {"ACTIVE": "activo", "DELETE_REQUESTED": "pedido de borrado"}.get(
                p.get("lifecycleState"), p.get("lifecycleState"))} for p in self._get("/v1/projects", pageSize=100).get("projects") or []]})


def shape_of(body: Any, depth: int = 0) -> Any:
    """Sólo la forma de una respuesta (nombres de campos y tipos). Nunca un valor."""
    if isinstance(body, dict):
        return {k if re.fullmatch(r"[A-Za-z][A-Za-z_]{0,30}", str(k)) else f"campo {i}": shape_of(v, depth + 1)
                for i, (k, v) in enumerate(list(body.items())[:20], 1)} if depth < 4 else "objeto"
    if isinstance(body, list):
        return [f"lista de {len(body)}", *([shape_of(body[0], depth + 1)] if body and depth < 4 else [])]
    return "nulo" if body is None else type(body).__name__


class _NoEmails(ConnectorError):
    """EL_404 «Email log not found»: la búsqueda no encontró correos."""


class ZeptoMailConnector(Closed):
    """Permiso propio de sólo lectura (Zeptomail.email.READ): con él no se puede mandar. Las claves con que mandan las apps no se usan acá."""

    id, name, service = "zeptomail", "ZeptoMail (correos que mandan las apps)", "ZeptoMail"
    HOST = "https://cpaas.zoho.com"
    PATHS = (r"/v1\.1/email",)
    SCOPE = "zeptomail.email.read"
    params = frozenset({"dias"})
    permission = READ_ONLY
    cache_seconds = 1800.0
    usage = "zeptomail: correos que mandaron las apps, los que rebotaron y crédito que queda, estimado (dias=7)"
    PAGE, PAGES = 50, 120  # Más de 50 por página lo rechaza (GE_115).
    AT_ONCE = 4
    KEEP = 60  # Días que ZeptoMail guarda la lista.

    def __init__(self, config: dict, get: Get = get_json, form=http_form, now: Callable[[], datetime] = utcnow) -> None:
        super().__init__(config, get, now)
        self._form = form
        self._session: tuple[datetime, str] | None = None

    def _headers(self, access: dict) -> dict[str, str]:
        if self._session is None or self._session[0] <= self._now():
            self._session = (self._now() + timedelta(minutes=50), zoho_session(self._form, access, {self.SCOPE}, "ZeptoMail"))
        return {"Authorization": f"Zoho-oauthtoken {self._session[1]}"}

    def _page(self, **query: Any) -> list[dict]:
        """Los correos de esa página: vienen en ``data.logs`` (su documentación dice ``data``). Vacío sólo si ZeptoMail lo dice de una forma conocida; lo demás es «no pude leer»."""
        try:
            body = self._get("/v1.1/email", **query)
        except _NoEmails:
            return []
        if self._code(body) == "EL_404":
            return []
        data = body.get("data") if isinstance(body, dict) and not body.get("error") else None
        rows = data.get("logs") if isinstance(data, dict) else None
        if not isinstance(rows, list) or not all(isinstance(m, dict) and isinstance(m.get("email_info"), dict) for m in rows):
            raise self._unknown(200, body)
        return rows

    @staticmethod
    def _code(body: Any) -> str | None:
        error = body.get("error") if isinstance(body, dict) else None
        code = error.get("code") if isinstance(error, dict) else None
        return code if isinstance(code, str) and re.fullmatch(r"[A-Z]{2,8}_\d{1,5}", code) else None

    def _unknown(self, status: int, body: Any) -> ConnectorError:
        logger.warning("ZeptoMail: respuesta sin reconocer: estado %s, código %s, forma %s", status, self._code(body), shape_of(body))
        return ConnectorError("respuesta", "ZeptoMail respondió algo que no reconozco: no pude leer los correos.")

    def _rejected(self, status: int, body: Any) -> ConnectorError:
        if status in (400, 404) and self._code(body) == "EL_404":
            return _NoEmails("vacio", "Sin correos en el período.")
        if status not in (401, 403, 429):
            logger.warning("ZeptoMail: error %s, código %s, forma %s", status, self._code(body), shape_of(body))
        return super()._rejected(status, body)

    def _emails(self, since: datetime, **only: str) -> tuple[list[dict], bool]:
        rows: dict[str, dict] = {}  # Un correo que sale mientras se lee corre las páginas: el repetido se cuenta una vez.
        stamp = lambda at: at.astimezone(ART).strftime("%d/%m/%Y, %I:%M %p")  # noqa: E731
        until = self._now()
        ask = lambda page: self._page(date_from=stamp(since), date_to=stamp(until), offset=page * self.PAGE, limit=self.PAGE, **only)  # noqa: E731
        done = 0
        with ThreadPoolExecutor(self.AT_ONCE) as pool:
            while done < self.PAGES:
                # La primera va sola: casi siempre alcanza. Pasado el final ZeptoMail contesta una lista vacía.
                pages = list(pool.map(ask, range(done, min(self.PAGES, done + self.AT_ONCE)))) if done else [ask(0)]
                done += len(pages)
                rows.update((self._ref(m), m) for page in pages for m in page)
                if any(len(page) < self.PAGE for page in pages):
                    return list(rows.values()), True
        return list(rows.values()), False

    @staticmethod
    def _ref(mail: dict) -> str:
        return str(mail["email_info"].get("email_reference") or mail.get("request_id"))

    @staticmethod
    def _reason(mail: dict) -> str | None:
        """La categoría del rebote. El texto completo trae la dirección de la persona: queda en el panel."""
        detail = mail.get("email_delivery_details")
        for kind in ("hardbounce", "softbounce"):
            for bounce in (detail.get(kind) if isinstance(detail, dict) else None) or []:
                if isinstance(bounce, dict) and bounce.get("category"):
                    return str(bounce["category"])[:60]
        return None

    def read(self, params: dict[str, str]) -> Reading:
        days = _int(params, "dias", 7, 1, 30)
        since = self._now() - timedelta(days=days)
        sent, whole = self._emails(since)
        warnings = [] if whole else [f"Hay más de {len(sent)} correos: la cuenta está cortada."]
        failed: dict[str, tuple[str, dict]] = {}
        for kind, flag in (("rebote definitivo", "is_hb"), ("rebote pasajero", "is_sb"), ("no salió", "is_mailfailure")):
            for m in self._emails(since, **{flag: "true"})[0]:
                failed.setdefault(self._ref(m), (kind, m))  # Uno que insistió y al final rebotó figura en los dos.
        app = lambda m: str((m["email_info"].get("from") or {}).get("name") or "")[:40] or None  # noqa: E731
        by_app: dict[str, int] = {}
        for m in sent:
            by_app[app(m) or "sin nombre"] = by_app.get(app(m) or "sin nombre", 0) + 1
        return Reading(source="ZeptoMail (cuenta Nienfos)", warnings=warnings, data={
            "dias": days, "enviados": len(sent), "por_app": by_app, "credito": self._credit(warnings, since, sent if whole else None), "rebotes": [{
                "id": ref, "app": app(m), "tipo": kind, "motivo": self._reason(m),
                "asunto": str(m["email_info"].get("subject") or "")[:80], "hora": local(m["email_info"].get("processed_time"))}
                for ref, (kind, m) in failed.items()]})

    def _credit(self, warnings: list[str], since: datetime, sent: list[dict] | None) -> dict | None:
        """La API no lo dice: es lo que mostraba el panel un día, menos lo enviado desde entonces."""
        base = self._config.get("credito") if isinstance(self._config.get("credito"), dict) else {}
        seen, ends = parse_at(base.get("visto")), parse_at(base.get("vence"))
        if not seen or not isinstance(base.get("quedaban"), int) or self._now() - seen > timedelta(days=self.KEEP):
            warnings.append("No sé cuánto crédito queda: ZeptoMail no lo informa por este camino y el último dato del panel es viejo.")
            return None
        times = [parse_at(m["email_info"].get("processed_time")) for m in sent or []]
        if sent is not None and seen >= since and all(times):
            used, whole = [t for t in times if t >= seen], True  # Ya están leídos: no se piden de nuevo.
        else:
            used, whole = self._emails(seen)
        if not whole:
            warnings.append("No pude estimar el crédito: hay demasiados correos para contar.")
            return None
        left = max(0, base["quedaban"] - len(used))
        warnings.append(f"El crédito es una cuenta: {base['quedaban']} que mostraba el panel el {day_text(seen)}, menos {len(used)} enviados desde entonces.")
        if ends and ends - self._now() < timedelta(days=30):
            warnings.append(f"El crédito vence el {day_text(ends)}.")
        return {"quedan_aprox": left, "poco": left < int(self._config.get("avisar_con") or 2000), "vence": day_text(ends) if ends else None}


class AnthropicConnector(Closed):
    id, name, service = "anthropic", "Gasto de la API de Anthropic", "Anthropic"
    HOST = "https://api.anthropic.com"
    PATHS = (r"/v1/organizations/cost_report",)
    params = frozenset({"dias"})
    usage = "anthropic: gasto por día de la API (dias=7)"

    def _headers(self, access: dict) -> dict[str, str]:
        return {"x-api-key": access["token"], "anthropic-version": "2023-06-01"}

    def read(self, params: dict[str, str]) -> Reading:
        since = (self._now() - timedelta(days=_int(params, "dias", 7, 1, 31))).strftime("%Y-%m-%dT00:00:00Z")
        rows = self._rows(self._get("/v1/organizations/cost_report", starting_at=since, limit=31), "data")
        # El informe da centavos de dólar.
        return Reading(source="Anthropic", data={"por_dia": [{
            "fecha": str(d["starting_at"])[:10], "usd": round(sum(float(r["amount"]) for r in d.get("results") or []) / 100, 2)}
            for d in rows]})


class MercadoLibreConnector(Closed):
    id, name, service = "mercadolibre", "Mercado Libre", "Mercado Libre"
    HOST = "https://api.mercadolibre.com"
    PATHS = (r"/users/me", r"/my/received_questions/search", r"/orders/search")
    params: frozenset[str] = frozenset()
    usage = "mercadolibre: preguntas sin responder y ventas"

    def read(self, params: dict[str, str]) -> Reading:
        me = self._get("/users/me").get("id")
        questions = self._rows(self._get("/my/received_questions/search", status="UNANSWERED", limit=50), "questions")
        orders = self._rows(self._get("/orders/search", seller=me, sort="date_desc", limit=20), "results")
        return Reading(source="Mercado Libre", data={
            "preguntas": [{"id": str(q["id"]), "publicacion": q.get("item_id"), "texto": (q.get("text") or "")[:300],
                           "hora": local(q.get("date_created"))} for q in questions],
            "ventas": [{"id": str(o["id"]), "estado": o.get("status"), "importe": amount(o.get("total_amount"), o.get("currency_id")),
                        "hora": local(o.get("date_created"))} for o in orders]})


class FacebookConnector(Closed):
    id, name, service = "facebook", "Página de Facebook y mensajes privados", "Facebook"
    HOST = "https://graph.facebook.com"
    PATHS = (r"/v21\.0/me/(feed|conversations)",)
    params: frozenset[str] = frozenset()
    usage = "facebook: comentarios y mensajes privados de la página"

    def _rejected(self, status: int, body: Any) -> ConnectorError:
        code = ((body or {}).get("error") or {}).get("code") if isinstance(body, dict) else None
        return rejected("Facebook", 401 if code == 190 else 403 if code in (10, 200) else 429 if code in (4, 32) else status)

    def read(self, params: dict[str, str]) -> Reading:
        posts = self._rows(self._get("/v21.0/me/feed", fields="id,comments.limit(25){id,message,created_time,from}", limit=10), "data")
        chats = self._rows(self._get("/v21.0/me/conversations", fields="id,updated_time,unread_count,snippet,participants", limit=25), "data")
        return Reading(source="Página de Facebook de Nienfos", data={
            "comentarios": [{"id": c["id"], "de": (c.get("from") or {}).get("name"), "texto": (c.get("message") or "")[:300],
                             "hora": local(str(c.get("created_time", "")).replace("+0000", "+00:00"))}
                            for p in posts for c in ((p.get("comments") or {}).get("data") or [])],
            "mensajes": [{"id": c["id"], "de": next((x.get("name") for x in (c.get("participants") or {}).get("data") or []), None),
                          "sin_leer": int(c.get("unread_count") or 0), "texto": (c.get("snippet") or "")[:300],
                          "hora": local(str(c.get("updated_time", "")).replace("+0000", "+00:00"))} for c in chats]})


class WebConnector(Closed):
    """Consultas del formulario y del chat de nienfos.com. Es un sistema propio: falta su puerta de lectura."""

    id, name, service = "web", "Consultas y chat de nienfos.com", "nienfos.com"
    PATHS = (r"/api/equipo/consultas",)
    params = frozenset({"dias"})
    permission = READ_ONLY
    usage = "web: consultas que llegaron por nienfos.com (dias=7)"

    def read(self, params: dict[str, str]) -> Reading:
        access = self.access()
        self.HOST = str(access.get("origin", "")).rstrip("/")
        body = self._get("/api/equipo/consultas", days=_int(params, "dias", 7, 1, 90))
        return Reading(source="nienfos.com", expires_at=access.get("expiresAt"), data={"consultas": [{
            "id": str(c["id"]), "de": c.get("name"), "por": c.get("channel"), "texto": (c.get("text") or "")[:400],
            "hora": local(c.get("at"))} for c in self._rows(body, "items")]})


class BanksConnector:
    """Extractos que Bruno deja en una carpeta privada. No se pide ninguna clave de banco."""

    id, name = "bancos", "Bancos (extractos)"
    params: frozenset[str] = frozenset()
    cache_seconds = 60.0
    permission = READ_ONLY
    usage = "bancos: movimientos de los extractos que Bruno pasó, con la fecha del último"
    HEADS = {"fecha": ("fecha",), "concepto": ("concepto", "descripcion", "descripción", "detalle", "movimiento"),
             "importe": ("importe", "monto"), "debito": ("debito", "débito", "débitos"), "credito": ("credito", "crédito", "créditos")}

    def __init__(self, config: dict) -> None:
        self._dir = Path(config.get("carpeta") or "~/.private/nienfos-conectores/extractos").expanduser()

    def probe(self) -> dict[str, str]:
        return {}

    @staticmethod
    def _number(raw: str) -> float:
        clean = re.sub(r"[^\d,.-]", "", raw or "")
        if "," in clean and clean.rfind(",") > clean.rfind("."):
            clean = clean.replace(".", "").replace(",", ".")
        else:
            clean = clean.replace(",", "")
        return float(clean) if clean not in ("", "-") else 0.0

    def _file(self, path: Path) -> list[dict]:
        text = path.read_bytes().decode("utf-8-sig", "replace")
        sample = csv.Sniffer().sniff(text[:2000], ";,\t")
        rows = list(csv.reader(io.StringIO(text), sample))
        for at, row in enumerate(rows[:15]):
            heads = [c.strip().casefold() for c in row]
            where = {k: next((heads.index(n) for n in names if n in heads), None) for k, names in self.HEADS.items()}
            if where["fecha"] is not None and (where["importe"] is not None or where["credito"] is not None):
                break
        else:
            raise ValueError("sin encabezados")
        cell = lambda r, k: r[where[k]] if where[k] is not None and where[k] < len(r) else ""  # noqa: E731
        out: list[dict] = []
        repeated: dict[str, int] = {}
        for r in rows[at + 1:]:
            if not cell(r, "fecha").strip():
                continue
            value = self._number(cell(r, "importe")) if where["importe"] is not None else (
                self._number(cell(r, "credito")) - abs(self._number(cell(r, "debito"))))
            same = f"{cell(r, 'fecha')}|{cell(r, 'concepto')}|{value}"
            repeated[same] = repeated.get(same, 0) + 1  # Dos movimientos iguales el mismo día son dos.
            out.append({"id": f"{same}|{repeated[same]}", "banco": path.stem.split("-")[0], "fecha": cell(r, "fecha").strip(),
                        "concepto": cell(r, "concepto").strip()[:120], "sentido": "entró" if value > 0 else "salió",
                        "importe": amount(abs(value), "ARS")})
        return out

    def read(self, params: dict[str, str]) -> Reading:
        files = sorted(self._dir.glob("*.csv")) if self._dir.is_dir() else []
        if not files:
            raise ConnectorError("falta_conectar", "Bruno todavía no pasó ningún extracto.")
        rows, warnings = [], []
        for path in files:
            try:
                rows += self._file(path)
            except (OSError, ValueError, csv.Error):
                warnings.append(f"No pude entender el extracto «{path.name}».")
        if not rows:
            raise ConnectorError("respuesta", "No pude entender ninguno de los extractos.")
        newest = max(p.stat().st_mtime for p in files)
        return Reading(source="Extractos que pasó Bruno", warnings=warnings, data={
            "ultimo_extracto": local(datetime.fromtimestamp(newest, timezone.utc)), "movimientos": rows})


EXTRA_CONNECTORS = (MercadoPagoConnector, WhopConnector, PayPalConnector, ElevenLabsConnector, ExpoConnector, DomainsConnector,
                    GroupsConnector, HouseBillsConnector, MeetingsConnector, MeetingNotesConnector, SearchConsoleConnector, GoogleCloudConnector, ZeptoMailConnector,
                    AnthropicConnector, MercadoLibreConnector, FacebookConnector, WebConnector, BanksConnector)
# Programadas y probadas con respuestas simuladas; falta el permiso.
WAITING = ("searchconsole", "googlecloud", "zeptomail", "anthropic", "mercadolibre", "facebook", "web", "bancos")
