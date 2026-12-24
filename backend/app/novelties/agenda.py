"""«Nienfos pendientes»: los compromisos con fecha, a la vista en un calendario aparte de Google.

La memoria es la fuente y el calendario es la vista. En cada vuelta se lee lo que hay en Google, se compara con la memoria y se
corrige la diferencia: no hay cola ni lista propia, así que un corte se recupera solo y repetir una vuelta no duplica nada. El
identificador de cada evento sale del compromiso.

- El permiso (`calendar.app.created`) sólo llega a los calendarios que crea este programa: el de siempre no lo puede ni leer.
- Acá sólo se tocan los eventos con la marca propia; lo que Bruno agregue a mano en este calendario queda como está.
- Sin invitados y sin recordatorios de Google: avisar es cosa del Equipo, una sola vez.
- Lo que es del mismo día y nombra a la misma persona o cliente va en un solo evento, con cada cosa adentro.

Guía en docs/calendario-pendientes.md.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable

from backend.app.application.services.role_connectors import ConnectorError, read_access
from backend.app.novelties.detector import utcnow
from backend.app.novelties.memory import DONE, GENERIC, OPEN, ROLES, anonymous, is_team
from backend.app.novelties.model import MISSING, iso, plain

log = logging.getLogger("novedades")
NAME = "Nienfos pendientes"
ACCESS = "~/.private/nienfos-conectores/calendario-pendientes.json"
API = "https://www.googleapis.com/calendar/v3"
COLOR, GREY = "#F4511E", "8"  # Naranja para el calendario; gris para lo cumplido.
MARK = ("equipo", "pendientes")
PREFIX = "np"  # Los identificadores de Google admiten 0-9 y a-v: «np» + el del compromiso.
RECHECK = timedelta(minutes=30)  # Sin cambios en la memoria, cada cuánto se mira que Google siga igual.
WAITS = tuple(timedelta(minutes=m) for m in (1, 2, 5, 15, 30))
TELL_AFTER = timedelta(hours=6)  # Un corte corto no se cuenta.
FOOTER = "Lo escribe solo el Equipo de Nienfos. Para cambiarlo o darlo por hecho, decíselo al Equipo: lo que edites acá se vuelve a escribir."

RULES = (
    "Los compromisos con fecha se ven solos en el calendario «Nienfos pendientes» del Google Calendar de Bruno: se corren, se marcan con ✓ o se "
    "sacan cuando cambia la memoria. No los agendes aparte. Lo que no tiene fecha no aparece: si Bruno quiere verlo ahí, preguntale para cuándo. "
    "Si dice que no lo ve al día: curl -s {url}/voice/commitments/calendario"
)

Call = Callable[[str, str, dict, "dict | bytes | None"], tuple[int, dict]]


def http(method: str, url: str, headers: dict, body: dict | bytes | None) -> tuple[int, dict]:
    """Estado y respuesta. 0 si no hubo respuesta: no se sabe si llegó a hacerse."""
    data = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"User-Agent": "nienfos-bridge", **headers}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            raw = answer.read()
            return answer.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        try:
            value = json.load(exc)
        except (OSError, ValueError):
            value = {}
        return exc.code, value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return 0, {}


# -- qué se tiene que ver ----------------------------------------------------------------

def _named(text: str, names: dict[str, str]) -> set[str]:
    """Personas o clientes nombrados en el texto. Sólo cuentan las palabras con mayúscula: «SEA» no es «que sea»."""
    said = {plain(w) for w in re.findall(r"\w+", text) if w[0].isupper()}
    return {key for key in names if set(key.split()) <= said}


def known_names(memory, clients: dict) -> dict[str, str]:
    """Nombre normalizado → como se escribe. Nada del equipo ni palabras que están en todos lados."""
    said = [p["name"] for p in memory.people(limit=500)] + [c["who"] if not c["mine"] else c["to_whom"] for c in [*memory.commitments(), *memory.dated()]]
    for name, aliases in clients.items():
        said += [name, *(a.title() for a in aliases if isinstance(a, str))] if isinstance(aliases, list) else [name]
    out: dict[str, str] = {}
    for name in said:
        key = " ".join(re.findall(r"\w+", plain(name)))
        if key and not key.isdigit() and not is_team(name) and not anonymous(name) and not set(key.split()) <= GENERIC:
            out.setdefault(key, name)
    return out


_TOLD = re.compile(r"^avisarle que (?:le )?toca (?=\w+[aei]r)", re.I)  # Bruno mira su calendario: «Pasar el dominio», no «avisarle que toca pasar».
_RUN = re.compile(r"\s*\b(?=\w*\d)[0-9a-f]{10,}\b")  # Los identificadores internos no le dicen nada.


def _short(what: str) -> str:
    """«Retomar Sureste: avisarle…» se ve como «Retomar Sureste». El texto entero va adentro del evento."""
    what = _TOLD.sub("", what)
    what = what[:1].upper() + what[1:]
    head = re.split(r":\s|\s\(", what, maxsplit=1)[0].strip()
    text = head if len(head.split()) >= 2 else what
    return text if len(text) <= 90 else text[:89].rsplit(" ", 1)[0] + "…"


def events(rows: Iterable[dict], names: dict[str, str]) -> dict[str, dict]:
    """Los eventos que tiene que haber, por identificador. Lo que no tiene fecha no entra."""
    groups: list[tuple[list[dict], set[str]]] = []
    for c in sorted((r for r in rows if r["due"] and r["state"] in (OPEN, DONE)), key=lambda r: (r["created"], r["id"])):
        people = _named(f"{c['who']} {c['to_whom']} {c['what']}", names)
        same = [g for g in groups if g[1] & people and (g[0][0]["due"], g[0][0]["mine"]) == (c["due"], c["mine"])]
        merged = ([r for g in same for r in g[0]] + [c], set().union(people, *(g[1] for g in same)))
        groups = [g for g in groups if g not in same] + [merged]
    out = {}
    for items, _people in groups:
        items.sort(key=lambda r: (r["created"], r["id"]))
        out[PREFIX + items[0]["id"]] = _event(items, names)
    return out


def _event(items: list[dict], names: dict[str, str]) -> dict:
    waiting = [c for c in items if c["state"] == OPEN]
    first, more = (waiting or items)[0], len(waiting or items) - 1
    title = _short(first["what"])
    if len(items) > 1:
        shared = Counter(n for c in items for n in _named(f"{c['who']} {c['to_whom']} {c['what']}", names))
        who = names[min(shared, key=lambda n: (-shared[n], n))]
    else:
        # Lo que le debe un rol lleva su nombre; lo que tiene que hacer Bruno, no.
        role = plain(first["who"]) in ROLES and not _TOLD.match(first["what"])
        who = first["who"][:1].upper() + first["who"][1:] if role or not first["mine"] else ""
    if who and plain(who) not in plain(title):
        title = f"{who}: {title}"
    title += f" (y {more} más)" if more else ""
    lines = []
    for c in items:
        by = f"{c['who']} → {c['to_whom']}" if c["to_whom"] else c["who"]
        lines.append("\n".join(filter(None, (("✓ " if c["state"] == DONE else "• ") + c["what"], by, c["step"] and f"Próximo paso: {_RUN.sub('', c['step'])}",
                                             c["origin"] and f"De dónde salió: {c['origin']}"))))
    day = date.fromisoformat(first["due"])
    body = {"summary": title if waiting else f"✓ {title}", "description": "\n\n".join([*lines, FOOTER]),
            "start": {"date": day.isoformat()}, "end": {"date": (day + timedelta(days=1)).isoformat()},
            "transparency": "transparent", "reminders": {"useDefault": False, "overrides": []}, "status": "confirmed"}
    if not waiting:
        body["colorId"] = GREY
    body["extendedProperties"] = {"private": {MARK[0]: MARK[1], "huella": _print(body)}}
    return body


def _print(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]


def _same(there: dict, wanted: dict) -> bool:
    own = (there.get("extendedProperties") or {}).get("private") or {}
    return (own.get("huella") == wanted["extendedProperties"]["private"]["huella"] and there.get("summary") == wanted["summary"]
            and (there.get("start") or {}).get("date") == wanted["start"]["date"])


# -- la vista en Google ------------------------------------------------------------------

class PendingCalendar:
    """Una vuelta (`tick`) deja el calendario igual a la memoria. Nunca escribe en la memoria."""

    def __init__(self, *, memory, state: Path, config: Callable[[], dict], notify: Callable[[dict], object] = lambda _n: None,
                 access: str = ACCESS, call: Call = http, now: Callable[[], datetime] = utcnow) -> None:
        self._memory, self._state_file, self._config, self._notify = memory, state, config, notify
        self._access, self._call, self._now = access, call, now
        self._token: tuple[datetime, str, str] | None = None  # Hasta cuándo, clave y de qué permiso salió.
        self._seen, self._checked, self._next = "", None, None
        self._fails, self._since, self._told = 0, None, ""  # «» es «no sé»: al arrancar, la primera vuelta buena limpia lo que haya quedado.
        self._permitted = 0
        self._status: dict = {"estado": "sin_probar", "motivo": None}
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        config = self._config()
        mine = config.get("calendario_pendientes")
        return bool(config.get("activo") and config.get("compromisos", True) and isinstance(mine, dict) and mine.get("activo"))

    def status(self) -> dict:
        return {"nombre": NAME, "activo": self.active, **self._status, "ultima_vez_al_dia": iso(self._checked) if self._checked else None}

    def tick(self) -> dict | None:
        """Lo que cambió, o ``None`` si no tocaba mirar."""
        with self._lock:
            if not self.active:
                return None
            wanted, now = self._wanted(), self._now()
            changed, permit = _print(wanted) != self._seen, self._permit()
            if permit != self._permitted:  # Llegó un permiso nuevo: la espera de los intentos anteriores ya no corre.
                self._permitted, self._next = permit, None
            if self._next and now < self._next or not self._next and not changed and self._checked and now - self._checked < RECHECK:
                return None
            try:
                done = self._sync(wanted)
            except ConnectorError as exc:
                self._failed(exc)
                return {"error": exc.code}
            self._seen, self._checked, self._next, self._fails, self._since = _print(wanted), now, None, 0, None
            self._status = {"estado": "funciona", "motivo": None, "eventos": len(wanted)}
            self._tell(None)
            return done

    def _permit(self) -> int:
        try:
            return Path(self._access).expanduser().stat().st_mtime_ns
        except OSError:
            return 0

    def _wanted(self) -> dict[str, dict]:
        clients = self._config().get("duenos")
        clients = clients.get("clientes") if isinstance(clients, dict) else {}
        return events(self._memory.dated(), known_names(self._memory, clients if isinstance(clients, dict) else {}))

    def _failed(self, exc: ConnectorError) -> None:
        now = self._now()
        self._since = self._since or now
        self._next, self._fails = now + WAITS[min(self._fails, len(WAITS) - 1)], self._fails + 1
        self._status = {"estado": "falta_permiso" if exc.code == "sin_acceso" else "falla", "motivo": exc.reason, "desde": iso(self._since)}
        # Sin permiso todavía no hay nada que contar: se le pidió a Bruno aparte.
        if exc.code in ("acceso_rechazado", "calendario_borrado", "creacion_dudosa") or exc.code != "sin_acceso" and now - self._since >= TELL_AFTER:
            self._tell(exc.reason)

    def _tell(self, reason: str | None) -> None:
        """Una línea en «falta» mientras dure, sin aviso al teléfono."""
        if reason == self._told:
            return
        self._notify({"source": "calendario_pendientes", "items": [], "open": [] if reason is None else [{
            "key": hashlib.sha256(b"calendario-pendientes").hexdigest()[:20], "title": f"El calendario «{NAME}» no se está actualizando: {reason}",
            "role": "ingeniera", "kind": MISSING, "due": None, "topic": "calendario:pendientes"}]})
        self._told = reason

    # -- Google --------------------------------------------------------------------------
    def _bearer(self) -> str:
        own = read_access(self._access)
        if self._token and self._token[0] > self._now() and self._token[2] == own["token"]:
            return self._token[1]
        form = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": own["token"], "client_id": own.get("client_id") or "",
                                       "client_secret": own.get("client_secret") or ""}).encode()
        status, answer = self._call("POST", "https://oauth2.googleapis.com/token", {"Content-Type": "application/x-www-form-urlencoded"}, form)
        if status in (400, 401):
            raise ConnectorError("acceso_rechazado", "Google ya no acepta el permiso: hay que darlo de nuevo.")
        if status != 200 or not answer.get("access_token"):
            raise ConnectorError("sin_conexion", "Google no responde.")
        self._token = (self._now() + timedelta(seconds=int(answer.get("expires_in") or 3600) - 120), answer["access_token"], own["token"])
        return self._token[1]

    def _google(self, method: str, path: str, body: dict | None = None, *, fine: tuple[int, ...] = ()) -> tuple[int, dict]:
        for last in (False, True):
            status, answer = self._call(method, API + path, {"Authorization": f"Bearer {self._bearer()}", "Content-Type": "application/json"}, body)
            if status != 401 or last:
                break
            self._token = None  # La clave de una hora se venció antes de tiempo: una nueva y una vez más.
        if status in (200, 204) or status in fine:
            return status, answer
        if status == 401:
            raise ConnectorError("acceso_rechazado", "Google ya no acepta el permiso: hay que darlo de nuevo.")
        if status == 0 or status == 429 or status >= 500:
            raise ConnectorError("sin_conexion", "Google no responde.")
        raise ConnectorError("google", f"Google rechazó el pedido ({status}).")

    def _load(self) -> dict:
        try:
            value = json.loads(self._state_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            # Sin saber cuál es el calendario no se crea otro.
            raise ConnectorError("creacion_dudosa", "no puedo leer cuál es el calendario. Hay que revisarlo a mano.") from None
        return value if isinstance(value, dict) else {}

    def _save(self, value: dict) -> None:
        self._state_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        spare = self._state_file.with_suffix(".nuevo")
        with os.fdopen(os.open(spare, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w", encoding="utf-8") as stream:
            json.dump(value, stream)
        os.replace(spare, self._state_file)

    def _calendar(self) -> str:
        """El calendario propio. Se crea una sola vez: este permiso no deja buscarlo por nombre, así que si no se sabe si se creó, se frena."""
        state = self._load()
        if state.get("creando"):
            raise ConnectorError("creacion_dudosa", "se cortó justo al crearlo y no sé si quedó. Hay que revisarlo a mano.")
        if not state.get("id"):
            self._bearer()  # Que un permiso caído se note antes de dejar la marca.
            self._save({"creando": iso(self._now())})
            status, answer = self._google("POST", "/calendars", {
                "summary": NAME, "timeZone": "America/Argentina/Buenos_Aires",
                "description": "Lo que el Equipo de Nienfos tiene anotado con fecha. " + FOOTER}, fine=(400, 401, 403, 404, 429))
            if status != 200 or not answer.get("id"):
                self._save({})  # Google dijo que no: no se creó.
                raise ConnectorError("google", f"Google no dejó crear el calendario ({status}).")
            state = {"id": answer["id"]}
            self._save(state)
        if not state.get("color"):
            path = f"/users/me/calendarList/{urllib.parse.quote(state['id'], safe='')}?colorRgbFormat=true"
            # Es un detalle: Google documenta que este permiso alcanza para el color, pero contesta 401 (24/12/2026). Queda el que ponga él.
            self._google("PATCH", path, {"backgroundColor": COLOR, "foregroundColor": "#FFFFFF", "selected": True}, fine=(400, 401, 403, 404))
            self._save(state := state | {"color": True})
        return state["id"]

    def _listed(self, base: str) -> dict[str, dict]:
        found, page = {}, ""
        while True:
            query = {"maxResults": "2500", "privateExtendedProperty": "=".join(MARK)} | ({"pageToken": page} if page else {})
            status, answer = self._google("GET", f"{base}?{urllib.parse.urlencode(query)}", fine=(404, 410))
            if status != 200:
                raise ConnectorError("calendario_borrado", "ya no está en Google. Si lo borraste a propósito, decime y lo apago; si no, lo creo de nuevo.")
            if not isinstance(answer.get("items"), list):
                raise ConnectorError("google", "Google contestó algo que no entiendo.")  # Una lista rota no es «no hay nada».
            found |= {e["id"]: e for e in answer["items"] if e.get("status") != "cancelled"}
            page = answer.get("nextPageToken") or ""
            if not page:
                return found

    def _sync(self, wanted: dict[str, dict]) -> dict:
        base = f"/calendars/{urllib.parse.quote(self._calendar(), safe='')}/events"
        there, done = self._listed(base), {"creados": 0, "cambiados": 0, "borrados": 0}
        for id, body in wanted.items():
            if id not in there:
                status, _ = self._google("POST", f"{base}?sendUpdates=none", {"id": id, **body}, fine=(409,))
                if status == 409:  # Existió y se borró: Google guarda el identificador, se vuelve a poner.
                    self._google("PUT", f"{base}/{id}?sendUpdates=none", body)
                done["creados"] += 1
            elif not _same(there[id], body):
                self._google("PUT", f"{base}/{id}?sendUpdates=none", body)
                done["cambiados"] += 1
        for id, event in there.items():
            own = ((event.get("extendedProperties") or {}).get("private") or {}).get(MARK[0]) == MARK[1]
            if id not in wanted and own and id.startswith(PREFIX):
                self._google("DELETE", f"{base}/{id}?sendUpdates=none", fine=(404, 410))
                done["borrados"] += 1
        return done
