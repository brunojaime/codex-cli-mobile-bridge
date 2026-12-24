"""La memoria del equipo: compromisos, personas, preferencias y oportunidades. No lee fuentes ni usa modelo.

- Compromiso: quién prometió qué, a quién, para cuándo y de dónde salió. Se sigue hasta cumplirse, corregirse o borrarse.
- Persona: una línea con en qué quedaron y cuándo fue el último contacto. De lo privado, la línea y la referencia; nunca el mensaje.
- Preferencia: qué le sirve a Bruno y qué descartó, con el motivo, para no insistir.
- Oportunidad: una propuesta con fundamento y evidencia. Lo parecido a algo ya propuesto o descartado no vuelve a entrar.

Lo borrado deja una marca para que la misma fuente no lo vuelva a traer. Archivo 0600; guía en docs/asistente.md.
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from backend.app.novelties.dates import ART
from backend.app.novelties.detector import private_db, utcnow
from backend.app.novelties.model import COMING, MISSING, NORMAL, clean, iso, plain

OPEN, DONE, GONE = "abierto", "cumplido", "borrado"
PROPOSED, CLOSED, REFUSED = "propuesto", "cerrado", "rechazado"  # Un cierre comprobado (closing.py).
PROMISE, ASK = "promesa", "pedido"
# Sólo el nombre exacto: «Santiago Fernández» o «el equipo de Sureste» son clientes.
TEAM = frozenset(("bruno", "bruno jaime", "nienfos", "mariano", "mariano muratore", "santi", "santiago", "santiago dore", "nosotros", "yo",
                  "el equipo", "equipo", "encargado", "vendedora", "tesorero", "ingeniera"))
_TEAM_WORDS = frozenset(w for t in TEAM for w in t.split()) - {"el"}
_JOIN = frozenset("y e el la los con de del".split())
# Palabras que están en cualquier título u origen y no identifican a nadie.
GENERIC = frozenset("whatsapp mail correo grupo web demo reunion llamada meet resumen numero nombre sin cliente clientes nienfos bruno mariano santi "
                    "santiago equipo app sistema".split())
ROLES = ("encargado", "vendedora", "tesorero", "ingeniera")
KINDS = ("robustez", "capacidad", "cliente", "ahorro", "negocio")
STALE = timedelta(days=7)
SAME = 0.7  # Cuánto se tienen que parecer dos textos para ser el mismo asunto.
_STOP = set("a al con de del el en la las lo los para por que se un una y o su sus le les es ya no si me te mi tu".split())

SCHEMA = """
CREATE TABLE IF NOT EXISTS commitments(id TEXT PRIMARY KEY, who TEXT NOT NULL, to_whom TEXT NOT NULL, what TEXT NOT NULL, due TEXT,
  kind TEXT NOT NULL, mine INTEGER NOT NULL, person TEXT NOT NULL, role TEXT NOT NULL, source TEXT NOT NULL, ref TEXT NOT NULL,
  origin TEXT NOT NULL, state TEXT NOT NULL, evidence TEXT, step TEXT, created TEXT NOT NULL, updated TEXT NOT NULL, closed TEXT,
  first TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS commitments_open ON commitments(state, due);
CREATE TABLE IF NOT EXISTS people(key TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT '', last_at TEXT, channel TEXT,
  line TEXT NOT NULL DEFAULT '', ref TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS prefs(id TEXT PRIMARY KEY, topic TEXT NOT NULL, verdict TEXT NOT NULL, reason TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS opportunities(id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL, why TEXT NOT NULL,
  evidence TEXT NOT NULL, effort TEXT NOT NULL, step TEXT NOT NULL, role TEXT NOT NULL, state TEXT NOT NULL, reason TEXT,
  created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS closings(uid TEXT PRIMARY KEY, target TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, rule TEXT NOT NULL,
  proof TEXT NOT NULL, state TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS closings_target ON closings(target, state);
CREATE TABLE IF NOT EXISTS forgotten(mark TEXT PRIMARY KEY, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS addresses(key TEXT PRIMARY KEY, email TEXT NOT NULL, at TEXT NOT NULL);
"""


class BadMemory(ValueError):
    """Lo que se quiso guardar no tiene la forma acordada."""


def words(text: str) -> frozenset[str]:
    # Los números cuentan aunque sean cortos: «propuesta 1» y «propuesta 2» son cosas distintas.
    return frozenset(w for w in "".join(ch if ch.isalnum() else " " for ch in plain(text)).split()
                     if (len(w) > 2 or any(ch.isdigit() for ch in w)) and w not in _STOP)


def alike(a: str, b: str) -> float:
    one, two = words(a), words(b)
    return len(one & two) / len(one | two) if one and two else 0.0


def _same(a: str, b: str, person: str) -> float:
    """Parecido sin contar el nombre de la persona: «mandarle el presupuesto a Carla» es «mandar el presupuesto»."""
    drop = set(person.split())
    one, two = words(a) - drop, words(b) - drop
    return len(one & two) / len(one | two) if one and two else 0.0


def person_key(name: str) -> str:
    return " ".join(sorted(words(name)))[:80]


def is_team(name: str) -> bool:
    """Es del equipo si nombra a Nienfos («Bruno (Nienfos)») o si todas sus palabras son del equipo («Bruno y Mariano»).
    «Santiago Fernández» o «el equipo de Sureste» son clientes."""
    said = {w for w in "".join(ch if ch.isalnum() else " " for ch in plain(name)).split()} - _JOIN
    return bool(said) and ("nienfos" in said or said <= _TEAM_WORDS)


def anonymous(name: str) -> bool:
    """Un contacto sin nombre no es una persona: no se guarda ni se le atribuye nada."""
    said = plain(name)
    return not said or "sin nombre" in said or not words(said) - GENERIC


def _mark(*parts: str) -> str:
    return hashlib.sha256("\x00".join(plain(p) for p in parts).encode()).hexdigest()[:20]


def day_name(day: date) -> str:
    return f"el {'lunes martes miércoles jueves viernes sábado domingo'.split()[day.weekday()]} {day.day}/{day.month}"


def parse_day(value) -> str | None:
    """Una fecha sola (AAAA-MM-DD). Cualquier otra cosa es «sin fecha»."""
    try:
        return date.fromisoformat(str(value)[:10]).isoformat() if value else None
    except ValueError:
        return None


class Memory:
    def __init__(self, path: Path, *, now: Callable[[], datetime] = utcnow) -> None:
        self._db, self._now, self._lock = private_db(path, SCHEMA), now, threading.RLock()

    def _today(self) -> date:
        return self._now().astimezone(ART).date()

    def _forgotten(self, mark: str) -> bool:
        return self._db.execute("SELECT 1 FROM forgotten WHERE mark=?", (mark,)).fetchone() is not None

    # -- compromisos -------------------------------------------------------------------
    def commit(self, *, who: str, what: str, to: str = "", due=None, kind: str = PROMISE, source: str = "manual", ref: str = "",
               origin: str = "", role: str = "encargado", step: str = "") -> dict | None:
        """Guarda un compromiso. ``None`` si ya estaba, si es igual a uno abierto o si Bruno lo borró antes."""
        who, to, what = clean(who, 60), clean(to, 60), clean(what, 180)
        if not who or len(words(what)) < 2 or kind not in (PROMISE, ASK) or role not in ROLES:
            raise BadMemory("Falta quién o qué, o el rol no existe.")
        due = parse_day(due)
        today = self._today()
        if due and not today - timedelta(days=30) <= date.fromisoformat(due) <= today + timedelta(days=366):
            due = None  # Una fecha imposible es peor que no tener fecha.
        mine = is_team(who) if kind == PROMISE else True  # Un pedido que nos hicieron lo tenemos que resolver nosotros.
        other = to if mine and to and not is_team(to) else who if not is_team(who) else to
        # Los números sin nombre no son todos la misma persona: cada mensaje queda aparte.
        person, mark = (f"sin-nombre {str(ref)[:10]}" if anonymous(other) else person_key(other)), _mark(who, to, what)
        now = iso(self._now())
        with self._lock:
            # El mismo asunto: misma persona, misma dirección (quién le debe a quién) y casi las mismas palabras. Lo borrado no vence.
            for row in self._db.execute("SELECT * FROM commitments WHERE person=? AND mine=? AND kind=? AND (state IN (?,?) OR closed>=?)",
                                        (person, int(mine), kind, OPEN, GONE, iso(self._now() - timedelta(days=14)))).fetchall():
                if max(_same(row["what"], what, person), _same(row["first"], what, person)) < SAME:
                    continue
                if row["state"] == OPEN and due and due != row["due"] and str(ref)[:64] != row["ref"] and date.fromisoformat(due) >= today:
                    # Lo mismo con otra fecha, dicho en otro mensaje: se reprogramó.
                    self._db.execute("UPDATE commitments SET due=?, ref=?, updated=? WHERE id=?", (due, str(ref)[:64], now, row["id"]))
                    return self.commitment(row["id"]) | {"moved": row["due"] or ""}
                return None
            id = "c" + _mark(mark, now, person)[:9]
            self._db.execute("INSERT INTO commitments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,?,?,?,NULL,?)", (
                id, who, to, what, due, kind, int(mine), person, role, clean(source, 20) or "manual", str(ref)[:64], clean(origin, 120),
                OPEN, clean(step, 160), now, now, what))
            return self.commitment(id)

    def commitment(self, id: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM commitments WHERE id=?", (id,)).fetchone()
            return dict(row) | {"mine": bool(row["mine"])} if row else None

    def commitments(self, *, state: str | None = OPEN, about: str | None = None, days: int = 30) -> list[dict]:
        since = iso(self._now() - timedelta(days=days))
        with self._lock:
            rows = self._db.execute("SELECT * FROM commitments WHERE ((? IS NULL AND state<>?) OR state=?) AND (state=? OR updated>=?) "
                                    "ORDER BY due IS NULL, due, created LIMIT 200", (state, GONE, state, OPEN, since)).fetchall()
        said = words(about or "")
        return [dict(r) | {"mine": bool(r["mine"])} for r in rows
                if not said or said & (words(r["who"]) | words(r["to_whom"]) | words(r["what"]) | words(r["origin"]))]

    def dated(self) -> list[dict]:
        """Todo lo que tiene fecha, abierto o cumplido, sin límite de antigüedad: es lo que muestra el calendario (agenda.py)."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM commitments WHERE due IS NOT NULL AND state IN (?,?) ORDER BY due, created", (OPEN, DONE)).fetchall()
        return [dict(r) | {"mine": bool(r["mine"])} for r in rows]

    def concerning(self, names: list[str]) -> list[dict]:
        """Los compromisos abiertos con esas personas o de esa reunión. Por el nombre de la persona o por de dónde salió, nunca por
        palabras que están en todos lados («WhatsApp», «web») ni por los nombres del equipo: así no se mezclan clientes."""
        said = frozenset().union(*(words(n) for n in names)) - GENERIC if names else frozenset()
        return [c for c in self.commitments() if said & ((set(c["person"].split()) | words(c["origin"])) - GENERIC)] if said else []

    def correct(self, id: str, **changes) -> dict:
        allowed = {"who": 60, "to_whom": 60, "what": 180, "step": 160}
        with self._lock:
            row = self._need(id)
            values = {k: clean(v, allowed[k]) for k, v in changes.items() if k in allowed and isinstance(v, str) and v.strip()}
            if "due" in changes:
                values["due"] = parse_day(changes["due"])
                if changes["due"] and not values["due"]:
                    raise BadMemory("La fecha va como AAAA-MM-DD.")
            if "role" in changes and changes["role"] in ROLES:
                values["role"] = changes["role"]
            if not values:
                raise BadMemory("No hay nada para corregir.")
            if "who" in values:
                values["mine"] = int(is_team(values["who"]) or row["kind"] == ASK)
            self._db.execute(f"UPDATE commitments SET {', '.join(f'{k}=?' for k in values)}, updated=? WHERE id=?",
                             (*values.values(), iso(self._now()), id))
            return self.commitment(id)

    def fulfil(self, id: str, evidence: str = "") -> dict:
        with self._lock:
            self._need(id)
            now = iso(self._now())
            self._db.execute("UPDATE commitments SET state=?, evidence=?, closed=?, updated=? WHERE id=?", (DONE, clean(evidence, 160), now, now, id))
            return self.commitment(id)

    def reopen(self, id: str) -> dict:
        with self._lock:
            self._need(id)
            # Bruno dice que no estaba: esas pruebas no vuelven a proponerse ni a cerrarlo.
            self._db.execute("UPDATE closings SET state=? WHERE target=? AND state<>?", (REFUSED, id, REFUSED))
            self._db.execute("UPDATE commitments SET state=?, evidence=NULL, closed=NULL, updated=? WHERE id=?", (OPEN, iso(self._now()), id))
            return self.commitment(id)

    def forget_commitment(self, id: str) -> None:
        """Deja de existir para todos los listados y la misma fuente no lo vuelve a traer. Queda la marca, por si fue un error:
        «reabrir» lo devuelve."""
        with self._lock:
            self._need(id)
            now = iso(self._now())
            self._db.execute("UPDATE commitments SET state=?, closed=?, updated=? WHERE id=?", (GONE, now, now, id))

    def _need(self, id: str):
        row = self._db.execute("SELECT * FROM commitments WHERE id=?", (id,)).fetchone()
        if row is None:
            raise KeyError(id)
        return row

    def reminders(self) -> dict:
        """Lo que hay que contar ahora: vence hoy, vence mañana, venció, o lleva una semana abierto sin fecha."""
        today, now, items, opened = self._today(), self._now(), [], []
        seems = {c["target"] for c in self.closings(state=PROPOSED, kind="compromiso")}
        asks = [c for c in self.commitments() if c["id"] in seems]
        if asks:
            opened.append({"key": "cierres", "title": f"{'Un compromiso parece' if len(asks) == 1 else f'{len(asks)} compromisos parecen'} ya cumplido"
                           f"{'' if len(asks) == 1 else 's'}: falta que digas si {'lo' if len(asks) == 1 else 'los'} cierro", "role": "encargado", "kind": MISSING,
                           "due": None, "topic": "compromisos:cierres"})
        for c in self.commitments():
            if c["id"] in seems and not c["due"]:
                continue  # Va en la línea de arriba: no figura además como algo que falta hacer.
            line, topic = say(c), f"compromisos:{c['person'] or 'varios'}"
            base = {"role": c["role"], "topic": topic, "about": c["id"], "level": NORMAL}
            if c["due"]:
                due = date.fromisoformat(c["due"])
                left = (due - today).days
                if left < 0:
                    opened.append({"key": c["id"], "title": f"Venció {day_name(due)}: {line}", "role": c["role"], "kind": MISSING, "due": c["due"], "topic": topic})
                    items.append(base | {"key": f"{c['id']}:vencido:{c['due']}", "title": f"Venció {day_name(due)} y sigue abierto: {line}"})
                elif left <= 2:
                    opened.append({"key": c["id"], "title": f"{day_name(due).capitalize()}: {line}", "role": c["role"], "kind": COMING, "due": c["due"], "topic": topic})
                    # Lo que se anotó hoy no se recuerda hoy: Bruno lo acaba de decir o de leer.
                    if left <= 1 and datetime.fromisoformat(c["created"]).astimezone(ART).date() < today:
                        items.append(base | {"key": f"{c['id']}:{'hoy' if left == 0 else 'vispera'}:{c['due']}",
                                             "title": f"Vence {day_name(due)}: {line}", "detail": c["step"] or ""})
            elif now - datetime.fromisoformat(c["created"]) >= STALE:
                opened.append({"key": c["id"], "title": f"Sin fecha, desde {day_name(datetime.fromisoformat(c['created']).astimezone(ART).date())}: {line}",
                               "role": c["role"], "kind": MISSING, "due": None, "topic": topic})
        return {"items": items, "open": opened}

    # -- cierres comprobados -------------------------------------------------------------
    def closing(self, *, uid: str, target: str, kind: str, title: str, rule: str, proof: str, sure: bool) -> str | None:
        """Guarda que algo pendiente figura hecho, con su prueba. Devuelve cómo quedó, o ``None`` si esa prueba ya se contó o Bruno
        la rechazó. Lo que Bruno dijo una vez que no estaba no se vuelve a cerrar solo: a lo sumo se propone."""
        with self._lock:
            if self._db.execute("SELECT 1 FROM closings WHERE uid=?", (uid,)).fetchone():
                return None
            refused = self._db.execute("SELECT 1 FROM closings WHERE target=? AND title=? AND state=?", (target, title, REFUSED)).fetchone()
            state = CLOSED if sure and not refused else PROPOSED
            if state == PROPOSED and self._db.execute("SELECT 1 FROM closings WHERE target=? AND title=? AND state=?", (target, title, PROPOSED)).fetchone():
                return None  # Ya se lo propuse con otra prueba y no contestó: no insisto.
            self._db.execute("INSERT INTO closings VALUES(?,?,?,?,?,?,?,?)", (uid, target, kind, title, rule, clean(proof, 240), state, iso(self._now())))
            return state

    def closing_of(self, uid: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM closings WHERE uid=?", (uid,)).fetchone()
            return dict(row) if row else None

    def closings(self, *, state: str, kind: str) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM closings WHERE state=? AND kind=? ORDER BY at DESC", (state, kind))]

    def settle_closing(self, uid: str, state: str) -> None:
        with self._lock:
            self._db.execute("UPDATE closings SET state=? WHERE uid=?", (state, uid))

    # -- personas ----------------------------------------------------------------------
    def touch(self, name: str, *, channel: str, at: str | None = None, line: str = "", ref: str = "", kind: str = "") -> None:
        """Hubo contacto con alguien. Guarda cuándo, por dónde y, si hay, una línea de qué se trató."""
        name = clean(name, 60)
        key = person_key(name)
        if not key or is_team(name) or key.isdigit() or anonymous(name):
            return
        now = iso(self._now())
        with self._lock:
            if self._forgotten(_mark("persona", key)):
                return
            old = self._db.execute("SELECT * FROM people WHERE key=?", (key,)).fetchone()
            if old is None:
                self._db.execute("INSERT INTO people VALUES(?,?,?,?,?,?,?,'',?)", (key, name, clean(kind, 20), at or now, clean(channel, 20), clean(line, 160), str(ref)[:64], now))
            elif not old["last_at"] or (at or now) >= old["last_at"]:
                self._db.execute("UPDATE people SET last_at=?, channel=?, line=CASE WHEN ?<>'' THEN ? ELSE line END, ref=CASE WHEN ?<>'' THEN ? ELSE ref END, "
                                 "kind=CASE WHEN ?<>'' THEN ? ELSE kind END, updated=? WHERE key=?",
                                 (at or now, clean(channel, 20), line, clean(line, 160), line, str(ref)[:64], kind, clean(kind, 20), now, key))

    def people(self, about: str | None = None, limit: int = 30) -> list[dict]:
        said = words(about or "")
        with self._lock:
            rows = self._db.execute("SELECT * FROM people ORDER BY last_at DESC").fetchall()
        return [dict(r) for r in rows if not said or said & set(r["key"].split())][:limit]

    def note(self, name: str, text: str) -> dict:
        """Lo que Bruno pidió recordar de alguien. Reemplaza la nota anterior."""
        name, key = clean(name, 60), person_key(name)
        if not key:
            raise BadMemory("Falta de quién.")
        now = iso(self._now())
        with self._lock:
            self._db.execute("DELETE FROM forgotten WHERE mark=?", (_mark("persona", key),))
            self._db.execute("INSERT INTO people(key,name,note,updated) VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET note=excluded.note, updated=excluded.updated",
                             (key, name, clean(text, 240), now))
            return dict(self._db.execute("SELECT * FROM people WHERE key=?", (key,)).fetchone())

    def forget_person(self, name: str) -> int:
        """Borra la ficha de alguien. Con el nombre a medias alcanza si hay una sola persona así; si hay varias, pide cuál."""
        said = set(person_key(name).split())
        with self._lock:
            keys = [r["key"] for r in self._db.execute("SELECT key FROM people") if said and said <= set(r["key"].split())]
            names = [r["name"] for r in self._db.execute("SELECT name, key FROM people") if r["key"] in keys]
            if len(keys) > 1 and person_key(name) not in keys:
                raise BadMemory("Hay más de una persona así: " + ", ".join(names[:5]) + ". ¿Cuál?")
            key = person_key(name) if person_key(name) in keys or not keys else keys[0]
            self._db.execute("INSERT OR REPLACE INTO forgotten VALUES(?,?)", (_mark("persona", key), iso(self._now())))
            self._db.execute("DELETE FROM addresses WHERE key=?", (key,))
            return self._db.execute("DELETE FROM people WHERE key=?", (key,)).rowcount

    # -- a qué correo se le escribe -------------------------------------------------------
    def address(self, name: str) -> str | None:
        """La que Bruno aprobó la última vez que le escribió. No sale de ningún mensaje de afuera."""
        with self._lock:
            row = self._db.execute("SELECT email FROM addresses WHERE key=?", (person_key(name),)).fetchone()
        return row["email"] if row else None

    def keep_address(self, name: str, email: str) -> None:
        if person_key(name):
            with self._lock:
                self._db.execute("INSERT OR REPLACE INTO addresses VALUES(?,?,?)", (person_key(name), email, iso(self._now())))

    def brief(self, names: list[str]) -> str:
        """Para antes de una reunión: en qué quedaron y qué falta con esas personas. Vacío si no hay nada anotado."""
        said = frozenset().union(*(words(n) for n in names)) - GENERIC if names else frozenset()
        if not said:
            return ""
        parts = []
        for p in self.people(limit=200):
            if set(p["key"].split()) & said and (p["line"] or p["note"]):
                when = f" ({day_name(datetime.fromisoformat(p['last_at']).astimezone(ART).date())}, por {p['channel']})" if p["last_at"] and p["channel"] else ""
                parts.append(f"{p['name']}: {p['line'] or p['note']}{when}" + (f". Nota: {p['note']}" if p["line"] and p["note"] else ""))
        owed = self.concerning(names)
        ours, theirs = [say(c) for c in owed if c["mine"]], [say(c) for c in owed if not c["mine"]]
        if ours:
            parts.append("Les debemos: " + "; ".join(ours[:4]))
        if theirs:
            parts.append("Nos deben: " + "; ".join(theirs[:4]))
        return ". ".join(parts[:6])

    # -- preferencias ------------------------------------------------------------------
    def prefer(self, topic: str, verdict: str, reason: str = "") -> dict:
        topic = clean(topic, 120)
        if verdict not in ("sirve", "descartado") or not words(topic):
            raise BadMemory("Se puede: sirve o descartado, con el tema.")
        row = {"id": "p" + _mark(topic)[:9], "topic": topic, "verdict": verdict, "reason": clean(reason, 200), "at": iso(self._now())}
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO prefs VALUES(:id,:topic,:verdict,:reason,:at)", row)
        return row

    def preferences(self, about: str | None = None) -> list[dict]:
        said = words(about or "")
        with self._lock:
            rows = self._db.execute("SELECT * FROM prefs ORDER BY at DESC LIMIT 200").fetchall()
        return [dict(r) for r in rows if not said or said & words(r["topic"])]

    def forget_preference(self, id: str) -> int:
        with self._lock:
            return self._db.execute("DELETE FROM prefs WHERE id=?", (id,)).rowcount

    # -- oportunidades -----------------------------------------------------------------
    def propose(self, *, title: str, kind: str, why: str, evidence: list[str], effort: str, step: str, role: str, state: str = "nueva") -> dict | None:
        """Una oportunidad nueva. ``None`` si se parece a una ya propuesta o a algo que Bruno descartó."""
        title, why = clean(title, 110), clean(why, 260)
        evidence = [clean(e, 140) for e in evidence if isinstance(e, str) and e.strip()][:5]
        if kind not in KINDS or effort not in ("chico", "medio", "grande") or role not in ROLES or len(words(title)) < 2 or not evidence:
            raise BadMemory("Oportunidad incompleta: necesita tipo, esfuerzo, rol y evidencia.")
        now = iso(self._now())
        with self._lock:
            if any(alike(r["title"], title) >= 0.5 for r in self._db.execute("SELECT title FROM opportunities")):
                return None
            if any(p["verdict"] == "descartado" and alike(p["topic"], title) >= 0.5 for p in self.preferences()):
                return None
            id = "o" + _mark(title, now)[:9]
            self._db.execute("INSERT INTO opportunities VALUES(?,?,?,?,?,?,?,?,?,NULL,?,?)", (
                id, title, kind, why, json.dumps(evidence, ensure_ascii=False), effort, clean(step, 200), role, state, now, now))
            return self.opportunity(id)

    def opportunity(self, id: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM opportunities WHERE id=?", (id,)).fetchone()
            return dict(row) | {"evidence": json.loads(row["evidence"])} if row else None

    def opportunities(self, state: str | None = None) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM opportunities WHERE (? IS NULL OR state=?) ORDER BY created DESC LIMIT 100", (state, state)).fetchall()
        return [dict(r) | {"evidence": json.loads(r["evidence"])} for r in rows]

    def decide(self, id: str, state: str, reason: str = "") -> dict:
        """aceptada, descartada, hecha o en_cola. Lo descartado queda como preferencia para no insistir."""
        if state not in ("aceptada", "descartada", "hecha", "en_cola"):
            raise BadMemory("Estado desconocido.")
        with self._lock:
            row = self.opportunity(id)
            if row is None:
                raise KeyError(id)
            self._db.execute("UPDATE opportunities SET state=?, reason=?, updated=? WHERE id=?", (state, clean(reason, 200), iso(self._now()), id))
            if state == "descartada":
                self.prefer(row["title"], "descartado", reason)
            return self.opportunity(id)


def say(c: dict) -> str:
    """Un compromiso en una línea, sin la fecha (la pone quien lo cuenta)."""
    if c["kind"] == ASK:
        return f"{c['who']} pidió {c['what']}"
    if c["mine"]:
        owner = "le prometiste" if plain(c["who"]).startswith(("bruno", "yo", "nienfos", "nosotros")) else f"{c['who']} le prometió"
        return f"{owner} a {c['to_whom']}: {c['what']}" if c["to_whom"] else f"{'prometiste' if owner.startswith('le prom') else c['who'] + ' prometió'}: {c['what']}"
    return f"{c['who']} quedó en {c['what']}"
