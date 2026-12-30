"""Mira cada fuente a su ritmo, separa lo nuevo y lo entrega a la bandeja. No usa modelo salvo para resumir mensajes.

Garantías:
- La primera pasada sólo fija el punto de partida: lo viejo no se cuenta.
- Orden: leer → separar lo nuevo → resumir → entregar → recién ahí anotar. Si se corta en el medio, se repite la entrega
  y la bandeja descarta lo que ya tenía.
- Una lectura que falla nunca es «sin novedades»: se anota, se espera cada vez más y se avisa una sola vez.
- Guarda huellas, no contenido.
"""
from __future__ import annotations

import fcntl
import json
import logging
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Callable, Iterable

from backend.app.application.services.role_connectors import BadQuery, ConnectorError, parse_at
from backend.app.novelties.adapters import ADAPTERS, Adapter
from backend.app.novelties.interpreter import Model, Usage, interpret
from backend.app.novelties.model import FACTS, LOG, NORMAL, Item, Poll, iso, plain, uid

log = logging.getLogger("novedades")
ART = ZoneInfo("America/Argentina/Buenos_Aires")

SEEN_DAYS = 120
RETRIES = 12  # Cuántas pasadas se espera a poder leer una reunión antes de entregarla sin leer.
MAX_WAIT = 6 * 3600
DOWN_AFTER, DOWN_FAILS = timedelta(minutes=20), 3
# Fallas que no se arreglan solas: se avisan enseguida.
NEEDS_BRUNO = {"acceso_vencido", "acceso_rechazado", "sin_acceso", "acceso_inseguro"}
OFF = {"falta_conectar", "configuracion"}
DEFAULTS = {"activo": True, "tope_modelo_diario": 120, "tope_tokens_diario": 400_000, "apagados": [], "cada": {}}

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, based INTEGER NOT NULL DEFAULT 0, memo TEXT NOT NULL DEFAULT '{}',
  next_at TEXT, ok_at TEXT, tried_at TEXT, failing_since TEXT, fails INTEGER NOT NULL DEFAULT 0, code TEXT, reason TEXT,
  told INTEGER NOT NULL DEFAULT 0, partial TEXT, reads INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS seen(uid TEXT PRIMARY KEY, source TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS seen_at ON seen(source, at);
CREATE TABLE IF NOT EXISTS drafts(uid TEXT PRIMARY KEY, body TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage(day TEXT PRIMARY KEY, calls INTEGER NOT NULL, tokens_in INTEGER NOT NULL, tokens_out INTEGER NOT NULL);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def private_db(path: Path, schema: str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        os.chmod(path, 0o600)
    db = sqlite3.connect(str(path), check_same_thread=False, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(schema)
    return db


def read_config(path: Path | None) -> dict:
    """Interruptor general y por conector. Si el archivo está dañado, apagado: nunca avisa de más por un error."""
    if path is None or not path.exists():
        return dict(DEFAULTS)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return {**DEFAULTS, **value} if isinstance(value, dict) else {**DEFAULTS, "activo": False}
    except (OSError, ValueError):
        return {**DEFAULTS, "activo": False}


@contextmanager
def single(path: Path):
    """Un detector por máquina, aunque el servicio se reinicie encima de otro."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("w") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("Ya hay un detector de novedades trabajando en esta máquina.") from None
        yield


class Detector:
    def __init__(self, connectors: Iterable, deliver: Callable[[dict], None], *, path: Path, config: Callable[[], dict] = lambda: dict(DEFAULTS),
                 model: Model | None = None, adapters: Iterable[Adapter] | None = None, now: Callable[[], datetime] = utcnow,
                 pending: Callable[[], list[dict]] = lambda: []) -> None:
        # ``pending``: compromisos abiertos que guarda el Bridge, para reconocer cuándo un mensaje muestra que se cumplieron.
        self._pending = pending
        self._connectors = {c.id: c for c in connectors}
        self._deliver, self._config, self._model, self._now = deliver, config, model, now
        self._adapters = {a.id: a for a in (adapters if adapters is not None else [a() for a in ADAPTERS])}
        self._db = private_db(path, SCHEMA)
        self._lock = threading.RLock()

    # -- estado ---------------------------------------------------------------
    def _source(self, id: str) -> sqlite3.Row:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO sources(id) VALUES(?)", (id,))
            return self._db.execute("SELECT * FROM sources WHERE id=?", (id,)).fetchone()

    def _set(self, id: str, **values) -> None:
        with self._lock:
            self._db.execute(f"UPDATE sources SET {', '.join(f'{k}=?' for k in values)} WHERE id=?", (*values.values(), id))

    def usage(self) -> dict:
        day = self._now().date().isoformat()
        with self._lock:
            row = self._db.execute("SELECT * FROM usage WHERE day=?", (day,)).fetchone()
        return {"llamadas": row["calls"], "tokens_entrada": row["tokens_in"], "tokens_salida": row["tokens_out"]} if row else {
            "llamadas": 0, "tokens_entrada": 0, "tokens_salida": 0}

    def _spent(self, used: Usage) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO usage VALUES(?,?,?,?) ON CONFLICT(day) DO UPDATE SET calls=calls+excluded.calls, "
                "tokens_in=tokens_in+excluded.tokens_in, tokens_out=tokens_out+excluded.tokens_out",
                (self._now().date().isoformat(), used.calls, used.tokens_in, used.tokens_out))

    def _allowed(self) -> bool:
        config, used = self._config(), self.usage()
        return (used["llamadas"] < int(config["tope_modelo_diario"])
                and used["tokens_entrada"] + used["tokens_salida"] < int(config["tope_tokens_diario"]))

    def spent(self, used: Usage) -> None:
        self._spent(used)

    def allowed(self) -> bool:
        return self._allowed()

    def status(self) -> dict:
        off, rows = set(self._config()["apagados"]), []
        for id, adapter in self._adapters.items():
            s = self._source(id)
            waiting = id not in self._connectors or getattr(self._connectors[id], "pending", False) or s["code"] in OFF
            rows.append({"conector": id, "estado": "apagado" if id in off else "falta_conectar" if waiting else
                         "falla" if s["fails"] else "parcial" if s["partial"] else "funciona" if s["based"] else "sin_probar",
                         "cada_segundos": self._every(adapter), "ultima_lectura_buena": s["ok_at"], "falla_desde": s["failing_since"],
                         "motivo": s["reason"] or s["partial"], "lecturas": s["reads"]})
        return {"fuentes": rows, "consumo_hoy": self.usage()}

    def _every(self, adapter: Adapter) -> int:
        try:
            return max(30, int(self._config()["cada"].get(adapter.id) or adapter.every))
        except (TypeError, ValueError, AttributeError):
            return adapter.every

    # -- una fuente -------------------------------------------------------------
    def due(self) -> list[str]:
        config, now = self._config(), self._now()
        if not config["activo"]:
            return []
        out = []
        for id in self._adapters:
            if id in config["apagados"] or id not in self._connectors or getattr(self._connectors[id], "pending", False):
                continue
            next_at = parse_at(self._source(id)["next_at"])
            if next_at is None or next_at <= now:
                out.append(id)
        return out

    def poll(self, id: str) -> dict:
        """Una pasada. Devuelve cuánto encontró; no levanta errores de la fuente."""
        adapter, connector, state, now = self._adapters[id], self._connectors[id], self._source(id), self._now()
        self._set(id, tried_at=iso(now), reads=state["reads"] + 1)
        try:
            memo = json.loads(state["memo"])
            poll = adapter.poll(getattr(connector, "news", connector.read), now, memo)
        except (ConnectorError, BadQuery) as exc:
            return self._failed(id, state, getattr(exc, "code", "consulta"), str(exc), now)
        except Exception as exc:  # noqa: BLE001 - un formato inesperado no puede parar las demás fuentes.
            log.error("%s: %s", id, type(exc).__name__)
            return self._failed(id, state, "formato", "Respondió algo que no esperaba.", now)
        try:
            return self._news(id, adapter, state, poll, now)
        except DeliveryError:
            # La bandeja no está: no se anota nada y se repite pronto.
            self._set(id, next_at=iso(now + timedelta(seconds=60)))
            return {"fuente": id, "entregado": False}

    def _failed(self, id: str, state: sqlite3.Row, code: str, reason: str, now: datetime) -> dict:
        since, fails = state["failing_since"] or iso(now), state["fails"] + 1
        every = self._every(self._adapters[id])
        wait = min(MAX_WAIT, every * 2 ** min(fails - 1, 8))
        if code == "rate_limited":
            wait = max(wait, 600)
        told = state["told"]
        if code not in OFF and not told and (
                code in NEEDS_BRUNO or (fails >= DOWN_FAILS and now - parse_at(since) >= DOWN_AFTER)):
            name = getattr(self._connectors[id], "name", id)
            item = Item(f"caida:{since}", f"No puedo leer {name}: {reason}", "ingeniera", topic=f"fuente:{id}")
            try:
                self._send(id, [self._row(id, item)], None)
                told = 1
            except DeliveryError:
                pass
        self._set(id, failing_since=since, fails=fails, code=code, reason=reason[:200], told=told,
                  next_at=iso(now + timedelta(seconds=wait)))
        return {"fuente": id, "error": code, "espera": wait}

    def _news(self, id: str, adapter: Adapter, state: sqlite3.Row, poll: Poll, now: datetime) -> dict:
        ids = {uid(id, i.key, i.state): i for i in poll.items}
        with self._lock:
            known = {r[0] for chunk in _chunks(list(ids)) for r in self._db.execute(
                f"SELECT uid FROM seen WHERE uid IN ({','.join('?' * len(chunk))})", chunk)}
        first = not state["based"]
        fresh = [i for u, i in ids.items() if u not in known and (i.timed or not first)]
        # Una reunión que no se pudo leer (sin cupo o falló el modelo) no se entrega ni se da por vista: se reintenta.
        tries, held, rows = json.loads(state["memo"]).get("reintentos") or {}, {}, []
        for line in self._prepare(id, fresh):
            key = uid(id, line.key, line.state)
            if line.long and line.unread and int(tries.get(key) or 0) < RETRIES:
                held[key] = int(tries.get(key) or 0) + 1
                continue
            if line.long and line.unread:
                line.level, line.detail = NORMAL, "No pude leer este resumen para sacar los compromisos. Contame en qué quedaron y los anoto."
            rows.append(self._row(id, line))
        waiting = set(held)
        if state["told"]:
            name = getattr(self._connectors[id], "name", id)
            rows.append(self._row(id, Item(f"volvio:{state['failing_since']}", f"Volvió {name}", "ingeniera", level=LOG, topic=f"fuente:{id}")))
        opened = [{"key": uid(id, o.key, ""), "title": o.title, "role": o.role, "kind": o.kind, "due": o.due, "app": o.app} for o in poll.open]
        # Con una lectura a medias no se sabe qué dejó de faltar: se conserva lo anterior.
        # El aviso de un acceso por vencer no cuenta como lectura completa.
        self._send(id, rows, None if poll.partial and not [o for o in poll.open if o.key != "acceso"] else opened)
        memo = {**json.loads(state["memo"]), **poll.memo, "read_at": now.isoformat(), "reintentos": held}
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                # Lo que sigue apareciendo se renueva, así la limpieza no lo hace pasar por nuevo.
                self._db.executemany("INSERT INTO seen VALUES(?,?,?) ON CONFLICT(uid) DO UPDATE SET at=excluded.at",
                                     [(u, id, iso(now)) for u in ids if u not in waiting])
                self._db.execute("DELETE FROM seen WHERE source=? AND at<?", (id, iso(now - timedelta(days=SEEN_DAYS))))
                self._db.execute("DELETE FROM drafts WHERE at<? OR uid IN (SELECT uid FROM seen)", (iso(now - timedelta(days=2)),))
                self._db.execute(
                    "UPDATE sources SET based=1, memo=?, ok_at=?, failing_since=NULL, fails=0, code=NULL, reason=NULL, told=0, partial=?, "
                    "next_at=? WHERE id=?", (json.dumps(memo, ensure_ascii=False), iso(now), " ".join(poll.partial)[:300] or None,
                                             iso(now + timedelta(seconds=self._every(adapter))), id))
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return {"fuente": id, "nuevas": len(rows), "miradas": len(ids), "base": first}

    def _prepare(self, id: str, fresh: list[Item]) -> list[Item]:
        """Resume lo escrito por personas. Si la entrega falla, el resumen ya pagado se reutiliza."""
        if not fresh:
            return []
        opened: list[dict] | None = None

        def pending(line: Item) -> list[dict]:
            nonlocal opened
            if not line.person:
                return []
            if opened is None:
                try:
                    opened = list(self._pending())
                except Exception:  # noqa: BLE001 - sin la lista sólo se pierde el cierre automático.
                    opened = []
            # Lo que se debe con esa misma persona o en ese mismo grupo o hilo. Tiene que ser la misma, no una que se llame parecido:
            # si no, cualquiera podría dar por cumplido lo de otro. Un número sin nombre no es nadie.
            from backend.app.novelties.memory import anonymous, person_key  # Acá, porque la memoria importa de este módulo.

            if anonymous(line.person):
                return []
            key, origin = person_key(line.person), plain(line.origin)
            return [c for c in opened if c.get("person") == key or (origin and plain(str(c.get("origin") or "")) == origin)]

        lines = interpret([i for i in fresh], lambda i: uid(id, i.key, i.state), self._drafted, self._allowed, self._spent,
                          pending, self._now().astimezone(ART).date().isoformat())
        return lines

    def _drafted(self, system: str, prompt: str):
        if self._model is None:
            return None, Usage()
        key = uid("resumen", prompt, "")
        with self._lock:
            row = self._db.execute("SELECT body FROM drafts WHERE uid=?", (key,)).fetchone()
        if row:
            return row[0], Usage()
        text, used = self._model(system, prompt)
        if text:
            with self._lock:
                self._db.execute("INSERT OR REPLACE INTO drafts VALUES(?,?,?)", (key, text, iso(self._now())))
        return text, used

    @staticmethod
    def _row(id: str, i: Item) -> dict:
        members = i.members or [uid(id, i.key, i.state)]
        return {"uid": uid(id, i.key, i.state), "members": members, "source": id, "role": i.role, "level": i.level, "topic": i.topic or id,
                "title": i.title, "detail": i.detail, "copy": i.copy, "at": i.at, "fact": i.fact if i.fact in FACTS else None, "verified": bool(i.verified),
                "proposal": i.proposal, "suspicious": i.suspicious, "about": uid(id, i.about, "") if i.about else None,
                "app": i.app, "person": i.person, "origin": i.origin, "people": i.people, "commitments": [] if i.suspicious else i.commitments,
                "fulfilled": [] if i.suspicious else i.fulfilled}

    def _send(self, id: str, rows: list[dict], opened: list[dict] | None) -> None:
        if not rows and opened is None:
            return
        try:
            self._deliver({"source": id, "items": rows, "open": opened})
        except Exception as exc:  # noqa: BLE001
            raise DeliveryError(type(exc).__name__) from None

    # -- bucle ------------------------------------------------------------------
    def run(self, stop: threading.Event, *, workers: int = 4, note: Callable[[dict], None] = lambda _r: None) -> None:
        """Cada fuente en su turno: una lenta no frena a las demás ni se pisa a sí misma."""
        busy: set[str] = set()

        def one(id: str) -> None:
            try:
                note(self.poll(id))
            except Exception as exc:  # noqa: BLE001
                log.error("%s: %s", id, type(exc).__name__)
                self._set(id, next_at=iso(self._now() + timedelta(minutes=5)))
            finally:
                busy.discard(id)

        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="novedades") as pool:
            while not stop.is_set():
                for id in self.due():
                    if id not in busy:
                        busy.add(id)
                        pool.submit(one, id)
                stop.wait(5)


_GENERIC = {"grupo", "mail", "whatsapp", "reunion", "resumen", "escribio", "mando", "nienfos", "con", "del", "los", "las", "una", "que", "por", "para"}


def _names(text: str) -> set[str]:
    return {w for w in plain(text).replace(":", " ").replace(",", " ").split() if len(w) > 2 and w not in _GENERIC}


class DeliveryError(Exception):
    pass


def _chunks(values: list, size: int = 500):
    for start in range(0, len(values), size):
        yield values[start:start + size]
