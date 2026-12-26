"""La libreta de testers, qué apps ya se avisaron y la cola de mensajes. Un archivo privado que comparten el Bridge y el servicio.

Reglas que valen siempre, venga de donde venga el pedido:
- una persona recibe cada app una sola vez, aunque haya versiones nuevas, reinicios o se la borre y vuelva a cargar;
- en modo «bruno» no se anota ni sale nada para otra persona;
- lo que ya estaba publicado antes de empezar («anterior») no se avisa nunca.
"""
from __future__ import annotations

import hashlib
import json
import re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from uuid import uuid4

from backend.app.novelties.detector import private_db
from backend.app.testers.phone import BadPhone, normalize, pretty

ONLY_BRUNO, EVERYONE = "bruno", "todos"
OWNER = "bruno"
BEFORE = {"com.nienfos.polobarber": "Polo Barber", "com.nienfos.rd": "RD HSE", "com.nienfos.sea": "SEA"}
WAITING, TOLD, OLD = "espera", "avisada", "anterior"
PENDING, SENDING, SENT, REACHED, FAILED, UNSURE = "pendiente", "enviando", "enviado", "entregado", "fallido", "incierto"
EMAIL = re.compile(r"[^\s@,;<>\"']+@[^\s@,;<>\"']+\.[^\s@,;<>\"'.]{2,}")

SCHEMA = """
CREATE TABLE IF NOT EXISTS testers(id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE, phone TEXT UNIQUE, paused INTEGER NOT NULL DEFAULT 0,
  created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS dropped(email TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS apps(package TEXT PRIMARY KEY, name TEXT NOT NULL, state TEXT NOT NULL, play TEXT, seen TEXT, told TEXT, checked TEXT);
CREATE TABLE IF NOT EXISTS deliveries(id TEXT PRIMARY KEY, package TEXT NOT NULL, tester TEXT NOT NULL, person TEXT NOT NULL, status TEXT NOT NULL,
  error TEXT, asked TEXT NOT NULL, at TEXT, next TEXT, tries INTEGER NOT NULL DEFAULT 0, retry INTEGER NOT NULL DEFAULT 0, by_bruno INTEGER NOT NULL DEFAULT 0,
  UNIQUE(package, tester));
CREATE UNIQUE INDEX IF NOT EXISTS once ON deliveries(package, person);
CREATE TABLE IF NOT EXISTS notices(uid TEXT PRIMARY KEY, body TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Refused(ValueError):
    """No se puede; el motivo es para mostrarle a Bruno."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(at: datetime) -> str:
    return at.astimezone(timezone.utc).isoformat(timespec="seconds")


def person(package: str, phone: str) -> str:
    return hashlib.sha256(f"{package}\0{phone}".encode()).hexdigest()


def google_list(path: Path) -> list[str] | None:
    """Los correos de la lista común de Google Play. ``None`` si no se puede leer: ahí no se afirma que falte nadie."""
    try:
        found = re.search(r"^NIENFOS_TESTERS=(.*)$", path.read_text(encoding="utf-8"), re.MULTILINE)
    except OSError:
        return None
    mails = [m.lower() for m in re.split(r"[\s,;\"']+", found.group(1)) if EMAIL.fullmatch(m)] if found else []
    return list(dict.fromkeys(mails)) or None


