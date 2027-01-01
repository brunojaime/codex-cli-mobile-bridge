"""Un adaptador por conector: cada cuánto mira, qué es nuevo, cómo se llama y de qué rol es.

Agregar un conector = agregar acá su clase y sumarla a ``ADAPTERS``, o decir en ``NO_NEWS`` por qué no puede tener
novedades. ``tests/test_novelties_adapters.py`` falla si falta. Guía: docs/novedades.md.

Un adaptador sólo traduce lo que ya devuelve su conector de lectura: no tiene credenciales ni sabe avisar.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Callable

from backend.app.application.services.role_connectors import ConnectorError, Reading, parse_at
from backend.app.novelties.dates import ART, meeting_time, talks_about_meeting
from backend.app.novelties.drafts import guest_name, invitation
from backend.app.novelties.model import COMING, LOG, NORMAL, URGENT, Item, Open, Poll, clean, is_suspicious, plain, uid

MIN, HOUR = 60, 3600
Read = Callable[[dict[str, str]], Reading]


def _ago(at: str | None, now: datetime) -> timedelta:
    when = parse_at(at)
    return now - when if when else timedelta(0)


def _clock(at: datetime) -> str:
    return at.astimezone(ART).strftime("%H:%M")


def _day(at: datetime) -> str:
    """Siempre la fecha: entre que se detecta y se cuenta puede pasar una noche. «hoy» y «mañana» los pone la bandeja."""
    here = at.astimezone(ART)
    return f"el {'lunes martes miércoles jueves viernes sábado domingo'.split()[here.weekday()]} {here.day}/{here.month}"


def _same(text: str) -> str:
    """Una alerta con la medición en el texto («tarda 6,6 s») es la misma aunque cambie el número."""
    return re.sub(r"\d+(?:[.,]\d+)*", "#", plain(text))


_HALF = re.compile(r"cortad|hay mas|se muestran|no pude|no responde|no esta conectada|puede faltar")


def _days(now: datetime, memo: dict, low: int, high: int) -> str:
    """Cuánto mirar para atrás: si el detector estuvo apagado, desde la última lectura buena."""
    last = parse_at(memo.get("read_at")) or now
    return str(min(high, max(low, (now - last).days + 2)))


EXPIRES_SOON, EXPIRES_NOW = timedelta(days=14), timedelta(days=3)


def expiring(id: str, poll: Poll, expires_at: str | None, now: datetime) -> Poll:
    """Un acceso que está por vencer se avisa antes: dos semanas antes y otra vez a los tres días."""
    ends = parse_at(expires_at)
    if ends and timedelta(0) < ends - now <= EXPIRES_SOON:
        close = ends - now <= EXPIRES_NOW
        title = f"El acceso para leer {id} vence {_day(ends)}"
        poll.open.append(Open("acceso", title, "ingeniera", due=ends.isoformat()))
        poll.items.append(Item(f"acceso:{ends.date()}:{'cerca' if close else 'pronto'}", title, "ingeniera", level=NORMAL,
                               topic=f"fuente:{id}", timed=True, about="acceso", detail="Hay que renovarlo antes de esa fecha o esa fuente deja de leerse."))
    return poll


class Adapter:
    id = ""
    every = 10 * MIN
    role = "encargado"

    def query(self, now: datetime, memo: dict) -> dict[str, str]:
        return {}

    def poll(self, read: Read, now: datetime, memo: dict) -> Poll:
        reading = read(self.query(now, memo))
        poll = self.items(reading.data, now, memo)
        # Una lista cortada o a medias no es «sin novedades».
        poll.partial += [w for w in reading.warnings if _HALF.search(plain(w))]
        return expiring(self.id, poll, reading.expires_at, now)

    def items(self, data: dict[str, Any], now: datetime, memo: dict) -> Poll:
        raise NotImplementedError


def decision_title(project: str, question: str | None) -> str:
    asks = clean(question, 90)
    return f"{project} espera tu decisión" + (f": {asks}" if asks else "")


class Bridge(Adapter):
    """Los resultados de las ejecuciones ya avisan solos: acá va lo que quedó esperando."""

    id, every = "bridge", 2 * MIN
    WAIT = timedelta(hours=12)

    def items(self, data, now, memo):
        poll = Poll()
        for e in data["esperan_decision"]:
            if (e.get("rol") or "") == "":
                continue
            poll.open.append(Open(e["id"], decision_title(e["proyecto"], e.get("pregunta")), e["rol"]))
            if _ago(e["hora"], now) >= self.WAIT:
                poll.items.append(Item(f"{e['id']}:{e['hora']}", f"{e['proyecto']} espera tu decisión desde {_day(parse_at(e['hora']))}",
                                       e["rol"], topic="bridge:decisiones", at=e["hora"], about=e["id"], detail=clean(e.get("pregunta"), 200)))
        for e in data["detenidas"]:
            if e.get("sin_ver"):
                poll.open.append(Open(e["id"], f"{e['proyecto']} quedó detenido", e["rol"]))
        return poll


# Quién manda, de qué rol es y qué significa. El primero que coincide decide.
_SENDERS = (
    (r"(facebook|facebookmail|meta|instagram|whatsapp)\.com$", "Meta", "ingeniera"),
    (r"(^|\.)apple\.com$", "Apple", "ingeniera"),
    (r"(^|\.)google\.com$", "Google", "ingeniera"),
    (r"(mercadopago|mercadolibre)\.", "Mercado Pago o Mercado Libre", "tesorero"),
    (r"(paypal|whop|stripe)\.com$", "un servicio de pagos", "tesorero"),
    (r"(afip|arca)\.gob\.ar$", "ARCA", "tesorero"),
    (r"(anthropic|claude|cloudflare|github|elevenlabs|expo)\.(com|dev|io|ai)$", "un servicio que usamos", "ingeniera"),
)
_APPROVED = re.compile(r"\b(aprobad\w|approved|aceptad\w|accepted|is now available|ya esta disponible|ready for sale|fue verificad\w)\b")
_REJECTED = re.compile(r"\b(rechazad\w|rejected|not approved|no (?:fue|se) aprob\w+|unresolved issues|infraccion|violation|suspendid\w|suspended|"
                       r"deshabilitad\w|disabled|removed|removal)\b")
_SECRET = re.compile(r"\b(codigo de (?:verificacion|seguridad|acceso|confirmacion)|verification code|security code|one-time|otp|"
                     r"contrasena|password reset|restablece\w*)\b")
_SECURITY = re.compile(r"\b(inicio de sesion (?:nuevo|sospechoso)|nuevo inicio de sesion|new sign-?in|alerta de seguridad|security alert|"
                       r"actividad (?:inusual|sospechosa)|unusual activity)\b")
_MONEY = re.compile(r"\b(vence\w*|vencid\w|factura|invoice|payment failed|pago rechazado|no pudimos cobrar|overdue|suspension)\b")
_BULK = re.compile(r"(^|[.+_-])(no-?reply|noreply|newsletter|news|marketing|promo\w*|notifications?|info-?mail|mailer|hello|updates?)([.+_@-]|$)")
_FACT_OF = {"Meta": "meta.revision", "Apple": "apple.revision", "Google": "google.revision", "Mercado Pago o Mercado Libre": "mercadolibre.revision"}


class Mail(Adapter):
    id, every = "correo", 5 * MIN
    OWN = "nienfos.com"

    def __init__(self, authentic: Callable[[str], bool] | None = None) -> None:
        # Un remitente se escribe a mano: una aprobación vale sólo si el servidor de correo confirmó el dominio.
        self._authentic = authentic or (lambda _id: False)

    def query(self, now, memo):
        # Desde el día anterior a la última lectura buena: si estuvo apagado, no se pierde nada.
        last = parse_at(memo.get("read_at")) or now
        return {"desde": (min(last, now) - timedelta(days=1)).astimezone(ART).date().isoformat(), "limite": "200"}

    def poll(self, read, now, memo):
        reading = read(self.query(now, memo))
        known = set(memo.get("known") or [])
        poll = Poll(memo={"known": [m["id"] for m in reading.data["correos"]][:400]})
        if any("cortada" in w for w in reading.warnings):
            poll.partial.append("Llegaron más correos de los que se pueden leer juntos.")
        for m in reading.data["correos"]:
            poll.items.append(self._item(m, check=bool(known) and m["id"] not in known))
        return poll

    def _item(self, m: dict, *, check: bool) -> Item:
        sender = re.search(r"([^<\s@]+)@([\w.-]+)", m.get("de") or "")
        user, domain = (sender[1].casefold(), sender[2].casefold()) if sender else ("", "")
        subject = plain(m.get("asunto") or "")
        text = f"{subject} {plain(m.get('resumen') or '')}"
        who = clean(re.sub(r"<.*?>|\"", "", m.get("de") or "").strip() or user, 40)
        base = dict(key=m["id"], at=m.get("hora"), topic=f"correo:{domain or 'desconocido'}")
        if domain.endswith(self.OWN):
            # Avisos de nuestras propias apps: cada una tiene su conector.
            return Item(title=f"Aviso automático de una app: {clean(m.get('asunto'), 80)}", role="encargado", level=LOG, **base)
        for pattern, name, role in _SENDERS:
            if not re.search(pattern, domain):
                continue
            title = f"Mail de {name}: {clean(m.get('asunto'), 90)}"
            if _SECRET.search(text):
                return Item(title=f"Mail de {name} con un código o clave", role=role, level=LOG, **base)
            if _SECURITY.search(text):
                return Item(title=title, role=role, level=URGENT, **base)
            verdict = "rechazo" if _REJECTED.search(text) else "aprobacion" if _APPROVED.search(text) else None
            if verdict:
                real = self._authentic(m["id"]) if check else False
                note = "" if real or not check else "No pude confirmar que lo haya mandado de verdad: conviene mirarlo en su panel."
                return Item(title=title, role=role, level=URGENT if verdict == "rechazo" else NORMAL, detail=note,
                            state=verdict, fact=_FACT_OF.get(name) if verdict == "aprobacion" else None, verified=real, **base)
            if _MONEY.search(text):
                return Item(title=title, role=role, **base)
            return Item(title=title, role=role, level=LOG if _BULK.search(user) else NORMAL, **base)
        if _SECRET.search(text):
            return Item(title="Un mail con un código o clave", role="encargado", level=LOG, **base)
        if _BULK.search(user):
            return Item(title=f"Mail automático: {clean(m.get('asunto'), 80)}", role="encargado", level=LOG, **base)
        raw = f"Asunto: {m.get('asunto') or ''}\n{m.get('resumen') or ''}"
        return Item(title=f"{who} mandó un mail: {clean(m.get('asunto'), 80)}", role="vendedora", raw=raw, person=who,
                    origin=f"mail de {who}", proposal=meeting_proposal(raw, who, parse_at(m.get("hora"))), **base)


def meeting_proposal(text: str, who: str, at: datetime | None) -> dict | None:
    """Alguien habla de reunirse. Con día y hora claros se puede agendar; si no, se le pregunta a Bruno."""
    if at is None or not talks_about_meeting(text) or is_suspicious(text):
        return None
    when = meeting_time(text, at)
    return {"type": "evento", "title": f"Reunión con {who}", "start": when.isoformat() if when else None, "team": False}


class Calendar(Adapter):
    id, every, role = "calendario", 5 * MIN, "vendedora"
    SOON = timedelta(minutes=30)
    PREPARE = timedelta(hours=3)
    AFTER = (timedelta(minutes=10), timedelta(hours=3))
    DAYS = 14

    def query(self, now, memo):
        return {"dias": str(self.DAYS)}

    def poll(self, read, now, memo):
        poll = super().poll(read, now, memo)
        if poll.partial:
            poll.items = [i for i in poll.items if i.state != "cancelado"]
        return poll

    def items(self, data, now, memo):
        poll, seen = Poll(), {}
        for e in data["eventos"]:
            key = e.get("id") or f"{e['titulo']}|{e['desde']}"
            start, title = parse_at(e["desde"]), clean(e["titulo"], 70)
            if start is None:
                continue
            if e["dia_completo"]:
                start = datetime.fromisoformat(e["desde"]).replace(tzinfo=ART)
            if e["dia_completo"] and start.date() < now.astimezone(ART).date():
                continue
            seen[key] = {"d": e["desde"], "t": title, "all": e["dia_completo"]}
            when = _day(start) + ("" if e["dia_completo"] else f" a las {_clock(start)}")
            base = dict(role=self.role, topic="calendario:eventos")
            before = (memo.get("events") or {}).get(key)
            poll.items.append(Item(key, f"Cambió de horario: {title}, pasó a {when}" if before and before["d"] != e["desde"]
                                   else f"Evento nuevo: {title}, {when}", state=e["desde"], at=e.get("actualizado"), **base))
            for g in e["invitados"]:
                answer = {"accepted": "aceptó", "declined": "no va a", "tentative": "respondió «quizás» a"}.get(g.get("response"))
                if answer:
                    poll.items.append(Item(f"{key}:{g['name']}", f"{guest_name(g)} {answer} {title}" + (
                        "" if g["response"] != "declined" else f" ({when})"), state=g["response"], topic="calendario:respuestas",
                        role=self.role, level=NORMAL if g["response"] == "declined" else LOG))
            left = start - now
            if timedelta(0) < left <= timedelta(days=2) or (e["dia_completo"] and left > timedelta(days=-1) and left <= timedelta(days=2)):
                poll.open.append(Open(key, f"{title}, {when}", self.role, COMING, e["desde"]))
                waiting = [g for g in e["invitados"] if g.get("response") in (None, "needsAction")]
                silent = [guest_name(g) for g in waiting]
                if silent and not e["dia_completo"]:
                    who = " y ".join([", ".join(silent[:-1]), silent[-1]] if len(silent) > 1 else silent)
                    verb = "respondieron" if len(silent) > 1 else "respondió"
                    quiet = f"{who} no {verb} la invitación a {title}"
                    poll.open.append(Open(f"{key}:sin", quiet, self.role))
                    if left <= timedelta(hours=24):
                        poll.items.append(Item(f"{key}:sin:{e['desde']}", f"{who} todavía no {verb} la invitación a {title}, {when}",
                                               self.role, topic="calendario:sin-responder", timed=True, about=f"{key}:sin",
                                               # Vale mientras no contesten ni se mueva el horario.
                                               proposal=invitation(title, when, waiting, [[uid(self.id, f"{key}:sin", ""), quiet],
                                                                                          [uid(self.id, key, ""), f"{title}, {when}"]])))
            # Una reunión es con alguien: tiene invitados o enlace. Un bloque propio en la agenda no se prepara.
            people = [title, *(clean(g["name"], 40) for g in e["invitados"] if g.get("name"))]
            meeting = not e["dia_completo"] and bool(e["invitados"] or e.get("enlace"))
            if not e["dia_completo"] and timedelta(0) < left <= self.SOON:
                poll.items.append(Item(f"{key}:pronto:{e['desde']}", f"{title} empieza a las {_clock(start)}", self.role,
                                       level=URGENT, topic="calendario:por-empezar", timed=True, people=people if meeting else []))
            elif meeting and self.SOON < left <= self.PREPARE:
                # La bandeja le suma en qué quedaron; si no hay nada anotado, queda sólo en el registro.
                poll.items.append(Item(f"{key}:antes:{e['desde']}", f"Para {title}, {when}", self.role, topic="calendario:preparacion",
                                       timed=True, people=people))
            end = parse_at(e.get("hasta")) if meeting else None
            if end and self.AFTER[0] <= now - end <= self.AFTER[1]:
                poll.items.append(Item(f"{key}:despues:{e['desde']}", f"Terminó {title}", self.role, topic="calendario:despues", timed=True,
                                       people=people, origin=f"reunión {title} del {start.astimezone(ART):%d/%m}"))
        for key, old in (memo.get("events") or {}).items():
            start = parse_at(old["d"])
            # Un evento que ya pasó sale solo de la lista; uno futuro que falta, lo borraron.
            if key not in seen and start and start > now and start < now + timedelta(days=self.DAYS - 1):
                poll.items.append(Item(key, f"Se canceló: {old['t']} ({_day(start)}{'' if old.get('all') else ' a las ' + _clock(start)})", self.role, state="cancelado", topic="calendario:eventos"))
        poll.memo = {"events": seen}
        return poll


class Gestion(Adapter):
    """Un cobro vencido no se le avisa a Bruno, sea de quien sea: el recordatorio le sale solo al cliente (decisión del 23/12/2026).
    Tampoco va a «falta» ni al resumen. Si pregunta, el conector ``gestion`` lo sigue mostrando."""
    id, every, role = "gestion", 30 * MIN, "tesorero"

    def query(self, now, memo):
        return {"dias": "10", "atras": "120"}

    def items(self, data, now, memo):
        poll, today = Poll(), now.astimezone(ART).date()
        for r in data["por_vencer"]:
            key = f"{r['cliente']}|{r['concepto']}|{r['vence']}"
            due = datetime.fromisoformat(r["vence"]).replace(tzinfo=ART)
            who, days = clean(r["cliente"], 40), (due.date() - today).days
            title = f"{_day(due).capitalize()} vence {r['importe']} de {who}"
            if days <= 2:
                poll.open.append(Open(key, title, self.role, COMING, r["vence"]))
            if days <= 1:
                poll.items.append(Item(key, title, self.role, state="por-vencer", about=key, topic=f"gestion:{plain(who)}", timed=True))
        for r in data.get("previstos_pasados_sin_emitir") or []:
            poll.open.append(Open(f"{r['cliente']}|{r['concepto']}|{r['vence']}", f"Falta emitir {r['importe']} a {clean(r['cliente'], 40)}", self.role))
        return poll


class MercadoPago(Adapter):
    """Lo que entra se cuenta; las compras de Bruno quedan sólo en el registro, sin importe."""

    id, every, role = "mercadopago", 5 * MIN, "tesorero"

    def query(self, now, memo):
        return {"ver": "todo", "dias": _days(now, memo, 2, 60), "limite": "300"}
    def items(self, data, now, memo):
        poll = Poll()
        for m in data["movimientos"]:
            base = dict(key=m["id"], role=self.role, state=m["estado"] + (m.get("devuelto") or ""), at=m["cambio"])
            back = m["estado"] in {"devuelto", "contracargo", "en reclamo"} or m.get("devuelto")
            if m["sentido"] == "salió":
                poll.items.append(Item(title="Un pago o compra tuya en Mercado Pago" + (f", {m['estado']}" if m["estado"] != "acreditado" else ""),
                                       level=NORMAL if back else LOG, topic="mercadopago:gastos", **base))
                continue
            origin = {"cobro": "Entró un cobro", "transferencia": "Entró una transferencia", "ingreso a la cuenta": "Entró plata a la cuenta",
                      "suscripción": "Entró una suscripción"}.get(m["tipo"], "Entró plata")
            if back:
                title, level = f"Mercado Pago: un cobro de {m['importe']} quedó {m['estado'] if m['estado'] != 'acreditado' else 'devuelto en parte'}", URGENT
            elif m["estado"] == "acreditado":
                title, level = f"{origin} de {m['importe']} por Mercado Pago", NORMAL
            else:
                title, level = f"Mercado Pago: un cobro de {m['importe']} está {m['estado']}", LOG
            poll.items.append(Item(title=title, level=level, topic="mercadopago:ingresos", detail=clean(m.get("concepto"), 80), **base))
        return poll


class Whop(Adapter):
    id, every, role = "whop", 30 * MIN, "tesorero"

    def items(self, data, now, memo):
        return Poll([Item(p["id"], f"Tarjeta (Whop): {p['importe']} {p['estado']}", self.role, state=p["estado"], at=p["hora"],
                          level=URGENT if p["estado"] == "devuelto" else NORMAL if p["estado"] in {"cobrado", "sin pagar"} else LOG,
                          topic="whop:cobros") for p in data["cobros"]])


class PayPal(Adapter):
    id, every, role = "paypal", HOUR, "tesorero"

    def items(self, data, now, memo):
        poll = Poll()
        for d in data["reclamos"]:
            due = parse_at(d.get("responder_antes_de"))
            closed = str(d["estado"]).upper() in {"RESOLVED", "CLOSED"}
            poll.items.append(Item(f"r{d['id']}", f"Reclamo de PayPal por {d['importe']}" + (", cerrado" if closed else ""), self.role,
                                   state=str(d["estado"]), level=NORMAL if closed else URGENT, topic="paypal:reclamos", at=d["hora"], about=f"r{d['id']}"))
            if not closed:
                poll.open.append(Open(f"r{d['id']}", f"Reclamo de PayPal por {d['importe']}" + (f", responder antes del {due.astimezone(ART):%d/%m}" if due else ""), self.role))
        if data["movimientos"] is None:
            poll.partial.append("PayPal no deja leer los movimientos: falta activar Transaction Search.")
        for m in data["movimientos"] or []:
            poll.items.append(Item(m["id"], f"PayPal: {m['sentido']} {m['importe']}, {m['estado']}", self.role, state=str(m["estado"]),
                                   level=NORMAL if m["sentido"] == "entró" else LOG, topic="paypal:movimientos", at=m["hora"]))
        return poll


class Apps(Adapter):
    id, every, role = "apps", 5 * MIN, "ingeniera"

    def items(self, data, now, memo):
        poll = Poll()
        for a in data["alertas_abiertas"]:
            # Que algo esté lento queda registrado; se avisa lo que falla.
            what = f"{a['servicio']}|{_same(a['que'])}"
            prod = a["ambiente"] == "prod" and (a["gravedad"] == "crítica" or "lento" not in a["que"])
            title = f"{clean(a['app'], 40)}{'' if a['ambiente'] == 'prod' else ' (' + str(a['ambiente'] or 'sin ambiente') + ')'}: {clean(a['que'], 110)}"
            poll.items.append(Item(f"{what}|{a['desde']}", title, self.role, at=a["desde"], topic=f"apps:{a['app']}", about=what, app=str(a["app"] or ""),
                                   level=LOG if not prod else URGENT if a["gravedad"] == "crítica" and "lento" not in a["que"] else NORMAL))
            if prod:
                poll.open.append(Open(what, title, self.role, app=str(a["app"] or "")))
        return poll


class GitHub(Adapter):
    id, every, role = "github", 30 * MIN, "ingeniera"
    # Estas listas cortadas no dicen nada de las comprobaciones: en un repo movido son lo normal y no vuelven incompleta la lectura.
    _BUSY = re.compile(r"mas de \d+ movimientos|pr abiertos: se muestran")

    def poll(self, read, now, memo):
        poll = super().poll(read, now, memo)
        poll.partial = [w for w in poll.partial if not self._BUSY.search(plain(w))]
        return poll

    def query(self, now, memo):
        return {"dias": _days(now, memo, 4, 14)}

    def items(self, data, now, memo):
        poll = Poll()
        for repo in data["repos"]:
            red: set[tuple] = set()
            for f in sorted(repo.get("fallas") or [], key=lambda f: str(f.get("hora"))):
                if f.get("no_arranco"):
                    continue  # GitHub no llegó a probar nada: no dice que el código esté roto, y tampoco que ande.
                branch = str(f.get("rama") or "")
                step = f", en el paso «{clean(f['paso'], 60)}»" if f.get("paso") else ""
                main = branch in {"main", "master"}
                # Lo que ya venía fallando esta semana no es noticia en cada cambio: queda en «falta».
                # Si después anduvo ya no falta nada, y volver a romperse sí es noticia.
                fixed = bool(f.get("despues_anduvo"))
                run, what = (f.get("tarea"), branch, fixed), f"{repo['repo']}|{branch}|{f.get('tarea')}"
                old = run in red
                red.add(run)
                if old and main and not fixed and not any(o.key == what for o in poll.open):
                    poll.open.append(Open(what, f"Sigue fallando una comprobación automática en {repo['repo']}, rama {clean(branch, 40)}{step}", self.role, app=str(repo["repo"])))
                key = str(f.get("enlace") or f"{repo['repo']}|{branch}|{f.get('hora')}")
                poll.items.append(Item(key, f"Falló una comprobación automática en {repo['repo']}, rama {clean(branch, 40)}{step}", self.role, app=str(repo["repo"]),
                                       level=NORMAL if main and not old else LOG, about=what, thread=f"{repo['repo']}|{branch}", topic=f"github:{repo['repo']}", at=f.get("hora")))
        for p in data.get("pr_abiertos") or []:
            poll.items.append(Item(f"pr:{p.get('repo')}:{p.get('numero')}", f"Cambio para revisar en {p.get('repo')}: {clean(p.get('titulo'), 80)}",
                                   self.role, level=LOG, topic=f"github:{p.get('repo')}", app=str(p.get("repo") or "")))
        return poll


class Cloudflare(Adapter):
    id, every, role = "cloudflare", 30 * MIN, "ingeniera"

    def query(self, now, memo):
        return {"dias": _days(now, memo, 2, 14)}

    def items(self, data, now, memo):
        # Las publicaciones las hacemos nosotros: quedan en el registro para poder preguntar.
        return Poll([Item(p["servicio"], f"Se publicó {p['servicio']}", self.role, state=str(p["ultima"].get("hora")), level=LOG,
                          topic="cloudflare:publicaciones", app=str(p["servicio"]), at=p["ultima"].get("hora")) for p in data["publicaron"]])


class Services(Adapter):
    """El Vigía ya avisa lo que falla: acá no se repite, se suma al resumen."""

    id, every, role = "servicios", 5 * MIN, "ingeniera"

    def items(self, data, now, memo):
        poll = Poll()
        for m in data["equipos"]:
            if m["estado"].startswith("apagada"):
                poll.items.append(Item(f"equipo:{m['equipo']}", f"{m['equipo'].capitalize()} está apagada o sin conexión", self.role, topic="servicios:equipos", about=f"equipo:{m['equipo']}",
                                       state=now.astimezone(ART).date().isoformat()))
                poll.open.append(Open(f"equipo:{m['equipo']}", f"{m['equipo'].capitalize()} está apagada o sin conexión", self.role))
        for p in data["problemas"]:
            what = clean(p["que"], 110)
            title = what if plain(p["equipo"]) in plain(what) else f"{p['equipo'].capitalize()}: {what}"
            poll.items.append(Item(f"{p['equipo']}|{_same(p['que'])}|{p['desde']}", title, self.role, level=LOG, topic="servicios:problemas", at=p["desde"]))
            poll.open.append(Open(f"{p['equipo']}|{_same(p['que'])}", title, self.role))
        return poll


class ClaudeUsage(Adapter):
    id, every, role = "claude", 10 * MIN, "ingeniera"

    def items(self, data, now, memo):
        poll = Poll()
        for limit in data["limites"]:
            used = limit["usado_porcentaje"] or 0
            step = 95 if used >= 95 else 80 if used >= 80 else 0
            if step:
                poll.items.append(Item(f"{limit['que']}|{str(limit['se_reinicia'])[:13]}", f"Claude va por el {used}% de «{clean(limit['que'], 40)}»",
                                       self.role, state=str(step), topic="claude:consumo", timed=True))
        return poll


class Drive(Adapter):
    """Es la cuenta personal de Bruno: sólo nombre y fecha de lo que es de reuniones o de Nienfos. No abre nada."""

    id, every = "drive", 30 * MIN
    WORK = re.compile(r"\b(nienfos|reunion|reuniones|relevamiento|minuta|transcripcion|presupuesto|contrato)\b")

    def query(self, now, memo):
        return {"dias": _days(now, memo, 2, 30)}
    def items(self, data, now, memo):
        return Poll([Item(f["id"], f"En Drive se {'agregó' if f.get('nuevo') else 'cambió'} «{clean(f['nombre'], 70)}»", self.role,
                          state=str(f["modificado"]) if f.get("nuevo") else str(f["modificado"])[:10], level=NORMAL if f.get("nuevo") else LOG,
                          topic="drive:archivos", at=f["modificado"])
                     for f in data["archivos"] if f["tipo"] != "carpeta" and self.WORK.search(plain(f["nombre"]))])


class Stores(Adapter):
    id, every, role = "tiendas", 6 * HOUR, "ingeniera"

    def items(self, data, now, memo):
        poll = Poll()
        rows = [("Apple", "apple.revision", a["app"], v["version"], v["estado"]) for a in data.get("apple") or [] for v in a["versiones"]]
        rows += [("Google Play", "google.revision", a["app"], r.get("nombre") or r.get("version"), r["estado"])
                 for a in data.get("google") or [] for r in a.get("lanzamientos") or []]
        for store, fact, app, version, state in rows:
            bad, good = "RECHAZADA" in state, state.startswith(("aprobada", "publicada"))
            poll.items.append(Item(f"{store}|{app}|{version}", f"{store}: {clean(app, 40)} {clean(str(version), 20)} está {state.lower()}", self.role,
                                   state=state, level=URGENT if bad else NORMAL if good or "falta" in state else LOG, topic=f"tiendas:{app}", about=f"{store}|{app}|{version}",
                                   fact=fact if good else None, verified=good, app=str(app)))
            if bad or "falta" in state:
                poll.open.append(Open(f"{store}|{app}|{version}", f"{store}: {clean(app, 40)}, {state.lower()}", self.role, app=str(app)))
        return poll


class Meta(Adapter):
    id, every, role = "meta", HOUR, "vendedora"

    def poll(self, read, now, memo):
        poll, failures = Poll(), []
        for what, build in (("numero", self._number), ("instagram", self._instagram)):
            try:
                poll.items += build(read({"ver": what}).data)
            except ConnectorError as exc:
                failures.append(exc)
                poll.partial.append(f"{'WhatsApp' if what == 'numero' else 'Instagram'}: {exc.reason}")
        if len(failures) == 2:
            raise failures[0]
        return poll

    def _number(self, data: dict) -> list[Item]:
        names = {"APPROVED": "aprobada", "REJECTED": "rechazada", "PAUSED": "pausada", "DISABLED": "desactivada", "PENDING": "en revisión"}
        out = [Item(f"plantilla:{t['nombre']}", f"Meta: la plantilla «{clean(t['nombre'], 40).replace('_', ' ')}» está {names.get(t['estado'], t['estado'].lower())}",
                    "ingeniera", state=t["estado"], topic="meta:plantillas",
                    level=NORMAL if t["estado"] == "APPROVED" else LOG if t["estado"] == "PENDING" else URGENT,
                    fact="meta.plantilla" if t["estado"] == "APPROVED" else None, verified=t["estado"] == "APPROVED") for t in data["plantillas"]]
        for n in data["numeros"]:
            bad = not n["conectado"] or n["calidad"] in {"media", "mala"}
            out.append(Item(f"numero:{str(n['numero'])[-4:]}", f"El WhatsApp «{clean(n['nombre'], 30)}» está {'conectado' if n['conectado'] else 'desconectado'}, calidad {n['calidad']}",
                            "ingeniera", state=f"{n['conectado']}|{n['calidad']}", level=URGENT if bad else LOG, topic="meta:numero", app=str(n["nombre"] or "")))
        return out

    def _instagram(self, data: dict) -> list[Item]:
        return [Item(f"ig:{p['enlace']}", f"Comentario nuevo en Instagram, en «{clean(p['texto'], 50)}»", self.role, state=str(p["comentarios"] or 0),
                     level=NORMAL if p["comentarios"] else LOG, topic="meta:instagram") for p in data["ultimas"]]


# Así rotula el servicio lo que WhatsApp entrega sin contenido (los automáticos de una empresa, por ejemplo). Una foto o un
# audio llegan como «[Foto]» o «[Audio]»: ésos los mandó una persona y se avisan.
_UNREADABLE = re.compile(r"\s*\[(?:unsupported|unknown|system)\]\s*", re.I)


class WhatsApp(Adapter):
    id, every, role = "whatsapp", 2 * MIN, "vendedora"
    WAIT = timedelta(hours=4)

    def query(self, now, memo):
        # La primera vez conoce a todos: después, quien aparece por primera vez es un contacto nuevo.
        return {"dias": _days(now, memo, 3, 30) if memo.get("read_at") else "90", "limite": "100"}

    def poll(self, read, now, memo):
        checked: dict[str, list] = {}

        def marked(params: dict[str, str]) -> Reading:
            reading = read(params)
            for c in reading.data["chats"]:
                c["automatico"] = self._automatic(c, read, memo, checked)
            return reading

        poll = super().poll(marked, now, memo)
        poll.memo["revisados"] = checked
        return poll

    @staticmethod
    def _automatic(c: dict, read: Read, memo: dict, checked: dict[str, list]) -> bool:
        """Un número sin nombre que nunca escribió nada legible. La lista trae sólo el último mensaje, así que se mira el chat:
        si alguna vez escribió algo legible, es una persona. Abrirlo queda registrado allá: se mira una vez por mensaje."""
        id, at, known = str(c["id"]), c["ultimo_mensaje"], memo.get("chats")
        if c.get("nombre"):
            return False
        if c["lo_escribio"] == "el contacto":
            if not _UNREADABLE.fullmatch(c["texto"] or ""):
                return False
        elif known is None or id in known:  # Contestado: sólo importa si iba a salir como contacto nuevo.
            return False
        before = (memo.get("revisados") or {}).get(id)
        if not before or before[0] != at:
            wrote = [m["texto"] or "" for m in read({"ver": "chat", "chat": id, "limite": "200"}).data["mensajes"] if m["de"] == "el contacto"]
            before = [at, bool(wrote) and all(_UNREADABLE.fullmatch(text) for text in wrote)]
        checked[id] = before
        return before[1]

    def items(self, data, now, memo):
        known = memo.get("chats")
        # Un automático no cuenta como conocido: si ese número escribe algo legible, es un contacto nuevo.
        poll = Poll(memo={"chats": sorted({*(known or []), *(str(c["id"]) for c in data["chats"] if not c.get("automatico"))})})
        for c in data["chats"]:
            if c.get("automatico"):
                if c["lo_escribio"] == "el contacto":
                    poll.items.append(Item(f"{c['id']}|{c['ultimo_mensaje']}", "Un número sin nombre mandó un mensaje automático sin contenido por WhatsApp",
                                           self.role, at=c["ultimo_mensaje"], thread=c["id"], topic="whatsapp:automaticos", level=LOG))
                continue
            who = clean(c.get("nombre") or "Un número sin nombre", 40)
            new, wrote = known is not None and str(c["id"]) not in known, c["lo_escribio"] == "el contacto"
            # Si además espera respuesta, va una sola línea.
            poll.items.append(Item(f"nuevo:{c['id']}", f"Contacto nuevo por WhatsApp: {who}", self.role, at=c["ultimo_mensaje"], topic="whatsapp:nuevos",
                                   level=LOG if wrote else NORMAL))
            if not wrote:
                continue
            person = c["atiende"] != "el asistente"
            poll.items.append(Item(f"{c['id']}|{c['ultimo_mensaje']}", f"{who}{' (contacto nuevo)' if new else ''} escribió al WhatsApp de Nienfos", self.role, at=c["ultimo_mensaje"],
                                   thread=c["id"], raw=f"{who}: {c['texto']}", topic="whatsapp:chats", person=who, origin=f"WhatsApp de {who}",
                                   proposal=meeting_proposal(c["texto"] or "", who, parse_at(c["ultimo_mensaje"])),
                                   level=NORMAL if new or person or talks_about_meeting(c["texto"] or "") else LOG))
            if person and _ago(c["ultimo_mensaje"], now) >= self.WAIT:
                poll.open.append(Open(c["id"], f"{who} espera respuesta por WhatsApp desde {_day(parse_at(c['ultimo_mensaje']))}", self.role))
                poll.items.append(Item(f"{c['id']}|{c['ultimo_mensaje']}|sin", f"{who} sigue sin respuesta por WhatsApp", self.role, topic="whatsapp:sin-responder", about=c["id"]))
        return poll


_PROMISE = re.compile(
    r"\b(?:te|les|le|se) (?:lo |la |los |las )?(?:mando|paso|envio|confirmo|aviso|llamo|escribo|cuento|digo|muestro|comparto|tengo|preparo|armo)\b|"
    r"\b(?:voy|vamos) a (?:mandar|pasar|enviar|revisar|ver|armar|preparar|subir|arreglar|hacer|llamar|cotizar|presupuestar|terminar|dejar)\w*|"
    r"\b(?:quedo|quedamos) en\b|\bme comprometo\b|\blo (?:reviso|veo|arreglo|termino|subo|resuelvo|dejo listo)\b|"
    r"\b(?:manana|el lunes|el martes|el miercoles|el jueves|el viernes|esta semana|la semana que viene) (?:te|les|lo|la|queda|esta|va)\b")


def _bruno(m: dict) -> bool:
    """Lo escribió él. Un tercero que se llama igual no está marcado como del equipo."""
    return bool(m["equipo"]) and plain(m["equipo"] if isinstance(m["equipo"], str) else m["de"] or "").startswith("bruno")


class Groups(Adapter):
    id, every = "grupos", 2 * MIN
    WAIT = timedelta(hours=4)

    def query(self, now, memo):
        last = parse_at(memo.get("read_at")) or now
        return {"horas": str(min(336, max(24, int((now - last).total_seconds() // 3600) + 24))), "limite": "300"}

    def items(self, data, now, memo):
        poll, last = Poll(), {}
        for m in sorted(data["mensajes"], key=lambda m: m["hora"] or ""):
            group, who = clean(m["grupo"], 40), clean(m["de"], 30)
            mine = _bruno(m)
            last[m["grupo_id"]] = m
            text = m["texto"] or ""
            what = "" if text and m["tipo"] == "texto" else f" (mandó {'un audio' if m['tipo'] == 'audio' else 'una ' + m['tipo'] if m['tipo'] == 'foto' else 'un ' + str(m['tipo'])})"
            poll.items.append(Item(
                m["id"], f"{who} escribió en el grupo {group}{what}", self.role, level=LOG if mine else NORMAL, at=m["hora"],
                thread=str(m["grupo_id"]), topic=f"grupos:{plain(group)}", person=group, origin=f"grupo {group}",
                # Lo de Bruno no se resume, salvo cuando promete algo: eso hay que seguirlo.
                raw="" if not text or (mine and not _PROMISE.search(plain(text))) else f"{who}{' (de Nienfos)' if m['equipo'] else ''} en {group}: {text}",
                proposal=self._meeting(m, group, who, text)))
        for m in last.values():
            if m["equipo"] or _ago(m["hora"], now) < self.WAIT:
                continue
            group, who = clean(m["grupo"], 40), clean(m["de"], 30)
            poll.open.append(Open(str(m["grupo_id"]), f"{who} escribió en {group} y nadie respondió", self.role))
            poll.items.append(Item(f"{m['id']}|sin", f"Nadie respondió todavía a {who} en el grupo {group}", self.role, topic=f"grupos:{plain(group)}", about=str(m["grupo_id"])))
        return poll


    @staticmethod
    def _meeting(m: dict, group: str, who: str, text: str) -> dict | None:
        """Lo que afirma alguien del equipo se puede agendar; una pregunta o lo que pide otro, se consulta."""
        team = bool(m["equipo"])
        proposal = meeting_proposal(text, group if team else f"{who} ({group})", parse_at(m["hora"]))
        if proposal and team:
            proposal["team"] = "?" not in text and proposal["start"] is not None
            if not proposal["team"] and _bruno(m):
                return None  # Bruno preguntó él mismo: no hace falta consultarle.
        return proposal


class Meetings(Adapter):
    """Cada grabación ya abre su chat y avisa: acá sólo interesa la que no encontró proyecto o falló."""

    id, every = "reuniones", 10 * MIN

    def items(self, data, now, memo):
        poll = Poll()
        for d in data["entregas"]:
            stuck = d["error"] or d["estado"] in {"unmatched_project", "failed", "error"}
            poll.items.append(Item(d["id"], "Una grabación de reunión quedó sin procesar" if stuck else
                                   f"Se procesó una grabación de {clean(d['proyecto'] or 'una reunión', 40)}", self.role,
                                   state=d["estado"], level=NORMAL if stuck else LOG, topic="reuniones:grabaciones"))
        return poll


class MeetingNotes(Adapter):
    """De cada reunión grabada salen los compromisos: lo acordado y los próximos pasos, con sus participantes."""

    id, every, role = "relevamientos", 15 * MIN, "vendedora"

    def query(self, now, memo):
        return {"dias": _days(now, memo, 3, 60), "limite": "10"}

    def items(self, data, now, memo):
        poll = Poll()
        for r in data["reuniones"]:
            title = clean(re.sub(r"^resumen\s*[—:-]+\s*", "", r.get("titulo") or "", flags=re.I) or f"Reunión de {r['proyecto']}", 70)
            text = "\n\n".join(f"{name}:\n{r[key]}" for key, name in (("participantes", "Participantes"), ("proximos", "Próximos pasos"),
                                                                    ("acuerdos", "Acuerdos")) if r.get(key))  # Lo que no se puede cortar, primero.
            poll.items.append(Item(r["id"], f"Resumen listo: {title}", self.role, level=LOG, at=r.get("hora"), topic="reuniones:resumenes",
                                   raw=text, long=True, person=str(r["proyecto"] or ""), origin=title))
        return poll


class HouseBills(Adapter):
    """El robot de la Lenovo ya decidió qué hay que decir y con qué clave: acá no se vuelve a pensar."""

    id, every, role = "servicioscasa", 15 * MIN, "tesorero"

    def items(self, data, now, memo):
        # ``base``: lo que ya estaba cuando se encendió (una factura vieja) no es novedad. Un vencimiento sí, aunque sea la primera pasada.
        return Poll([Item(n["clave"], n["titulo"], self.role, level=URGENT if n["nivel"] == "urgente" else NORMAL, detail=n["detalle"],
                          topic="servicioscasa:" + n["clave"].split("|")[0], at=n["fecha"], timed=not n.get("base"), copy=n.get("copiar") or "") for n in data["vigentes"]])


class Domains(Adapter):
    id, every, role = "dominios", 24 * HOUR, "ingeniera"

    def items(self, data, now, memo):
        poll = Poll()
        for d in data["dominios"]:
            due = parse_at(d["vence"])
            if due is None:
                continue
            days = (due - now).days
            step = next((s for s in (0, 7, 30) if days <= s), None)
            if step is not None:
                title = f"El dominio {d['dominio']} " + (f"vence en {days} días" if days > 0 else "venció")
                poll.items.append(Item(d["dominio"], title, self.role, state=f"{due.date()}|{step}", level=URGENT if step <= 7 else NORMAL,
                                       topic="dominios:vencimientos", timed=True, about=d["dominio"], app=d["dominio"]))
                poll.open.append(Open(d["dominio"], title, self.role, due=d["vence"], app=d["dominio"]))
        return poll


class ElevenLabs(Adapter):
    id, every, role = "elevenlabs", 6 * HOUR, "ingeniera"

    def items(self, data, now, memo):
        used = data["porcentaje"] or 0
        step = 95 if used >= 95 else 80 if used >= 80 else 0
        return Poll([Item(f"consumo:{str(data['se_renueva'])[:10]}", f"ElevenLabs va por el {used}% del plan", self.role, state=str(step),
                          topic="elevenlabs:consumo", timed=True)] if step else [])


class Expo(Adapter):
    id, every, role = "expo", HOUR, "ingeniera"

    def items(self, data, now, memo):
        return Poll([Item(b["id"], f"Compilación de {clean(b['app'], 40)} para {b['plataforma']}: {b['estado']}", self.role, state=b["estado"], at=b["hora"],
                          level=NORMAL if b["estado"] == "falló" else LOG, topic="expo:compilaciones", app=str(b["app"] or "")) for b in data["compilaciones"]])


# -- esperan permiso: se encienden solas al configurar su conector ---------------------------------------

class SearchConsole(Adapter):
    id, every, role = "searchconsole", 12 * HOUR, "ingeniera"

    def items(self, data, now, memo):
        # Un sitio sin verificar no se puede leer: no es «sin errores».
        return Poll([Item(s["sitio"], f"Google encontró {s['errores']} errores en el mapa de {clean(s['sitio'].split('//')[-1].strip('/'), 60)}"
                          if s["errores"] else "Un sitio sin errores en Google", self.role, state=str(s["errores"]),
                          level=NORMAL if s["errores"] else LOG, topic="searchconsole:errores", app=s["sitio"].split(":", 1)[-1]) for s in data["sitios"] if s["verificado"]])


class GoogleCloud(Adapter):
    """Un proyecto que se borra, una facturación que se prende y avisos al teléfono que Google rechaza.

    Un teléfono dado de baja es normal y no cuenta como falla. Un dato que no se pudo leer no es un cambio: no genera nada.
    """

    id, every, role = "googlecloud", 12 * HOUR, "ingeniera"
    FAILURES, SHARE = 10, 0.05

    def items(self, data, now, memo):
        poll = Poll()
        for p in data["proyectos"]:
            name = clean(p["nombre"] or p["id"], 40)
            poll.items.append(Item(p["id"], f"Google Cloud: el proyecto {name} está {p['estado']}", self.role, state=str(p["estado"]),
                                   level=LOG if p["estado"] == "activo" else URGENT, topic="googlecloud:proyectos"))
            billing, pushes = p.get("facturacion_activa"), p.get("avisos")
            if billing is not None:
                poll.items.append(Item(f"{p['id']}:facturacion", f"Google Cloud: {name} " + ("tiene la facturación activa: puede cobrar" if billing else "está sin facturación"),
                                       self.role, state=str(billing), level=NORMAL if billing else LOG, topic="googlecloud:facturacion"))
            if pushes is not None:
                bad = pushes["fallas"] >= self.FAILURES and pushes["fallas"] >= pushes["pedidos"] * self.SHARE
                poll.items.append(Item(f"{p['id']}:avisos", f"Fallan avisos al teléfono en {name}: {pushes['fallas']} de {pushes['pedidos']} en {data['dias']} días" if bad
                                       else f"Los avisos al teléfono de {name} salen bien", self.role, state="mal" if bad else "bien",
                                       level=NORMAL if bad else LOG, topic="googlecloud:avisos"))
        return poll


class ZeptoMail(Adapter):
    id, every, role = "zeptomail", HOUR, "ingeniera"

    def items(self, data, now, memo):
        poll = Poll([Item(b["id"], f"Rebotó un correo de {clean(b['app'] or 'una app', 40)}", self.role, at=b["hora"], thread=f"rebotes:{b['app']}",
                          level=LOG if b["tipo"] == "rebote pasajero" else NORMAL, topic="zeptomail:rebotes", app=str(b["app"] or "")) for b in data["rebotes"]])
        credit = data["credito"]
        if credit is None:
            poll.partial.append("No sé cuánto crédito queda en ZeptoMail.")
        else:
            low = credit["poco"]
            poll.items.append(Item("credito", f"Queda poco crédito para los correos de las apps: unos {credit['quedan_aprox']} envíos" if low
                                   else "ZeptoMail tiene crédito", self.role, state="poco" if low else "bien", level=URGENT if low else LOG, topic="zeptomail:credito"))
            if low:
                poll.open.append(Open("credito", "Queda poco crédito en ZeptoMail", self.role))
        return poll


class Expenses(Adapter):
    """Un aviso por resumen nuevo. No nombra comercios: el detalle lo cuenta el Tesorero cuando Bruno pregunta."""

    id, every, role = "gastos", 12 * HOUR, "tesorero"

    def items(self, data, now, memo):
        n = len(data["dudosos"])
        return Poll([Item(s["mes"], f"Llegó el resumen de la tarjeta: Nienfos gastó {s['nienfos']}" + (f"; {n} gastos para que digas «Nienfos» o «mío»" if n else "")
                          + ("" if s["cierra"] else ". El total no cierra"), self.role, topic="gastos:resumen") for s in data["resumenes"]])


class Anthropic(Adapter):
    id, every, role = "anthropic", 6 * HOUR, "tesorero"

    def items(self, data, now, memo):
        poll, days = Poll(), data["por_dia"]
        for before, day in zip([None, *days], days):
            usual = [d["usd"] for d in days if d["fecha"] < day["fecha"]]
            jump = bool(usual) and day["usd"] >= 5 and day["usd"] >= 2 * (sum(usual) / len(usual))
            poll.items.append(Item(day["fecha"], f"La API de Anthropic gastó USD {day['usd']:.2f} el {day['fecha'][8:]}/{day['fecha'][5:7]}", self.role,
                                   state="salto" if jump else "1", level=NORMAL if jump else LOG, topic="anthropic:gasto"))
        return poll


class MercadoLibre(Adapter):
    id, every, role = "mercadolibre", 10 * MIN, "vendedora"

    def items(self, data, now, memo):
        poll = Poll([Item(f"v{o['id']}", f"Mercado Libre: venta de {o['importe']}, {o['estado']}", self.role, state=str(o["estado"]), at=o["hora"],
                          topic="mercadolibre:ventas") for o in data["ventas"]])
        for q in data["preguntas"]:
            poll.items.append(Item(f"q{q['id']}", "Una pregunta nueva en Mercado Libre", self.role, at=q["hora"], raw=q["texto"], topic="mercadolibre:preguntas", about=f"q{q['id']}"))
            poll.open.append(Open(f"q{q['id']}", "Una pregunta sin responder en Mercado Libre", self.role))
        return poll


class Facebook(Adapter):
    id, every, role = "facebook", 15 * MIN, "vendedora"

    def items(self, data, now, memo):
        poll = Poll([Item(f"c{c['id']}", f"{clean(c['de'] or 'Alguien', 40)} comentó en la página de Facebook", self.role, at=c["hora"], raw=c["texto"],
                          topic="facebook:comentarios") for c in data["comentarios"]])
        for m in data["mensajes"]:
            who = clean(m["de"] or "Alguien", 40)
            poll.items.append(Item(f"m{m['id']}|{m['hora']}", f"{who} escribió por Facebook", self.role, at=m["hora"], thread=m["id"],
                                   raw=m["texto"] if m["sin_leer"] else "", level=NORMAL if m["sin_leer"] else LOG, topic="facebook:mensajes",
                                   proposal=meeting_proposal(m["texto"], who, parse_at(m["hora"])) if m["sin_leer"] else None))
        return poll


class Web(Adapter):
    id, every, role = "web", 5 * MIN, "vendedora"

    def items(self, data, now, memo):
        return Poll([Item(c["id"], f"{clean(c['de'] or 'Alguien', 40)} consultó por nienfos.com", self.role, at=c["hora"], raw=c["texto"], topic="web:consultas",
                          proposal=meeting_proposal(c["texto"], clean(c["de"] or "una consulta web", 40), parse_at(c["hora"])))
                     for c in data["consultas"]])


class Banks(Adapter):
    id, every, role = "bancos", HOUR, "tesorero"

    def items(self, data, now, memo):
        return Poll([Item(m["id"], f"Banco {clean(m['banco'], 20)}: {m['sentido']} {m['importe']}", self.role, detail=clean(m["concepto"], 80),
                          level=NORMAL if m["sentido"] == "entró" else LOG, topic="bancos:movimientos") for m in data["movimientos"]])


ADAPTERS: tuple[type[Adapter], ...] = (
    Bridge, Mail, Calendar, Gestion, MercadoPago, Whop, PayPal, Apps, GitHub, Cloudflare, Services, ClaudeUsage, Drive, Stores, Meta,
    WhatsApp, Groups, Meetings, MeetingNotes, HouseBills, Domains, ElevenLabs, Expo, SearchConsole, GoogleCloud, ZeptoMail, Expenses, Anthropic, MercadoLibre, Facebook, Web, Banks)

# Conectores que no pueden traer novedades, con el motivo.
NO_NEWS: dict[str, str] = {}
