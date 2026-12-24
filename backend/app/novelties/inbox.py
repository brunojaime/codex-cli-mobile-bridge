"""La bandeja: qué se cuenta, cuándo y cuántas veces. No lee fuentes ni usa modelo.

- urgente: enseguida, a cualquier hora. normal: agrupado por rol. registro: sólo si Bruno pregunta.
- De 22 a 8 no suena nada que no sea urgente; a las 8 el Encargado hace un resumen (pasó, falta, viene).
- Lo contado no se repite. «De esto no me avises más» y «avisame siempre» se guardan por tema.
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from backend.app.novelties.dates import ART, friendly
from backend.app.novelties.detector import private_db, utcnow
from backend.app.novelties.drafts import MAIL
from backend.app.novelties.model import COMING, FACTS, LEVELS, LOG, MISSING, NORMAL, URGENT, clean, iso

ROLES = ("encargado", "vendedora", "tesorero", "ingeniera")
NEVER, ALWAYS, USUAL = "nunca", "siempre", "normal"
GATHER, BETWEEN = timedelta(minutes=10), timedelta(minutes=45)
WAKE, SLEEP, DIGEST_UNTIL = 8, 22, 14
SHOW = 8
DAILY_CAP = 12
ASKS = "cierres:preguntas"  # Tema de lo que parece hecho y espera que Bruno diga.

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(uid TEXT PRIMARY KEY, source TEXT NOT NULL, role TEXT NOT NULL, level TEXT NOT NULL, topic TEXT NOT NULL,
  title TEXT NOT NULL, detail TEXT NOT NULL, at TEXT, created TEXT NOT NULL, told_at TEXT, notice TEXT, always INTEGER NOT NULL DEFAULT 0,
  fact TEXT, verified INTEGER NOT NULL DEFAULT 0, suspicious INTEGER NOT NULL DEFAULT 0, proposal TEXT, answer TEXT, result TEXT, about TEXT);
CREATE INDEX IF NOT EXISTS untold ON items(told_at, level);
CREATE TABLE IF NOT EXISTS members(uid TEXT PRIMARY KEY, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS open(key TEXT PRIMARY KEY, source TEXT NOT NULL, role TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
  due TEXT, since TEXT NOT NULL, told_at TEXT);
CREATE TABLE IF NOT EXISTS prefs(topic TEXT PRIMARY KEY, value TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class BadNews(ValueError):
    """Lo que llegó no tiene la forma acordada."""


def _text(value, limit: int) -> str:
    # Se limpia otra vez: la bandeja no confía en quien entrega.
    return clean(value if isinstance(value, str) else "", limit)


class Inbox:
    def __init__(self, path: Path, notify: Callable[[dict], None], *, now: Callable[[], datetime] = utcnow,
                 act: Callable[[dict], dict | None] = lambda _item: None,
                 learn: Callable[[str, dict], dict | None] = lambda _source, _row: None, cap: Callable[[], int] = lambda: DAILY_CAP,
                 offer: Callable[[dict], bool] = lambda _proposal: True, settled: Callable[[], set[tuple[str, str]]] = set,
                 owner: Callable[..., str] = lambda role, **_: role) -> None:
        # ``owner``: de quién es el tema (docs/duenos.md). Quien entrega propone un rol según la fuente; manda la app o el cliente.
        self._owner = owner
        # ``offer``: si esta máquina puede ofrecer esa propuesta (un correo, sólo donde se pueden preparar correos).
        # ``settled``: pendientes (clave, título) que ya se comprobó que están: no se listan. Si el pendiente cambia, vuelve solo.
        self._settled = settled
        # ``cap``: cuántos avisos comunes por día. Pasado el tope, lo que no es urgente espera al resumen de la mañana siguiente.
        self._cap, self._offer = cap, offer
        self._db = private_db(path, SCHEMA)
        # ``learn``: la memoria mira cada novedad nueva; puede sumarle una línea («detail») o cambiar si se avisa («level»).
        self._notify, self._now, self._act, self._learn = notify, now, act, learn
        self._lock = threading.RLock()

    # -- entra ------------------------------------------------------------------
    def receive(self, body: dict) -> dict:
        source, rows, opened = body.get("source"), body.get("items"), body.get("open")
        if not isinstance(source, str) or not source.isidentifier() or not isinstance(rows, list) or not (opened is None or isinstance(opened, list)):
            raise BadNews("Formato de novedades inválido.")
        new = 0
        with self._lock:
            for row in rows:
                new += self._add(source, row)
            if opened is not None:
                self._replace_open(source, opened)
        return {"nuevas": new}

    def _add(self, source: str, row: dict) -> int:
        try:
            members = [str(m)[:64] for m in (row.get("members") or [row["uid"]])]
            if row["role"] not in ROLES or row["level"] not in LEVELS or not row["title"]:
                raise BadNews("Rol o nivel desconocido.")
        except (KeyError, TypeError, AttributeError):
            raise BadNews("Novedad incompleta.") from None
        now = iso(self._now())
        known = {r[0] for m in members for r in self._db.execute("SELECT uid FROM members WHERE uid=?", (m,))}
        if known >= set(members):
            return 0
        topic = _text(row.get("topic"), 80) or source
        pref = self._pref(topic, source)
        level = LOG if pref == NEVER else NORMAL if pref == ALWAYS and row["level"] == LOG else row["level"]
        proposal = row.get("proposal") if isinstance(row.get("proposal"), dict) and not row.get("suspicious") else None
        if proposal and not self._offer(proposal):
            proposal = None
        learned = {}
        if not row.get("suspicious"):
            try:
                learned = self._learn(source, row) or {}
            except Exception:  # noqa: BLE001 - la memoria nunca frena un aviso.
                learned = {}
        if learned.get("level") in LEVELS and pref != NEVER:
            level = learned["level"]
        item = {
            "uid": str(row["uid"])[:64], "source": source, "role": self._whose(row, source), "level": level, "topic": topic, "title": _text(row["title"], 200),
            "detail": _text(" ".join(t for t in (row.get("detail"), learned.get("detail")) if isinstance(t, str) and t), 420), "at": row.get("at") if isinstance(row.get("at"), str) else None, "created": now,
            "always": int(pref == ALWAYS), "fact": row.get("fact") if row.get("fact") in FACTS else None, "verified": int(row.get("verified") is True),
            "suspicious": int(bool(row.get("suspicious"))), "proposal": json.dumps(proposal, ensure_ascii=False) if proposal else None,
            "about": str(row["about"])[:64] if row.get("about") else None}
        self._db.execute("BEGIN IMMEDIATE")
        try:
            self._db.execute(f"INSERT OR IGNORE INTO items({','.join(item)}) VALUES({','.join('?' * len(item))})", tuple(item.values()))
            self._db.executemany("INSERT OR IGNORE INTO members VALUES(?,?)", [(m, now) for m in members])
            self._db.execute("COMMIT")
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        done = self._act(self.item(item["uid"])) if pref != NEVER else None
        if done and done.get("proposal"):
            self._db.execute("UPDATE items SET proposal=? WHERE uid=?", (json.dumps(done["proposal"], ensure_ascii=False), item["uid"]))
        elif done:
            # Ya lo hizo: se cuenta con lo que hizo, aunque la noticia sola fuera de registro.
            self._db.execute("UPDATE items SET detail=?, result=?, answer='hecho', level=CASE level WHEN ? THEN ? ELSE level END WHERE uid=?",
                             (_text(" ".join(t for t in (done["detail"], learned.get("detail")) if isinstance(t, str) and t), 420),
                              json.dumps(done, ensure_ascii=False), LOG, NORMAL, item["uid"]))
        return 1

    def _whose(self, row: dict, source: str) -> str:
        if source == "bridge":
            return row["role"]  # Una ejecución ya viene con su dueño.
        return self._owner(row["role"], app=_text(row.get("app"), 80) or None, title=_text(row.get("title"), 200))

    def reassign(self) -> int:
        """Lo que todavía no se contó y los pendientes abiertos pasan a su dueño. Nada se vuelve a contar."""
        moved = 0
        with self._lock:
            for table, key, where in (("items", "uid", "told_at IS NULL"), ("open", "key", "1")):
                for r in self._db.execute(f"SELECT {key} AS id, source, role, title FROM {table} WHERE {where}").fetchall():
                    if (role := self._whose(dict(r), r["source"])) != r["role"]:
                        self._db.execute(f"UPDATE {table} SET role=? WHERE {key}=?", (role, r["id"]))
                        moved += 1
        return moved

    def _replace_open(self, source: str, rows: list[dict]) -> None:
        now, keys = iso(self._now()), []
        for o in rows:
            if o.get("role") not in ROLES or o.get("kind") not in (MISSING, COMING):
                raise BadNews("Pendiente incompleto.")
            keys.append(str(o["key"])[:64])
            self._db.execute("INSERT INTO open VALUES(?,?,?,?,?,?,?,NULL) ON CONFLICT(key) DO UPDATE SET title=excluded.title, due=excluded.due, "
                             "role=excluded.role, kind=excluded.kind",
                             (keys[-1], source, self._whose(o, source), o["kind"], _text(o.get("title"), 200), o.get("due") if isinstance(o.get("due"), str) else None, now))
        marks = ",".join("?" * len(keys))
        self._db.execute(f"DELETE FROM open WHERE source=? AND key NOT IN ({marks})", (source, *keys))

    # -- preferencias -------------------------------------------------------------
    def _pref(self, topic: str, source: str) -> str:
        for key in (topic, source):
            row = self._db.execute("SELECT value FROM prefs WHERE topic=?", (key,)).fetchone()
            if row:
                return row[0]
        return USUAL

    def prefer(self, topic: str, value: str) -> dict:
        topic = _text(topic, 80)
        if value not in (NEVER, ALWAYS, USUAL) or not topic:
            raise BadNews("Se puede: nunca, siempre o normal.")
        with self._lock:
            if value == USUAL:
                self._db.execute("DELETE FROM prefs WHERE topic=?", (topic,))
            else:
                self._db.execute("INSERT OR REPLACE INTO prefs VALUES(?,?,?)", (topic, value, iso(self._now())))
            if value == NEVER:
                self._db.execute("UPDATE items SET told_at=? WHERE told_at IS NULL AND (topic=? OR source=?)", (iso(self._now()), topic, topic))
        return self.preferences()

    def preferences(self) -> dict:
        with self._lock:
            return {r["topic"]: r["value"] for r in self._db.execute("SELECT * FROM prefs ORDER BY topic")}

    # -- sale -------------------------------------------------------------------
    def tick(self) -> list[dict]:
        """Avisa lo que corresponde ahora. Si no se pudo entregar el aviso, queda para la próxima."""
        with self._lock:
            now = self._now()
            here = now.astimezone(ART)
            out = [self._tell(role, self._untold(role, URGENT), URGENT, now) for role in ROLES]
            if WAKE <= here.hour < SLEEP:
                if self._meta("resumen") != here.date().isoformat():
                    if here.hour < DIGEST_UNTIL:
                        out.append(self._digest(here, now))
                    self._meta("resumen", here.date().isoformat())
                for role in ROLES:
                    rows = self._untold(role, NORMAL)
                    if not rows or self._count(here) >= self._cap():
                        continue
                    last = self._meta(f"aviso:{role}")
                    waited = now - datetime.fromisoformat(rows[0]["created"]) >= GATHER
                    spaced = last is None or now - datetime.fromisoformat(last) >= BETWEEN
                    if (waited and spaced) or any(r["always"] for r in rows):
                        out.append(self._tell(role, rows, NORMAL, now))
            self._clean(now)
            return [n for n in out if n]

    def _untold(self, role: str, level: str) -> list:
        return self._db.execute("SELECT * FROM items WHERE told_at IS NULL AND role=? AND level=? ORDER BY created, rowid", (role, level)).fetchall()

    def _tell(self, role: str, rows: list, level: str, now: datetime) -> dict | None:
        if not rows:
            return None
        news, asks = [self._line(r) for r in rows if r["topic"] != ASKS], self._asks(rows)
        notice = {"id": _notice_id([r["uid"] for r in rows]), "role": role, "level": level, "digest": False, "count": len(rows),
                  "summary": _join([r["title"] for r in rows]), "content": "\n\n".join(b for b in (_list(news, 20), asks) if b),
                  "items": [r["uid"] for r in rows], "drafts": _drafts(rows)}
        self._send(notice, now)
        if level == NORMAL:
            self._meta(f"aviso:{role}", iso(now))
            here = now.astimezone(ART)
            self._meta("avisos", f"{here.date().isoformat()}|{self._count(here) + 1}")
        return notice

    def _count(self, here: datetime) -> int:
        day, _, count = (self._meta("avisos") or "|0").partition("|")
        return int(count) if day == here.date().isoformat() else 0

    def _digest(self, here: datetime, now: datetime) -> dict | None:
        news = [r for role in ROLES for r in self._untold(role, NORMAL)]
        muted = {t for t, v in self.preferences().items() if v == NEVER}
        said, settled = {r["about"] for r in news}, self._settled()
        opened = [r for r in self._db.execute("SELECT * FROM open ORDER BY due IS NULL, due, since")
                  if r["source"] not in muted and r["key"] not in muted and (r["key"], r["title"]) not in settled]
        missing = [r for r in opened if r["kind"] == MISSING]
        fresh, old = [r for r in missing if not r["told_at"] and r["key"] not in said], [r for r in missing if r["told_at"]]
        coming = [r for r in opened if r["kind"] == COMING and r["key"] not in said]
        if not news and not fresh and not coming:
            return None  # Sólo sigue faltando lo mismo de ayer: no hay nada para contar.
        blocks = []
        if happened := [self._line(r) for r in news if r["topic"] != ASKS]:
            blocks.append("Pasó:\n" + _list(happened, 12))
        if asks := self._asks(news):
            blocks.append(asks)
        if fresh:
            blocks.append("Falta:\n" + _list([f"- {r['title']}. [{r['key']}]" for r in fresh], SHOW))
        if old:
            blocks.append(f"Siguen igual que ayer: {len(old)}, por ejemplo {_join([r['title'] for r in old[:2]])}.")
        if coming:
            blocks.append("Viene:\n" + _list([f"- {r['title']}. [{r['key']}]" for r in coming], SHOW))
        notice = {"id": _notice_id([f"resumen {here.date()}"]), "role": "encargado", "level": NORMAL, "digest": True, "count": len(news),
                  "summary": _join([r["title"] for r in (news or fresh or coming)]), "content": "\n\n".join(blocks), "items": [r["uid"] for r in news],
                  "drafts": _drafts(news)}
        self._send(notice, now)
        self._db.executemany("UPDATE open SET told_at=? WHERE key=?", [(iso(now), r["key"]) for r in missing if not r["told_at"]])
        return notice

    def _send(self, notice: dict, now: datetime) -> None:
        notice |= {k: friendly(notice[k], now) for k in ("summary", "content")}
        self._notify(notice)
        self._db.executemany("UPDATE items SET told_at=?, notice=? WHERE uid=?", [(iso(now), notice["id"], u) for u in notice["items"]])

    def _asks(self, rows: list) -> str:
        """Lo que parece ya hecho va junto y entero: es una sola pregunta con su lista."""
        lines = [self._line(r) for r in rows if r["topic"] == ASKS]
        return "Parece que esto ya está; preguntale todo junto cuáles doy por cumplidos:\n" + "\n".join(lines) if lines else ""

    @staticmethod
    def _line(r) -> str:
        """Una línea para el rol. El identificador entre corchetes sirve para confirmar, deshacer o cambiar el aviso."""
        text = f"- {r['title']}" + (f": {r['detail']}" if r["detail"] else "")
        p = json.loads(r["proposal"]) if r["proposal"] else None
        if r["answer"] == "hecho":
            text += " (Ya lo hice; se puede deshacer.)" if json.loads(r["result"] or "{}").get("undo") else " (Ya lo hice.)"
        elif p and p.get("type") == "evento":
            text += f" (Propuesta: agendar {_when(p['start'])}.)" if p.get("start") else " (Habla de reunirse; falta día y hora.)"
        elif p and p.get("type") == "retomar":
            text += " (Propuesta: seguir con lo que esperaba esto.)"
        elif p and p.get("type") == MAIL and not r["answer"]:
            text += " (Ya dejé escrito un correo para que lo apruebes.)"
        return f"{text} [{r['uid']}]"

    # -- consultas y respuestas -----------------------------------------------------
    def item(self, uid: str) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM items WHERE uid=?", (uid,)).fetchone()
            return None if r is None else {**dict(r), "proposal": json.loads(r["proposal"]) if r["proposal"] else None,
                                           "result": json.loads(r["result"]) if r["result"] else None}

    def still(self, covers: list[list[str]]) -> bool:
        """Lo que cuenta un borrador sigue exactamente igual en la fuente: nadie contestó ni cambió la fecha."""
        with self._lock:
            return bool(covers) and all((row := self._db.execute("SELECT title FROM open WHERE key=?", (key,)).fetchone()) is not None
                                        and row["title"] == _text(title, 200) for key, title in covers)

    def drafts(self, *, hours: int = 48) -> list[dict]:
        """Los avisos ya contados con un correo que Bruno todavía no aprobó ni descartó, del más viejo al más nuevo."""
        since = iso(self._now() - timedelta(hours=hours))
        with self._lock:
            rows = self._db.execute("SELECT uid FROM items WHERE proposal IS NOT NULL AND answer IS NULL AND told_at>=? ORDER BY told_at, created, rowid",
                                    (since,)).fetchall()
            return [i for i in (self.item(r["uid"]) for r in rows) if i["proposal"].get("type") == MAIL]

    def answer(self, uid: str, value: str, *, detail: str | None = None, result: dict | None = None) -> dict | None:
        with self._lock:
            self._db.execute("UPDATE items SET answer=?, detail=COALESCE(?, detail), result=COALESCE(?, result), told_at=COALESCE(told_at, ?) WHERE uid=?",
                             (value, _text(detail, 260) if detail else None, json.dumps(result, ensure_ascii=False) if result else None, iso(self._now()), uid))
            return self.item(uid)

    def keep(self, source: str, uids: set[str]) -> None:
        """De esa fuente, lo que todavía no se contó y ya no corresponde, no se cuenta."""
        with self._lock:
            rows = [r["uid"] for r in self._db.execute("SELECT uid FROM items WHERE source=? AND told_at IS NULL", (source,))]
            self._db.executemany("UPDATE items SET told_at=?, answer=COALESCE(answer, 'ya no corresponde') WHERE uid=?",
                                 [(iso(self._now()), u) for u in rows if u not in uids])

    def drop(self, about: str) -> None:
        """Los avisos de ese pendiente que todavía no se contaron ya no salen."""
        with self._lock:
            self._db.execute("UPDATE items SET told_at=?, answer=COALESCE(answer, 'ya no corresponde') WHERE about=? AND told_at IS NULL", (iso(self._now()), about))

    def view(self, *, role: str | None = None, hours: int = 24, log: bool = False, limit: int = 100) -> dict:
        since, say = iso(self._now() - timedelta(hours=hours)), lambda text: friendly(text, self._now())
        with self._lock:
            rows = self._db.execute("SELECT * FROM items WHERE created>=? AND (? IS NULL OR role=?) AND (? OR level<>?) ORDER BY created DESC LIMIT ?",
                                    (since, role, role, int(log), LOG, max(1, min(int(limit), 5000)))).fetchall()
            opened = self._db.execute("SELECT * FROM open WHERE (? IS NULL OR role=?) ORDER BY due IS NULL, due, since LIMIT 60", (role, role)).fetchall()
            settled = self._settled()
            opened = [r for r in opened if (r["key"], r["title"]) not in settled]
            hidden = self._db.execute("SELECT count(*) FROM items WHERE created>=? AND (? IS NULL OR role=?) AND level=?", (since, role, role, LOG)).fetchone()[0]
        return {
            "paso": [{"id": r["uid"], "fuente": r["source"], "tema": r["topic"], "rol": r["role"], "nivel": r["level"], "que": say(r["title"]), "detalle": say(r["detail"]),
                      "propuesta": json.loads(r["proposal"]) if r["proposal"] and not r["answer"] else None, "respuesta": r["answer"],
                      "hora": r["at"] or r["created"], "contada": bool(r["told_at"]), "sospechosa": bool(r["suspicious"])} for r in rows],
            "solo_registro": 0 if log else hidden,
            "falta": [{"id": r["key"], "que": say(r["title"]), "rol": r["role"], "desde": r["since"]} for r in opened if r["kind"] == MISSING],
            "viene": [{"id": r["key"], "que": say(r["title"]), "rol": r["role"], "cuando": r["due"]} for r in opened if r["kind"] == COMING],
            "preferencias": self.preferences()}

    # -- varios -------------------------------------------------------------------
    def _meta(self, key: str, value: str | None = None) -> str | None:
        if value is not None:
            self._db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, value))
            return value
        row = self._db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def _clean(self, now: datetime) -> None:
        today = now.date().isoformat()
        if self._meta("limpieza") == today:
            return
        self._db.execute("UPDATE items SET detail='', proposal=NULL WHERE created<?", (iso(now - timedelta(days=7)),))
        self._db.execute("DELETE FROM items WHERE created<?", (iso(now - timedelta(days=60)),))
        self._db.execute("DELETE FROM members WHERE at<?", (iso(now - timedelta(days=130)),))
        self._meta("limpieza", today)


def _notice_id(uids: list[str]) -> str:
    return "n" + hashlib.sha256("|".join(sorted(uids)).encode()).hexdigest()[:11]


def _drafts(rows: list) -> int:
    """Cuántos correos listos trae el aviso."""
    return sum(json.loads(r["proposal"]).get("type") == MAIL for r in rows if r["proposal"] and not r["answer"])


def _list(lines: list[str], show: int) -> str:
    return "\n".join(lines[:show]) + (f"\n- Y {len(lines) - show} más." if len(lines) > show else "")


def _join(titles: list[str]) -> str:
    more = len(titles) - 2
    return " · ".join(titles[:2]) + (f" · y {more} más" if more > 0 else "")


def _when(start: str) -> str:
    at = datetime.fromisoformat(start).astimezone(ART)
    return f"el {'lunes martes miércoles jueves viernes sábado domingo'.split()[at.weekday()]} {at.day}/{at.month} a las {at:%H:%M}"
