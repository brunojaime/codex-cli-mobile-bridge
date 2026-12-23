"""Gastos de la tarjeta ICBC de Bruno: qué es de Nienfos, qué es personal y qué tiene que decidir Bruno.

Sin modelo: el resumen llega adjunto al Gmail de Bruno, se comprueba que lo mandó ICBC, se lee por script y el total
tiene que cerrar con el del resumen. Se cruza con Mercado Pago (dice con qué tarjeta se pagó y qué se compró) para no
contar dos veces, y con los recibos de los proveedores.

El permiso de Google abarca todo el Gmail; el límite lo pone este programa: sólo existen las búsquedas de ``QUERIES``, el
rol no puede pasar una búsqueda ni leer un correo, y nada escribe. Resúmenes, respuestas y movimientos quedan sólo en
``~/.private/nienfos-gastos`` (0600). Lo personal se cuenta pero no se nombra ni se suma a Nienfos.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import html
import json
import os
import re
import tempfile
import unicodedata
from datetime import date, datetime, timedelta, timezone
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Callable

from backend.app.application.services.role_connectors import (
    BadQuery,
    ConnectorError,
    MailConnector,
    Reading,
    _int,
    local,
    money,
)
from backend.app.application.services.role_connectors_extra import GoogleReader, MercadoPagoConnector, get_json
from backend.app.application.services.role_connectors_ops import http_form, pdf_text, utcnow

PRIVATE_DIR = "~/.private/nienfos-gastos"
NIENFOS, PERSONAL, DOUBT = "nienfos", "personal", "dudoso"
ANSWERS = {"nienfos": NIENFOS, "mio": PERSONAL, "mío": PERSONAL}
STATEMENT_FILE = re.compile(r"EResumenMaster\.pdf", re.IGNORECASE)
MONTHS = {m: i + 1 for i, m in enumerate("ene feb mar abr may jun jul ago sep oct nov dic".split())}

# Proveedores del negocio. Lo que no está acá ni en PERSONAL_SHOPS se le pregunta a Bruno.
NIENFOS_SHOPS = re.compile(r"^(APPLE\.COM/US|APPLE DEVELOPER|ZOHO|ZEPTOMAIL|CLOUDFLARE|ANTHROPIC|CLAUDE|ELEVENLABS|EXPO(\.DEV)?\b)")
PERSONAL_SHOPS = re.compile(
    r"^(PEDIDOSYA|RAPPI|CARREFOUR|COTO\b|JUMBO|DISCO\b|FARMACITY|FARMACIA|AYSA|EDESUR|EDENOR|METROGAS|SWISS ?MEDICAL|ASSIST\b|HIPERCHANGO|MARKET\b|RES\b|"
    r"MIGUSTO|JIROSUSHI|LAFOLIERESTO|BONAFIDE|ELTEATRO|PASSLINE|IMAGINARIOCUL|COMUNIDA|HBO|NETFLIX|SPOTIFY|DISNEY|"
    r"HAVANNA|KENTUCKY|CARPIGIANI|THE BEST KIOSCO|FDP\b)")
# Lo que dice Mercado Pago que se compró: comida y cosas del auto.
PERSONAL_THINGS = re.compile(r"\b(AUTO|AUTOS|AUTOMOTOR|CARPLAY|VOLKSWAGEN|SUSHI|PIZZA|HELAD|GELATERIA|KIOSCO|BODEGON|BODEGA|FAN DE PAN|CARREFOUR|HBO)\b")
# Varios nombres del mismo gasto: una sola pregunta.
SAME_SHOP = ((r"^(AUSA|AUSOL|AUOESTE|CEAMSE|CORREDORES VIALES|AUTOPISTA)\b.*", "PEAJES"), (r"^(AR )?UBER\b.*", "UBER"),
             (r"^(APPYPF|YPF|MASTERCARD APP YPF)\b.*|^YPF.*", "YPF"), (r"^MOVI(STAR|SAPPMOVIL)\b.*", "MOVISTAR"), (r"^PERSONAL\b.*", "PERSONAL (TELEFONÍA)"))
SMALL = {"ARS": 1_500_000, "USD": 500}  # Hasta acá, en total, un comercio va a «menores».
BIG_TRANSFER = 5_000_000
# Pueden ser las dos cosas: se pregunta gasto por gasto, aunque ya haya respondido por otro.
MIXED_SHOPS = re.compile(r"^(MERCADO ?LIBRE|MLIBR|MERCADO ?PAGO|GOOGLE|AMAZON(?! WEB)|PAYPAL|APPLE\.COM/BILL|TRANSFERENCIA|SIN NOMBRE|\d+ PRODUCTOS)")

SUPPLIERS = {"anthropic.com": "ANTHROPIC", "cloudflare.com": "CLOUDFLARE", "aws.com": "AMAZON WEB SERVI", "amazonaws.com": "AMAZON WEB SERVI",
             "apple.com": "APPLE", "zoho.com": "ZOHO", "zohocorp.com": "ZOHO", "zohostore.com": "ZOHO", "zeptomail.com": "ZOHO",
             "openai.com": "OPENAI", "elevenlabs.io": "ELEVENLABS", "whop.com": "WHOP", "github.com": "GITHUB"}
NIENFOS_MAIL = {"apple.com": "APPLE", "zohocorp.com": "ZOHO", "zeptomail.com": "ZOHO"}
QUERIES = {
    "resumenes": 'from:icbc.com.ar subject:"ICBC ERESUMEN" has:attachment newer_than:{dias}d',
    "recibos": "from:({proveedores}) subject:(receipt OR invoice OR recibo OR factura OR payment OR charged OR billing) newer_than:{dias}d",
}


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))


def shop(description: str) -> str:
    """El comercio, sin la pasarela que lo cobró ni números que cambian cada mes."""
    name = _plain(description).upper().strip()
    name = re.sub(r"^(MERPAGO|MERCPAGO|DLO|MOD|PAYU|DLOCAL)\s*\*\s*", "", name)
    name = re.split(r"\(", name)[0]
    name = re.sub(r"\s*\*\s*", " ", name) if not name.startswith("PEDIDOSYA") else "PEDIDOSYA"
    if name.startswith("GOOGLE") or name.startswith("FACEBK"):
        name = " ".join(re.findall(r"[A-Z]+", name)[:2 if name.startswith("GOOGLE") else 1])
    if name.startswith(("MICROSOFT", "CABIFY", "UBER", "OPENAI", "ANTHROPIC", "ZOHO", "MLIBR", "AYSA")):
        name = re.match(r"MICROSOFT|CABIFY|UBER|OPENAI|ANTHROPIC|ZOHO|MLIBR|AYSA", name).group()
    name = re.sub(r"\s*\d{1,2}/\d{2}\s*$", "", name)
    for pattern, common in SAME_SHOP:
        if re.match(pattern, name):
            return common
    return re.sub(r"(\s+|(?<=[A-Z]))\d+$", "", re.sub(r"\s+", " ", name)).strip() or "SIN NOMBRE"


def classify(row: dict, answers: dict) -> str:
    """Primero la respuesta para ese gasto; los comercios mixtos nunca heredan la de otro."""
    given = answers.get("gastos", {}).get(row["id"])
    if given:
        return given
    if MIXED_SHOPS.search(row["comercio"]):
        return DOUBT
    given = answers.get("comercios", {}).get(row["comercio"])
    if given:
        return given
    if NIENFOS_SHOPS.search(row["comercio"]):
        return NIENFOS
    if PERSONAL_SHOPS.search(row["comercio"]) or PERSONAL_THINGS.search(_plain(row["detalle"] or "").upper()):
        return PERSONAL
    return DOUBT


# -- el resumen ---------------------------------------------------------------------------------------

_DATE = r"(\d{2})-([A-Za-z]{3})-(\d{2})"
_AMOUNT = re.compile(r"-?\d+(?:\.\d{3})*,\d{2}(?!\d)")
_ROW = re.compile(rf"^\s*{_DATE}\s+(?P<what>.+?)\s+(?P<coupon>\d{{5}})\s+(?P<amount>-?\d+(?:\.\d{{3}})*,\d{{2}})\s*$")
_SECTIONS = {"compras del mes": "compra", "debitos automaticos": "débito automático", "cuotas del mes": "cuota"}
# Todo lo que hay entre el subtotal y el saldo es un cargo, se llame como se llame.
_TAX = re.compile(r"^\s*(?P<what>\S.*?)\s{2,}(?P<rest>-?\d[\d.]*,\d{2}(?:\s+-?\d[\d.]*,\d{2})?)\s*$")


def cents(text: str) -> int:
    return int(text.replace(".", "").replace(",", ""))


def _day(d: str, m: str, y: str) -> date:
    return date(2000 + int(y), MONTHS[_plain(m).lower()], int(d))


def parse_statement(text: str) -> dict:
    """Lee el resumen y dice si cierra. Un renglón que no entiende hace que no cierre: nunca se calla."""
    lines = text.splitlines()
    closing = re.search(rf"Estado de cuenta al:\s*{_DATE}", text)
    balance = re.search(r"Saldo actual:\s*\$\s*(-?[\d.]+,\d{2})\s*U\$S\s*(-?[\d.]+,\d{2})", text)
    start = next((i for i, line in enumerate(lines) if "DETALLE DEL MES" in line), None)
    total_line = next((line for line in lines if re.search(r"\bTOTAL TITULAR\b", line)), None)
    if not closing or not balance or start is None or total_line is None:
        raise ValueError("No es un resumen con el formato que conozco.")
    spots = list(_AMOUNT.finditer(total_line))
    if len(spots) != 2:
        raise ValueError("No encuentro los totales en pesos y dólares.")
    # Cada importe va alineado a la derecha bajo su columna.
    middle = (spots[0].end() + spots[1].end()) / 2
    totals = {"ARS": cents(spots[0].group()), "USD": cents(spots[1].group())}
    closed = _day(*closing.groups())
    rows, section, unread = [], "compra", 0
    for line in lines[start:]:
        if re.search(r"\bTOTAL TITULAR\b", line):
            break
        head = re.match(r"\s*FECHA\s+(.+?)\s*$", line)
        if head:
            section = _SECTIONS.get(_plain(head.group(1)).lower(), "otro")
            continue
        found = _ROW.match(line)
        if not found:
            unread += bool(re.match(rf"\s*{_DATE}\s+\S", line))
            continue
        what = found["what"].strip()
        quota = re.search(r"\s(\d{2}/\d{2})$", what) if section == "cuota" else None
        if quota:
            what = what[:quota.start()].strip()
        amount = cents(found["amount"])
        abroad = re.search(r"\(\s*([A-Z]{3})\s*,\s*([A-Z]{3})\s*,\s*([\d.]+,\d{2})\)", what)
        currency = "ARS" if found.end("amount") <= middle else "USD"
        rows.append(_row(_day(*found.group(1, 2, 3)), what, amount, currency, kind=section, quota=quota.group(1) if quota else None,
                         coupon=found["coupon"], original=f"{abroad[2]} {abroad[3]}" if abroad and abroad[2] != currency else None))
    taxes = []
    charges = next((i for i, line in enumerate(lines[:start]) if re.match(r"\s*SUBTOTAL\b", line)), start)
    for line in lines[charges + 1:start]:
        if re.match(r"\s*SALDO ACTUAL\b", line):
            break
        tax = _TAX.match(line)
        if tax:
            values = [cents(v) for v in tax["rest"].split()] + [0]
            taxes.append({"concepto": re.sub(r"\s+", " ", tax["what"]).strip(), "ARS": values[0], "USD": values[1]})
    # Lo que quedó del resumen anterior sin pagar no es gasto nuevo, pero entra en el saldo.
    left = next((line for line in lines[:start] if "SALDO PENDIENTE" in line), "")
    owed = [cents(m.group()) for m in _AMOUNT.finditer(left)] or [0, 0]
    final = {"ARS": cents(balance[1]), "USD": cents(balance[2])}
    read = {c: sum(r["importe"] for r in rows if r["moneda"] == c) for c in totals}
    problems = [f"los consumos en {c} leídos no dan el total del resumen" for c in totals if read[c] != totals[c]]
    problems += [f"el saldo en {c} no cierra con consumos, impuestos y percepciones"
                 for i, c in enumerate(totals) if (owed + [0, 0])[i] + totals[c] + sum(t[c] for t in taxes) != final[c]]
    if unread:
        problems.append(f"{unread} renglones que no entendí")
    return {"mes": closed.strftime("%Y-%m"), "cierre": closed.isoformat(), "gastos": rows, "impuestos": taxes, "consumos": totals,
            "saldo": final, "problemas": problems}


def _row(day: date, what: str, amount: int, currency: str, *, kind: str, quota: str | None = None, coupon: str = "",
         original: str | None = None, source: str = "tarjeta") -> dict:
    name = shop(what)
    # Una compra en cuotas es la misma todos los meses: la respuesta de Bruno vale para todas sus cuotas.
    seed = f"{name}|{day}|{quota.split('/')[1]}|{abs(amount) // 1000}" if quota else f"{name}|{day}|{amount}|{currency}|{coupon}"
    return {"id": hashlib.sha256(seed.encode()).hexdigest()[:10], "fecha": day.isoformat(), "comercio": name, "importe": amount, "moneda": currency,
            "tipo": "devolución" if amount < 0 else kind, "cuota": quota, "original": original, "fuente": source, "detalle": None, "recibo": None}


# -- Mercado Pago ---------------------------------------------------------------------------------------

def from_mercadopago(payments: list[dict], me: str, last4: str) -> tuple[list[dict], list[dict]]:
    """(pagos con la tarjeta, pagos con plata de la cuenta). Con otra tarjeta no son de esta revisión."""
    card, cash = [], []
    for p in payments:
        collector = str((p.get("collector") or {}).get("id") or p.get("collector_id"))
        if collector == me or p.get("status") not in {"approved", "refunded"} or p.get("operation_type") == "card_validation":
            continue
        day = datetime.fromisoformat(p.get("date_approved") or p["date_created"]).date()
        what = (p.get("description") or "").strip()[:80] or None
        quotas = int(p.get("installments") or 1)
        amount = round(float(p["transaction_amount"]) * 100)
        total = round(float((p.get("transaction_details") or {}).get("total_paid_amount") or p["transaction_amount"]) * 100)
        if (p.get("card") or {}).get("last_four_digits") == last4:
            row = _row(day, str(p.get("statement_descriptor") or "MERPAGO*SIN NOMBRE"), total, str(p.get("currency_id") or "ARS"), kind="compra",
                       coupon=str(p["id"]), source="Mercado Pago con la tarjeta")
            card.append(row | {"detalle": what, "cuotas": quotas, "neto": amount, "devuelto": p["status"] == "refunded"})
        elif p.get("payment_type_id") == "account_money" and p["status"] == "approved":
            person = p.get("operation_type") == "money_transfer"
            row = _row(day, f"TRANSFERENCIA A …{collector[-4:]}" if person else re.sub(r"(?i)^(producto de|compra en)\s+", "", what or "") or "MERCADO PAGO SIN NOMBRE", amount,
                       str(p.get("currency_id") or "ARS"), kind="transferencia" if person else "compra", coupon=str(p["id"]), source="plata de Mercado Pago")
            if person:  # shop() le sacaría el número.
                row["comercio"] = f"TRANSFERENCIA A …{collector[-4:]}"
            cash.append(row | {"detalle": what})
    return card, cash


def _same_purchase(row: dict, paid: dict) -> bool:
    if row["moneda"] != paid["moneda"] or abs((date.fromisoformat(row["fecha"]) - date.fromisoformat(paid["fecha"])).days) > 3:
        return False
    a, b = row["comercio"].replace(" ", ""), paid["comercio"].replace(" ", "")
    if not (a.startswith(b[:10]) or b.startswith(a[:10])):
        return False
    if row["cuota"]:
        n = int(row["cuota"].split("/")[1])
        return n == paid["cuotas"] and min(abs(abs(row["importe"]) - v / n) for v in (paid["importe"], paid["neto"])) <= max(200, abs(row["importe"]) // 50)
    return abs(row["importe"]) in {paid["importe"], paid["neto"]}


def merge(rows: list[dict], paid: list[dict]) -> list[dict]:
    """Suma a cada renglón del resumen lo que dice Mercado Pago; devuelve los pagos que el resumen todavía no trae."""
    left = list(paid)
    purchases: dict[str, dict] = {}  # Cuotas de una misma compra: el mismo pago de Mercado Pago.
    for row in rows:
        match = purchases.get(row["id"]) if row["cuota"] else None
        if match is None:
            match = next((p for p in left if _same_purchase(row, p)), None)
            if match is not None and row["importe"] > 0:
                left.remove(match)
                if row["cuota"]:
                    purchases[row["id"]] = match
        if match is not None:
            row["detalle"] = match["detalle"]
            row["fuente"] = "tarjeta, por Mercado Pago"
    return left


# -- repetidos --------------------------------------------------------------------------------------------

def repeated(rows: list[dict]) -> list[dict]:
    """Comercios que cobraron en más de un mes (las cuotas no son una suscripción)."""
    months: dict[tuple, dict[str, int]] = {}
    for r in rows:
        if not r["cuota"] and r["importe"] > 0:
            seen = months.setdefault((r["comercio"], r["moneda"]), {})
            seen[r["mes"]] = seen.get(r["mes"], 0) + r["importe"]
    return [{"comercio": name, "meses": {m: money(v, cur) for m, v in sorted(seen.items())}}
            for (name, cur), seen in sorted(months.items()) if len(seen) > 1]


def doubled(rows: list[dict]) -> list[dict]:
    """Mismo comercio e importe con dos días o menos de diferencia. Lo chico (peajes, viajes) no se avisa."""
    found = []
    ordered = sorted((r for r in rows if not r["cuota"] and r["importe"] >= (500 if r["moneda"] == "USD" else 500_000)), key=lambda r: r["fecha"])
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            if (a["comercio"], a["importe"], a["moneda"]) == (b["comercio"], b["importe"], b["moneda"]) and \
                    (date.fromisoformat(b["fecha"]) - date.fromisoformat(a["fecha"])).days <= 2:
                found.append({"comercio": a["comercio"], "importe": money(a["importe"], a["moneda"]), "fechas": [a["fecha"], b["fecha"]]})
                break
    return found


# -- archivos privados -------------------------------------------------------------------------------------

class PrivateFiles:
    def __init__(self, root: str | Path) -> None:
        self._root = Path(root).expanduser()

    def load(self, name: str) -> dict:
        path = self._root / name
        if not path.exists():
            return {}
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # Tomarlo como vacío borraría las respuestas de Bruno en la próxima.
            raise ConnectorError("archivo", f"No puedo leer «{name}» de la carpeta privada de gastos.") from None
        return value if isinstance(value, dict) else {}

    def save(self, name: str, value: dict) -> None:
        self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self._root)  # Nace 0600.
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False)
        os.replace(tmp, self._root / name)


# -- el conector -------------------------------------------------------------------------------------------

def _walk(part: dict):
    yield part
    for child in part.get("parts") or []:
        yield from _walk(child)


def _first(headers: list[dict], name: str) -> str:
    return next((h["value"] for h in headers if h["name"].lower() == name), "")


def from_domain(headers: list[dict], domain: str) -> bool:
    """El remitente es de ese dominio y Google comprobó la firma. Sólo vale el resultado que puso Google (el primero)."""
    sender = parseaddr(_first(headers, "from"))[1].lower().rpartition("@")[2]
    result = _first(headers, "authentication-results")
    return (sender == domain or sender.endswith("." + domain)) and result.strip().startswith("mx.google.com") and "dmarc=pass" in result


class ExpensesConnector(GoogleReader):
    id, name, service = "gastos", "Gastos de la tarjeta (ICBC y Mercado Pago)", "Gmail"
    HOST = "https://gmail.googleapis.com"
    PATHS = (r"/gmail/v1/users/me/messages", r"/gmail/v1/users/me/messages/[0-9a-f]+", r"/gmail/v1/users/me/messages/[0-9a-f]+/attachments/[\w-]+")
    SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
    params = frozenset({"meses"})
    cache_seconds = 900.0
    usage = ("gastos: gastos de Nienfos y dudosos de la tarjeta ICBC (meses=3). La tarjeta también la usa Bruno para lo suyo: que esté en la "
             "tarjeta no lo hace gasto de Nienfos. Los dudosos se le muestran a Bruno y contesta «Nienfos» o «mío»; lo personal no se nombra. "
             ""
             "cuando conteste, guardalo con: curl -s -X POST …/voice/gastos -H 'content-type: application/json' "
             "-d '{\"role_id\":\"tesorero\",\"que\":\"<comercio, o id del gasto si se contesta gasto por gasto>\",\"de\":\"nienfos\"}' (o \"mío\"). "
             "Nunca cargues nada en Gestión sin su OK")

    def __init__(self, config: dict, get=get_json, form=http_form, now: Callable[[], datetime] = utcnow, mercadopago=None, mail=None,
                 to_text: Callable[[bytes], str] = pdf_text) -> None:
        super().__init__({"acceso": "~/.private/nienfos-conectores/gmail.json", **config}, get, form, now)
        self._last4 = str(config.get("tarjeta") or "1572")
        self._files = PrivateFiles(config.get("carpeta") or PRIVATE_DIR)
        self._mp = mercadopago or MercadoPagoConnector({}, get=get, now=now)
        self._mail = mail or MailConnector({})
        self._to_text = to_text

    def _rejected(self, status: int, body: Any) -> ConnectorError:
        if status == 403 and re.search(r"rate ?limit|quota", json.dumps(body or {}), re.IGNORECASE):
            return ConnectorError("rate_limited", "Gmail pidió esperar: demasiadas consultas seguidas.")
        return super()._rejected(status, body)

    def _search(self, name: str, days: int, limit: int) -> list[str]:
        query = QUERIES[name].format(dias=days, proveedores=" OR ".join(SUPPLIERS))
        body = self._get("/gmail/v1/users/me/messages", q=query, maxResults=limit)
        return [m["id"] for m in body.get("messages") or []]

    def _message(self, id: str) -> dict:
        return self._get(f"/gmail/v1/users/me/messages/{id}", format="full")

    def _statements(self, months: int, warnings: list[str]) -> list[dict]:
        kept = self._files.load("resumenes.json")
        fresh, found = False, []
        for id in self._search("resumenes", 31 * months + 20, 12):
            if id not in kept:
                message = self._message(id)
                headers = message["payload"].get("headers") or []
                if not from_domain(headers, "icbc.com.ar"):
                    warnings.append("Llegó un correo que dice ser el resumen de ICBC y no pude comprobar que lo sea: no lo usé.")
                    continue
                pdf = next((p for p in _walk(message["payload"]) if STATEMENT_FILE.fullmatch(p.get("filename") or "")), None)
                if pdf is None:
                    warnings.append("Un correo de ICBC no trae el resumen adjunto.")
                    continue
                raw = self._get(f"/gmail/v1/users/me/messages/{id}/attachments/{pdf['body']['attachmentId']}")["data"]
                try:
                    kept[id] = parse_statement(self._to_text(base64.urlsafe_b64decode(raw)))
                except (ValueError, KeyError, binascii.Error):
                    warnings.append(f"No pude leer el resumen que llegó el {local(_received(message))}: puede pedir clave o haber cambiado de formato.")
                    continue
                fresh = True
            found.append(kept[id])
        if fresh:
            self._files.save("resumenes.json", kept)
        latest = {s["cierre"]: s for s in found}
        return [json.loads(json.dumps(latest[c])) for c in sorted(latest)][-months:]

    def _payments(self, since: date, warnings: list[str]) -> tuple[list[dict], list[dict]]:
        try:
            me = str(self._mp._get("/users/me")["id"])
            days, rows = min(364, (self._now().date() - since).days + 5), []
            while True:
                body = self._mp._get("/v1/payments/search", sort="date_created", criteria="desc", range="date_created",
                                     begin_date=f"NOW-{days}DAYS", end_date="NOW", limit=100, offset=len(rows))
                page = self._mp._rows(body, "results")
                rows += page
                if not page or len(rows) >= min(1000, int((body.get("paging") or {}).get("total") or 0)):
                    break
            if len(rows) >= 1000:
                warnings.append("Mercado Pago tiene más de 1000 movimientos en el período: puede faltar alguno.")
            return from_mercadopago(rows, me, self._last4)
        except ConnectorError as exc:
            warnings.append(f"No pude cruzar con Mercado Pago: {exc.reason} Lo de después del último resumen no se ve.")
            return [], []

    def _receipts(self, rows: list[dict], days: int, warnings: list[str]) -> list[dict]:
        """Marca los gastos que tienen recibo en el Gmail; devuelve los recibos que no aparecen en la tarjeta."""
        kept = self._files.load("recibos.json")
        ids = self._search("recibos", days, 60)
        if len(ids) >= 60:
            warnings.append("Hay más de 60 recibos: se miraron los 60 más nuevos.")
        for id in ids:
            if id in kept:
                continue
            message = self._message(id)
            headers = message["payload"].get("headers") or []
            supplier = next((s for d, s in SUPPLIERS.items() if from_domain(headers, d)), None)
            kept[id] = {"proveedor": supplier, "fecha": _received(message).date().isoformat(), "usd": _dollars(message) if supplier else []}
        try:
            for domain, supplier in NIENFOS_MAIL.items():
                for m in self._mail._call("search", f"--de={domain}", f"--desde={self._now().date() - timedelta(days=days)}", "--limite=20", "invoice"):
                    key = f"nienfos:{m['id']}"
                    if key not in kept:
                        full = self._mail._call("read", m["id"])
                        kept[key] = {"proveedor": supplier, "fecha": str(full["fecha"])[:10], "usd": _amounts(str(full.get("texto") or ""))}
                    ids.append(key)
        except (ConnectorError, BadQuery) as exc:
            warnings.append(f"No pude mirar los recibos del correo de Nienfos: {exc}")
        self._files.save("recibos.json", kept)
        loose = []
        for i, r in ((i, kept[i]) for i in dict.fromkeys(ids)):
            if not r["proveedor"] or not r["usd"]:
                continue
            row = next((x for x in rows if x["comercio"].startswith(r["proveedor"]) and x["moneda"] == "USD" and x["importe"] in r["usd"]
                        and abs((date.fromisoformat(x["fecha"]) - date.fromisoformat(r["fecha"])).days) <= 7), None)
            if row is not None:
                row["recibo"] = "en el correo de Nienfos" if i.startswith("nienfos:") else "en el Gmail de Bruno"
            else:
                loose.append({"proveedor": r["proveedor"], "fecha": r["fecha"], "importe": money(max(r["usd"]), "USD")})
        return loose

    def read(self, params: dict[str, str]) -> Reading:
        months = _int(params, "meses", 3, 1, 6)
        warnings: list[str] = []
        statements = self._statements(months, warnings)
        if not statements:
            raise ConnectorError("respuesta", " ".join(warnings) or "No encontré resúmenes de la tarjeta en el correo.")
        if len(statements) < months:
            warnings.append(f"Encontré {len(statements)} resúmenes de {months}.")
        rows = [r | {"mes": s["mes"]} for s in statements for r in s["gastos"]]
        first = date.fromisoformat(statements[0]["cierre"]) - timedelta(days=35)
        closing = statements[-1]["cierre"]
        card, cash = self._payments(first, warnings)
        pending = [p | {"mes": "en curso", "cuota": f"01/{p['cuotas']:02d}" if p["cuotas"] > 1 else None} for p in merge(rows, card)
                   if p["fecha"] > closing and not p["devuelto"]]
        loose = self._receipts(rows, 31 * months + 20, warnings)
        rows += pending + [c | {"mes": c["fecha"][:7]} for c in cash if c["fecha"] >= first.isoformat()]
        answers = self._files.load("respuestas.json")
        for r in rows:
            r["grupo"] = classify(r, answers)
        for s in statements:
            for p in s["problemas"]:
                warnings.append(f"El resumen de {s['mes']} NO CIERRA: {p}.")
        warnings.append("Lo de «en curso» es sólo lo pagado con la tarjeta por Mercado Pago: lo demás se ve recién con el próximo resumen.")
        ours = [r for r in rows if r["grupo"] == NIENFOS]
        doubts = [r for r in rows if r["grupo"] == DOUBT]
        big, small, transfers = _questions(doubts)
        return Reading(source=f"Resúmenes ICBC (Gmail de Bruno) y Mercado Pago, tarjeta terminada en {self._last4}", warnings=warnings,
                       expires_at=self.access().get("expiresAt"), data={
            "resumenes": [{"mes": s["mes"], "cierre": s["cierre"], "cierra": not s["problemas"],
                           "consumos": _both(s["consumos"]), "impuestos_y_percepciones": _both({c: sum(t[c] for t in s["impuestos"]) for c in ("ARS", "USD")}),
                           "saldo": _both(s["saldo"]), "nienfos": _sum([r for r in ours if r["mes"] == s["mes"]])} for s in statements],
            "nienfos": [_shown(r) for r in ours],
            "nienfos_por_proveedor": _by_shop(ours),
            "dudosos": big, "dudosos_menores": small, "transferencias_chicas": transfers,
            "se_repiten": repeated(ours + doubts), "posibles_duplicados": doubled(ours + doubts),
            "recibos_que_no_estan_en_la_tarjeta": loose,
            "personales": {"cantidad": len(rows) - len(ours) - len(doubts), "nota": "Quedan afuera: no se nombran ni se suman a Nienfos."},
            "monedas": "Pesos y dólares van separados; no se convirtió nada."})

    # -- lo que contesta Bruno ---------------------------------------------------------------------------
    def answer(self, target: str, whose: str) -> str:
        """Guarda «Nienfos» o «mío». Por comercio; en los mixtos, sólo para ese gasto."""
        group = ANSWERS.get((whose or "").strip().lower())
        if group is None:
            raise BadQuery("La respuesta es «nienfos» o «mío».")
        answers = self._files.load("respuestas.json")
        target = (target or "").strip()
        if re.fullmatch(r"[0-9a-f]{10}", target):
            answers.setdefault("gastos", {})[target] = group
            said = "ese gasto"
        else:
            name = _plain(target).upper()
            if not name:
                raise BadQuery("Falta decir de qué comercio o gasto.")
            if MIXED_SHOPS.search(name):
                raise BadQuery("Ese comercio puede ser las dos cosas: se contesta gasto por gasto, con su id.")
            answers.setdefault("comercios", {})[name] = group
            said = name
        self._files.save("respuestas.json", answers)
        return f"Anotado: {said} es {'de Nienfos' if group == NIENFOS else 'personal'}."


def _received(message: dict) -> datetime:
    return datetime.fromtimestamp(int(message["internalDate"]) / 1000, timezone.utc)


def _dollars(message: dict) -> list[int]:
    text = ""
    for part in _walk(message["payload"]):
        if part.get("mimeType") in {"text/plain", "text/html"} and (part.get("body") or {}).get("data"):
            text += " " + base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", "replace")
    return _amounts(html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(style|script).*?</\1>", " ", text))))


def _amounts(text: str) -> list[int]:
    return sorted({round(float(m.replace(",", "")) * 100) for m in re.findall(r"(?:\$|USD)\s?(\d[\d,]*\.\d{2})", text)} - {0})


def _both(value: dict[str, int]) -> str:
    return " + ".join(money(value[c], c) for c in ("ARS", "USD") if value.get(c)) or money(0, "ARS")


def _sum(rows: list[dict]) -> str:
    return _both({c: sum(r["importe"] for r in rows if r["moneda"] == c) for c in ("ARS", "USD")})


def _shown(r: dict) -> dict:
    keys = ("id", "fecha", "comercio", "tipo", "cuota", "original", "detalle", "fuente", "recibo", "mes")
    return {"importe": money(r["importe"], r["moneda"]), **{k: r[k] for k in keys if r.get(k)}}


def _by_shop(rows: list[dict]) -> list[dict]:
    names = sorted({r["comercio"] for r in rows})
    return [{"comercio": n, "veces": sum(r["comercio"] == n for r in rows), "total": _sum([r for r in rows if r["comercio"] == n])} for n in names]


def _questions(rows: list[dict]) -> tuple[list[dict], dict, dict]:
    """Una pregunta por comercio; en los mixtos, gasto por gasto. Lo más caro primero, y lo chico junto en un renglón."""
    tiny = [r for r in rows if r["tipo"] == "transferencia" and r["importe"] < BIG_TRANSFER]
    rest = [r for r in rows if r not in tiny]
    out, minor = [], []
    for name in {r["comercio"] for r in rest}:
        mine = [r for r in rest if r["comercio"] == name]
        if all(sum(abs(r["importe"]) for r in mine if r["moneda"] == c) <= SMALL[c] for c in SMALL):
            minor += mine
            continue
        mixed = bool(MIXED_SHOPS.search(name))
        out.append((max(abs(r["importe"]) * (1500 if r["moneda"] == "USD" else 1) for r in mine),
                    {"comercio": name, "veces": len(mine), "total": _sum(mine), "se_contesta": "gasto por gasto" if mixed else "una vez por comercio",
                     "gastos": [_shown(r) for r in (mine if mixed else mine[-3:])]}))
    return ([q for _, q in sorted(out, key=lambda x: -x[0])],
            {"cantidad": len(minor), "total": _sum(minor), "comercios": sorted({r["comercio"] for r in minor})},
            {"cantidad": len(tiny), "total": _sum(tiny), "nota": "Transferencias a personas de menos de ARS 50.000 cada una."})
