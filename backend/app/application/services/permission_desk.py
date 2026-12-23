"""Lo que un agente pidió y espera a Bruno, junto en un lugar: permisos, preguntas y planes, de este Bridge y de los otros.

Mira cada pocos segundos qué ejecuciones están esperando, avisa al teléfono en el momento y manda la respuesta de Bruno a la máquina
donde corre. **Nunca concede nada**: Permitir sale sólo de un toque de Bruno. Si nadie contesta un permiso de un trabajo mandado a
ejecutar, `DelegationService` le dice al agente que siga con otra parte; acá queda anotado qué fue.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

WAITING, ANSWERED, SKIPPED, GONE = "espera", "contestado", "siguio_sin_permiso", "vencido"
KEEP = timedelta(days=30)
INFORM = timedelta(hours=24)

# Marcas por reglas fijas, sin modelo: orientan a Bruno, no deciden nada.
MARKS = (
    ("borra archivos", r"\brm\b|\brmdir\b|\bunlink\b|\bshred\b|-delete\b|\bgit\s+clean\b|\brmtree\b|\btruncate\b"),
    ("borra datos", r"\bdrop\s+(?:table|database)\b|\bdelete\s+from\b|\bd1\s+delete\b|\br2\s+object\s+delete\b"),
    ("publica", r"\bdeploy\b|\bpublish\b|\bgit\s+push\b|\brollback\b"),
    ("producción", r"\bprod(?:uction|uccion|ucción)?\b|\bbridgeprod\b"),
    ("manda algo afuera", r"\bcurl\b[^|;&]*(?:-X\s*(?:POST|PUT|PATCH|DELETE)|--data|-d\s|--form|-F\s)|\bsendmail\b|\bscp\b|\brsync\b[^|;&]*:"),
    ("cambia accesos", r"\bsudo\b|\bchmod\b|\bchown\b|\bsecret\s+put\b|\blaunchctl\b|\bsystemctl\b"),
)


def marks(tool: str | None, data: dict) -> list[str]:
    text = " ".join(str(v) for v in (data or {}).values() if isinstance(v, str)) if tool != "Bash" else str((data or {}).get("command") or "")
    return [name for name, rule in MARKS if re.search(rule, text, re.I)]


def ask_key(host: str, job_id: str, request_id: str) -> str:
    return hashlib.sha256(f"{host}|{job_id}|{request_id}".encode()).hexdigest()[:32]


def ask_for_push(state_path: str | None, key: str) -> dict | None:
    """El texto del aviso, sólo si ese pedido sigue esperando."""
    path = Path(state_path or "").parent / "permisos.sqlite3"
    if not state_path or not path.exists():
        return None
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM asks WHERE key=? AND state=?", (key, WAITING)).fetchone()
    return dict(row) if row else None


class PermissionDesk:
    def __init__(self, *, path: Path, waiting: Callable[[], list[dict]], respond: Callable[[str, str, dict], bool], about: Callable[[str], dict] = lambda _s: {},
                 sources: Callable[[], list] = list, notify: Callable[[dict], None] = lambda _a: None, forget: Callable[[str], None] = lambda _k: None,
                 quiet: Callable[[datetime], bool] = lambda _n: False, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._waiting, self._respond, self._about, self._sources = waiting, respond, about, sources
        self._notify, self._forget, self._quiet, self._now = notify, forget, quiet, now
        self._lock = threading.RLock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, timeout=10, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        path.chmod(0o600)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS asks(key TEXT PRIMARY KEY, host TEXT, label TEXT, job TEXT, request TEXT, session TEXT, project TEXT, chat TEXT,"
            " role TEXT, automatic INTEGER, card TEXT, marks TEXT, since TEXT, notified TEXT, state TEXT, ended TEXT)")

    # -- mirar ---------------------------------------------------------------------
    def tick(self) -> None:
        """Una pasada: lo nuevo se avisa, lo que ya no espera deja de mostrarse."""
        self._sync("", "", self._waiting())
        self._ring()  # Lo de acá no espera a que conteste otra máquina.
        for team in self._sources():
            try:
                found = team.waiting()
            except Exception as exc:  # noqa: BLE001 - sin conexión no se sabe: lo que había queda como estaba.
                log.debug("permisos de %s: %s", team.label, type(exc).__name__)
                continue
            self._sync(team.host, team.label, found, getattr(team, "informed", list))
        self._ring()
        self._db.execute("DELETE FROM asks WHERE state<>? AND ended<?", (WAITING, (self._now() - KEEP).isoformat()))

    def _sync(self, host: str, label: str, cards: list[dict], informed: Callable[[], list[dict]] = list) -> None:
        live = set()
        # Afuera del candado: el tablero de ejecuciones tiene el suyo y también avisa acá.
        known = {r["key"] for r in self._db.execute("SELECT key FROM asks")}
        abouts = {c["session_id"]: self._about(c["session_id"]) for c in cards
                  if not host and any(ask_key("", c["job_id"], p["request_id"]) not in known for p in c["pending"])}
        with self._lock:
            now = self._now()
            for card in cards:
                for pending in card["pending"]:
                    key = ask_key(host, card["job_id"], pending["request_id"])
                    live.add(key)
                    if self._db.execute("SELECT 1 FROM asks WHERE key=?", (key,)).fetchone():
                        continue
                    about = abouts.get(card["session_id"]) or {}
                    automatic = bool(about.get("automatic"))
                    ask = {"key": key, "host": host, "label": label, "job": card["job_id"], "request": pending["request_id"], "session": card["session_id"],
                           "project": about.get("project") or card["workspace_name"], "chat": card["session_title"], "role": about.get("role_id") or card.get("role") or "",
                           "automatic": int(automatic), "card": json.dumps(pending, ensure_ascii=False), "marks": json.dumps(marks(pending.get("tool_name"), pending.get("input") or {})),
                           "since": now.isoformat(), "notified": None, "state": WAITING, "ended": None}
                    self._db.execute(f"INSERT INTO asks({','.join(ask)}) VALUES({','.join('?' * len(ask))})", tuple(ask.values()))
            gone = [r["key"] for r in self._db.execute("SELECT key FROM asks WHERE host=? AND state=?", (host, WAITING)) if r["key"] not in live]
        if not gone:
            return
        # Allá pudo terminar porque lo contestó Bruno o porque nadie contestó: esto último se le cuenta.
        try:
            skipped = {ask_key(host, i["job_id"], i["interaction"]["request_id"]) for i in informed()} if host else set()
        except Exception as exc:  # noqa: BLE001 - no saber por qué terminó no puede dejarlo en pantalla.
            log.debug("permisos de %s: %s", label, type(exc).__name__)
            skipped = set()
        with self._lock:
            for key in gone:
                self._close(key, SKIPPED if key in skipped else GONE)

    def _ring(self) -> None:
        """Avisa lo que todavía no se avisó: si falló se reintenta, y lo automático de la noche suena a la mañana."""
        with self._lock:
            rows = [dict(r) for r in self._db.execute("SELECT * FROM asks WHERE state=? AND notified IS NULL ORDER BY since", (WAITING,))]
        now = self._now()
        for ask in rows:
            if ask["automatic"] and self._quiet(now):
                continue
            try:
                self._notify(ask)
            except Exception:  # noqa: BLE001
                log.warning("no pude avisar un permiso; reintento", exc_info=True)
                continue
            with self._lock:
                self._db.execute("UPDATE asks SET notified=? WHERE key=?", (now.isoformat(), ask["key"]))

    def _close(self, key: str, state: str) -> None:
        self._db.execute("UPDATE asks SET state=?, ended=? WHERE key=? AND state=?", (state, self._now().isoformat(), key, WAITING))
        self._forget(key)

    def skipped(self, job_id: str, request_id: str) -> None:
        """Nadie contestó y el agente siguió con otra parte, sin ese permiso."""
        with self._lock:
            self._close(ask_key("", job_id, request_id), SKIPPED)

    # -- mostrar y contestar -------------------------------------------------------
    @staticmethod
    def _public(row: sqlite3.Row, now: datetime) -> dict:
        card = json.loads(row["card"])
        since = datetime.fromisoformat(row["since"])
        return {"id": row["key"], "job_id": row["job"], "project": row["project"], "chat": row["chat"], "role": row["role"], "origin_label": row["label"] or None,
                "session_id": row["session"], "local": not row["host"], "automatic": bool(row["automatic"]), "state": row["state"], "since": row["since"], "ended": row["ended"],
                "waiting_seconds": max(0, int((now - since).total_seconds())), "marks": json.loads(row["marks"]),
                "description": str((card.get("input") or {}).get("description") or "") or card.get("title") or "", "interaction": card}

    def view(self) -> dict:
        now = self._now()
        with self._lock:
            waiting = self._db.execute("SELECT * FROM asks WHERE state=? ORDER BY since", (WAITING,)).fetchall()
            told = self._db.execute("SELECT * FROM asks WHERE state=? AND ended>? ORDER BY ended DESC LIMIT 20", (SKIPPED, (now - INFORM).isoformat())).fetchall()
        return {"esperan": [self._public(r, now) for r in waiting], "informados": [self._public(r, now) for r in told]}

    def answer(self, key: str, decision: dict) -> bool:
        """Lo que tocó Bruno, a la máquina donde corre. ``False`` si ese pedido ya no esperaba."""
        with self._lock:
            row = self._db.execute("SELECT * FROM asks WHERE key=?", (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        if row["state"] != WAITING:
            return False
        if row["host"]:
            team = next((t for t in self._sources() if t.host == row["host"]), None)
            if team is None:
                raise ValueError(f"La {row['label']} ya no está configurada.")
            done = team.answer(row["job"], row["request"], decision)
        else:
            try:
                done = self._respond(row["job"], row["request"], decision)
            except LookupError:
                done = False
        with self._lock:
            self._close(key, ANSWERED if done else GONE)
        return done