class Book:
    def __init__(self, path: Path, *, emails=lambda: None, owner_email: str = "", now=utcnow) -> None:
        self._db, self._lock, self._now, self._emails = private_db(path, SCHEMA), RLock(), now, emails
        with self._write() as db:
            for package, name in BEFORE.items():
                db.execute("INSERT INTO apps(package,name,state) VALUES(?,?,?) ON CONFLICT(package) DO UPDATE SET state=excluded.state", (package, name, OLD))
            db.execute("INSERT OR IGNORE INTO testers(id,name,email,created) VALUES(?,?,?,?)", (OWNER, "Bruno Jaime", owner_email.lower() or None, iso(now())))
            db.execute("INSERT OR IGNORE INTO meta VALUES('mode',?)", (ONLY_BRUNO,))

    @contextmanager
    def _write(self):
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")  # También frena al otro proceso.
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def _rows(self, sql: str, *args) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def meta(self, key: str) -> str | None:
        rows = self._rows("SELECT value FROM meta WHERE key=?", key)
        return rows[0]["value"] if rows else None

    def note(self, key: str, value: str) -> None:
        with self._write() as db:
            db.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    @property
    def mode(self) -> str:
        return EVERYONE if self.meta("mode") == EVERYONE else ONLY_BRUNO

    # -- personas ----------------------------------------------------------------------------------
    def bring(self) -> int:
        """Suma los correos de la lista de Google que falten, sin celular. Lo que Bruno quitó no vuelve solo."""
        mails = self._emails() or []
        with self._write() as db:
            before = db.total_changes
            for mail in mails:
                db.execute("INSERT OR IGNORE INTO testers(id,name,email,created) SELECT ?,'',?,? WHERE NOT EXISTS(SELECT 1 FROM dropped WHERE email=?)",
                           (uuid4().hex, mail, iso(self._now()), mail))
            return db.total_changes - before

    def know_owner(self, phone: str) -> None:
        """El número de Bruno lo dice el servicio de WhatsApp: no se escribe en el código ni en la configuración."""
        with self._write() as db:
            db.execute("UPDATE testers SET phone=NULL WHERE phone=? AND id<>?", (phone, OWNER))
            db.execute("UPDATE testers SET phone=? WHERE id=?", (phone, OWNER))

    def _clean(self, db, id: str | None, body: dict) -> dict:
        out: dict = {}
        if "name" in body:
            out["name"] = " ".join(str(body["name"] or "").split())[:60]
        if "email" in body:
            mail = str(body["email"] or "").strip().lower()
            if not EMAIL.fullmatch(mail) or len(mail) > 120:
                raise Refused("Revisá el correo de Google.")
            if db.execute("SELECT 1 FROM testers WHERE email=? AND id IS NOT ?", (mail, id)).fetchone():
                raise Refused("Ese correo ya está en la lista.")
            out["email"] = mail
        if "phone" in body:
            raw = str(body["phone"] or "").strip()
            try:
                out["phone"] = normalize(raw) if raw else None
            except BadPhone as exc:
                raise Refused(str(exc)) from None
            twin = out["phone"] and db.execute("SELECT name,email FROM testers WHERE phone=? AND id IS NOT ?", (out["phone"], id)).fetchone()
            if twin:
                raise Refused(f"Ese celular ya es de {twin['name'] or twin['email']}.")
        if "paused" in body:
            out["paused"] = int(bool(body["paused"]))
        return out

    def add(self, body: dict) -> str:
        with self._write() as db:
            row = self._clean(db, None, {"name": "", "email": "", "phone": "", **body, "paused": False})
            if not row["name"]:
                raise Refused("Falta el nombre.")
            if not row["phone"]:
                raise Refused("Falta el celular.")
            id = uuid4().hex
            db.execute("INSERT INTO testers(id,name,email,phone,created) VALUES(?,?,?,?,?)", (id, row["name"], row["email"], row["phone"], iso(self._now())))
            db.execute("DELETE FROM dropped WHERE email=?", (row["email"],))
            return id

    def edit(self, id: str, body: dict) -> None:
        with self._write() as db:
            if not db.execute("SELECT 1 FROM testers WHERE id=?", (id,)).fetchone():
                raise KeyError(id)
            if id == OWNER and {"phone", "paused"} & set(body):
                raise Refused("Tu número es el del WhatsApp del servicio y siempre recibe el aviso.")
            row = self._clean(db, id, {k: v for k, v in body.items() if k in ("name", "email", "phone", "paused")})
            if row:
                db.execute(f"UPDATE testers SET {','.join(f'{k}=?' for k in row)} WHERE id=?", (*row.values(), id))
            if row.get("paused"):
                db.execute("DELETE FROM deliveries WHERE tester=? AND status=? AND tries=0", (id, PENDING))

    def remove(self, id: str) -> None:
        with self._write() as db:
            row = db.execute("SELECT email FROM testers WHERE id=?", (id,)).fetchone()
            if not row:
                raise KeyError(id)
            if id == OWNER:
                raise Refused("Vos no te podés quitar: te llega la prueba de cada app.")
            if row["email"]:
                db.execute("INSERT OR IGNORE INTO dropped VALUES(?)", (row["email"],))
            db.execute("DELETE FROM deliveries WHERE tester=? AND status=? AND tries=0", (id, PENDING))
            db.execute("DELETE FROM testers WHERE id=?", (id,))

    # -- a quién le falta ---------------------------------------------------------------------------
    def _why_not(self, tester: dict, mails: list[str] | None, mode: str) -> str | None:
        if tester["paused"]:
            return "pausado"
        if not tester["phone"]:
            return "sin_celular"
        if tester["id"] != OWNER and mails is not None and tester["email"] not in mails:
            return "falta_google"
        return None if tester["id"] == OWNER or mode == EVERYONE else "solo_bruno"

    def _queue(self, db, package: str, testers: list[dict], *, by_bruno: bool) -> int:
        added = 0
        for t in testers:
            added += db.execute("INSERT OR IGNORE INTO deliveries(id,package,tester,person,status,asked,by_bruno) VALUES(?,?,?,?,?,?,?)",
                                (uuid4().hex, package, t["id"], person(package, t["phone"]), PENDING, iso(self._now()), int(by_bruno))).rowcount
        return added

    def _missing(self, db, package: str, mails: list[str] | None, mode: str) -> list[tuple[dict, str | None]]:
        told = {r["tester"] for r in db.execute("SELECT tester FROM deliveries WHERE package=?", (package,))}
        reached = {r["person"] for r in db.execute("SELECT person FROM deliveries WHERE package=?", (package,))}
        return [(t, self._why_not(t, mails, mode)) for t in map(dict, db.execute("SELECT * FROM testers ORDER BY name,email").fetchall())
                if t["id"] not in told and not (t["phone"] and person(package, t["phone"]) in reached)]

    # -- apps ----------------------------------------------------------------------------------------
    def watch(self, apps: dict[str, str]) -> None:
        with self._write() as db:
            for package, name in apps.items():
                db.execute("INSERT INTO apps(package,name,state) VALUES(?,?,?) ON CONFLICT(package) DO UPDATE SET name=excluded.name WHERE state=?",
                           (package, name, WAITING, WAITING))

    def waiting(self) -> list[dict]:
        return self._rows("SELECT * FROM apps WHERE state=? ORDER BY package", WAITING)

    def saw(self, package: str, play: str, published: bool, *, settle: timedelta, baseline: bool = False) -> int | None:
        """Lo que dijo Google de una app que espera. Devuelve cuántos avisos anotó si es el momento, o ``None``."""
        mails, now = self._emails(), self._now()
        with self._write() as db:
            app = db.execute("SELECT * FROM apps WHERE package=? AND state=?", (package, WAITING)).fetchone()
            if not app:
                return None
            seen = (app["seen"] or iso(now)) if published else None
            db.execute("UPDATE apps SET play=?,seen=?,checked=? WHERE package=?", (play, seen, iso(now), package))
            if published and baseline:
                db.execute("UPDATE apps SET state=? WHERE package=?", (OLD, package))
                return None
            if not published or now - datetime.fromisoformat(seen) < settle:
                return None
            if not db.execute("SELECT phone FROM testers WHERE id=?", (OWNER,)).fetchone()["phone"]:
                return None  # Todavía no se sabe el número de Bruno: esperar es mejor que saltearlo.
            mode = db.execute("SELECT value FROM meta WHERE key='mode'").fetchone()["value"]
            db.execute("UPDATE apps SET state=?,told=? WHERE package=?", (TOLD, iso(now), package))
            return self._queue(db, package, [t for t, why in self._missing(db, package, mails, mode) if why is None], by_bruno=False)

    def send_missing(self, package: str, only: list[str] | None = None) -> int:
        """Bruno pide mandarle una app ya avisada a quien le falta."""
        mails = self._emails()
        with self._write() as db:
            app = db.execute("SELECT state FROM apps WHERE package=?", (package,)).fetchone()
            if not app:
                raise KeyError(package)
            if app["state"] != TOLD:
                raise Refused("Esa app no se avisa por acá." if app["state"] == OLD else "Todavía no está publicada en Google Play.")
            mode = db.execute("SELECT value FROM meta WHERE key='mode'").fetchone()["value"]
            ready = [t for t, why in self._missing(db, package, mails, mode) if why is None and (only is None or t["id"] in only)]
            if not ready:
                raise Refused("No hay nadie listo para mandarle.")
            return self._queue(db, package, ready, by_bruno=True)

    def retry(self, id: str) -> None:
        mails = self._emails()
        with self._write() as db:
            row = db.execute("SELECT * FROM deliveries WHERE id=?", (id,)).fetchone()
            if not row:
                raise KeyError(id)
            if row["status"] not in (FAILED, UNSURE):
                raise Refused("Ese mensaje no necesita reintento.")
            tester = db.execute("SELECT * FROM testers WHERE id=?", (row["tester"],)).fetchone()
            why = self._why_not(dict(tester), mails, self.mode) if tester else "quitado"
            if why:
                raise Refused({"quitado": "Esa persona ya no está en la lista.", "pausado": "Esa persona está pausada.", "sin_celular": "Falta el celular.",
                               "falta_google": "Falta sumarlo en Google Play.", "solo_bruno": "El modo es «Sólo Bruno»."}[why])
            who = person(row["package"], tester["phone"])
            if who == row["person"]:
                db.execute("UPDATE deliveries SET status=?,error=NULL,next=NULL,retry=1,by_bruno=1,tries=0 WHERE id=?", (PENDING, id))
            elif row["status"] == UNSURE:
                raise Refused("Cambiaste el celular y no se sabe si el anterior salió. Quitá a la persona y cargala de nuevo.")
            else:  # Falló con el número viejo: es otro mensaje.
                if db.execute("SELECT 1 FROM deliveries WHERE person=? AND id<>?", (who, id)).fetchone():
                    raise Refused("A ese celular ya se le mandó.")
                db.execute("UPDATE deliveries SET id=?,person=?,status=?,error=NULL,next=NULL,retry=0,by_bruno=1,tries=0 WHERE id=?", (uuid4().hex, who, PENDING, id))

    def set_mode(self, mode: str) -> None:
        if mode not in (ONLY_BRUNO, EVERYONE):
            raise Refused("Modo desconocido.")
        self.note("mode", mode)

    # -- la cola -------------------------------------------------------------------------------------
    def recover(self) -> None:
        """Quedó a mitad cuando se apagó. Preguntar de nuevo es seguro: WhatsApp contesta lo que ya sabe de ese id, sin repetirlo."""
        with self._write() as db:
            db.execute("UPDATE deliveries SET status=? WHERE status=?", (PENDING, SENDING))

    def take(self, *, automatic: bool) -> dict | None:
        now = iso(self._now())
        with self._write() as db:
            mode = db.execute("SELECT value FROM meta WHERE key='mode'").fetchone()["value"]
            gate = db.execute("SELECT value FROM meta WHERE key='next_send'").fetchone()
            if gate and gate["value"] > now:
                return None
            row = db.execute(
                "SELECT d.*,t.phone,t.email,t.name AS who,a.name AS app FROM deliveries d JOIN testers t ON t.id=d.tester JOIN apps a ON a.package=d.package "
                "WHERE d.status=? AND (d.next IS NULL OR d.next<=?) AND (d.by_bruno OR ?) AND (t.id=? OR ?) AND NOT t.paused AND t.phone IS NOT NULL AND a.state=? "
                "ORDER BY t.id<>?, d.asked, d.rowid LIMIT 1", (PENDING, now, int(automatic), OWNER, int(mode == EVERYONE), TOLD, OWNER)).fetchone()
            if not row:
                return None
            if person(row["package"], row["phone"]) != row["person"]:  # Cambió el celular antes de que saliera.
                if row["tries"] or db.execute("SELECT 1 FROM deliveries WHERE person=? AND id<>?", (person(row["package"], row["phone"]), row["id"])).fetchone():
                    db.execute("UPDATE deliveries SET status=?,error='changed' WHERE id=?", (FAILED, row["id"]))
                    return None
                db.execute("UPDATE deliveries SET person=? WHERE id=?", (person(row["package"], row["phone"]), row["id"]))
            db.execute("UPDATE deliveries SET status=?,tries=tries+1 WHERE id=?", (SENDING, row["id"]))
            return dict(row) | {"tries": row["tries"] + 1}

    def put(self, id: str, status: str, error: str | None = None, *, wait: timedelta | None = None, at: str | None = None) -> None:
        now = self._now()
        with self._write() as db:
            db.execute("UPDATE deliveries SET status=?,error=?,next=?,at=COALESCE(?,at) WHERE id=?",
                       (status, error, iso(now + wait) if wait else None, at or (iso(now) if status != PENDING else None), id))

    def unsettled(self) -> list[dict]:
        since = iso(self._now() - timedelta(days=3))
        return self._rows("SELECT d.*,t.name AS who,t.email,a.name AS app FROM deliveries d LEFT JOIN testers t ON t.id=d.tester JOIN apps a ON a.package=d.package "
                          "WHERE d.status IN (?,?) AND COALESCE(d.at,d.asked)>?", UNSURE, SENT, since)

    # -- avisos a Bruno --------------------------------------------------------------------------------
    def tell(self, key: str, body: dict) -> None:
        with self._write() as db:
            uid = hashlib.sha256(f"testers\0{key}".encode()).hexdigest()[:24]
            db.execute("INSERT OR IGNORE INTO notices(uid,body) VALUES(?,?)", (uid, json.dumps(body | {"uid": uid}, ensure_ascii=False)))

    def untold(self) -> list[dict]:
        return [json.loads(r["body"]) for r in self._rows("SELECT body FROM notices WHERE done=0 ORDER BY rowid")]

    def told(self, uid: str) -> None:
        with self._write() as db:
            db.execute("UPDATE notices SET done=1 WHERE uid=?", (uid,))

    # -- lo que ve la pantalla ----------------------------------------------------------------------------
    def view(self) -> dict:
        self.bring()
        mails, mode = self._emails(), self.mode
        with self._lock:
            testers = [dict(r) for r in self._db.execute("SELECT * FROM testers ORDER BY id<>?, phone IS NULL, lower(COALESCE(NULLIF(name,''),email))", (OWNER,))]
            names = {t["id"]: t["name"] or t["email"] for t in testers}
            apps = []
            for app in map(dict, self._db.execute("SELECT * FROM apps ORDER BY state=?, told DESC, name", (OLD,)).fetchall()):
                sent = [{"id": d["id"], "tester": d["tester"], "name": names.get(d["tester"], "Alguien que quitaste"), "status": d["status"], "error": d["error"], "at": d["at"]}
                        for d in self._db.execute("SELECT * FROM deliveries WHERE package=? ORDER BY asked,rowid", (app["package"],))]
                left = [{"tester": t["id"], "name": names[t["id"]], "why": why or "listo"} for t, why in self._missing(self._db, app["package"], mails, mode)] \
                    if app["state"] == TOLD else []
                apps.append({k: app[k] for k in ("package", "name", "state", "play", "seen", "told", "checked")} | {"deliveries": sent, "missing": left})
        return {
            "mode": mode, "google_list": mails is not None, "service_at": self.meta("beat"), "whatsapp": self.meta("whatsapp"), "problem": self.meta("problem") or None,
            "testers": [{"id": t["id"], "name": t["name"], "email": t["email"], "phone": pretty(t["phone"]) if t["phone"] else None, "paused": bool(t["paused"]),
                         "owner": t["id"] == OWNER, "in_google": None if mails is None else t["email"] in mails} for t in testers],
            "apps": apps}
