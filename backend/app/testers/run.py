"""El servicio: `python -m backend.app.testers.run servicio|una-vez|estado`.

Mira cada 15 minutos si una app nueva quedó publicada en la prueba cerrada y va mandando los avisos de a uno, con pausas.
«estado» no muestra correos ni celulares.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import signal
import sys
import threading
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from backend.app.application.services.role_connectors import ConnectorError, load_config
from backend.app.application.services.role_connectors_ops import StoresConnector
from backend.app.novelties.dates import ART
from backend.app.testers import book as b
from backend.app.testers.whatsapp import WhatsApp

log = logging.getLogger("testers")
CONFIG = Path(os.environ.get("TESTERS_CONFIG") or "~/.config/codex-bridge/testers.json").expanduser()
PUBLIC = re.compile(r"com\.nienfos\.(?!(?:dev|qa|test|staging)$)[a-z][a-z0-9_]{1,40}")
LOOK = timedelta(minutes=15)
SETTLE = timedelta(hours=2)  # Google: recién publicada, el enlace puede tardar horas en andar.
OPENS, CLOSES = 9, 21
WAITS = [timedelta(minutes=m) for m in (1, 2, 5, 15, 30)]
WORDS = {"no_whatsapp": "ese celular no tiene WhatsApp", "send_rejected": "WhatsApp lo rechazó", "changed": "cambió el celular mientras salía",
         "blocked": "lo frenó la protección de la cuenta"}
CAN_WAIT = {"not_connected", "lookup_failed", "too_soon", "daily_cap", "only_bruno", "failed", "testers_disabled"}


def config(path: Path | None = None) -> dict | None:
    """Sin este archivo, esta máquina no maneja testers."""
    try:
        value = json.loads((path or CONFIG).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def open_book(settings: dict, now=b.utcnow) -> b.Book:
    listed = Path(settings.get("lista") or "~/.private/mobile-publishing/store-shared.env").expanduser()
    return b.Book(Path(settings.get("datos") or "~/.private/nienfos-testers/testers.sqlite3").expanduser(), emails=lambda: b.google_list(listed),
                  owner_email=str(settings.get("correo_bruno") or ""), now=now)


def known_apps(settings: dict) -> dict[str, str]:
    """Qué apps mirar: las que se dan de alta para publicar (apps.json), las del conector de tiendas y las sumadas a mano."""
    found: dict[str, str] = {}
    try:
        listed = json.loads(Path(settings.get("registro") or "~/mac-setup/apps.json").expanduser().read_text(encoding="utf-8"))
        for app in listed.values():
            package = str((app.get("android") or {}).get("id") or "")
            found[package] = str(((app.get("stores") or {}).get("play") or {}).get("name") or found.get(package) or "")
    except (OSError, ValueError, AttributeError):
        log.warning("No pude leer el registro de apps")
    try:
        for package in (load_config().get("tiendas") or {}).get("google") or []:
            found.setdefault(str(package), "")
    except ConnectorError:
        pass
    for package, extra in (settings.get("apps") or {}).items():
        found[package] = str((extra or {}).get("nombre") or found.get(package) or "")
    clean = {}
    for package, name in found.items():
        if PUBLIC.fullmatch(package):
            name = " ".join(re.sub(r"[^\w .&'+-]|_", " ", name).split())[:40]
            clean[package] = name or package.rsplit(".", 1)[1].replace("_", " ").capitalize()
    return clean


class Looker:
    def __init__(self, book: b.Book, settings: Callable[[], dict], reader: Callable[[], Callable[[str, str], list[dict] | None]], *, now=b.utcnow, settle=SETTLE) -> None:
        self._book, self._settings, self._reader, self._now, self._settle = book, settings, reader, now, settle
        self._next: datetime | None = None

    def tick(self) -> None:
        if self._next and self._now() < self._next:
            return
        self._next = self._now() + LOOK
        settings = self._settings()
        self._book.watch(known_apps(settings))
        first = self._book.meta("baseline") is None
        waiting = self._book.waiting()
        try:
            track = self._reader() if waiting else None
        except ConnectorError as exc:
            return self._fail(exc.reason)
        trouble, read = "", 0
        for app in waiting:
            names = ((settings.get("apps") or {}).get(app["package"]) or {}).get("canales") or ["alpha"]
            try:
                tracks = [track(app["package"], str(name)) for name in names]
            except ConnectorError as exc:
                if exc.code == "rate_limited":
                    self._next = self._now() + timedelta(hours=1)
                    trouble = exc.reason
                    break
                self._book.saw(app["package"], f"No la puedo leer: {exc.reason}", False, settle=self._settle) if not app["seen"] else None
                if exc.code == "sin_conexion":
                    trouble = exc.reason
                continue
            read += 1
            states = [str(r.get("estado")) for t in tracks for r in t or []]
            published = "publicada" in states
            play = "publicada" if published else states[0] if states else "Todavía no está en Google Play" if all(t is None for t in tracks) else "sin nada en la prueba cerrada"
            # Lo que ya estaba publicado la primera vez que se mira no es una app nueva. Peloteo es la primera que se avisa.
            queued = self._book.saw(app["package"], play, published, settle=self._settle, baseline=first and app["package"] != "com.nienfos.peloteo")
            if queued is not None:
                log.info("%s quedó publicada: %d avisos anotados", app["package"], queued)
        if first and (read or not waiting):
            self._book.note("baseline", b.iso(self._now()))
        self._fail(trouble) if trouble else self._book.note("problem", "")

    def _fail(self, reason: str) -> None:
        since = self._book.meta("problem_since") if self._book.meta("problem") else None
        self._book.note("problem", f"No pude mirar Google Play: {reason}")
        if not since:
            self._book.note("problem_since", b.iso(self._now()))
        elif self._now() - datetime.fromisoformat(since) > timedelta(hours=6):
            self._book.tell(f"play:{since}", notice("No puedo ver si salieron apps nuevas en Google Play", f"{reason} Hasta que se arregle no sale ningún aviso a testers."))


def notice(title: str, detail: str, level: str = "normal") -> dict:
    return {"role": "ingeniera", "level": level, "topic": "testers:avisos", "title": title, "detail": detail}


class Courier:
    def __init__(self, book: b.Book, whatsapp, deliver: Callable[[dict], None], *, now=b.utcnow, pause: Callable[[], float] = lambda: random.uniform(40, 90)) -> None:
        self._book, self._wa, self._deliver, self._now, self._pause = book, whatsapp, deliver, now, pause
        self._checked: datetime | None = None
        book.recover()

    def tick(self) -> None:
        now = self._now()
        if self._checked is None or now - self._checked >= timedelta(minutes=2):
            self._checked = now
            self._check()
        row = self._book.take(automatic=OPENS <= now.astimezone(ART).hour < CLOSES)
        if row:
            self._send(row)
        for item in self._book.untold():
            try:
                self._deliver(item)
            except (OSError, ValueError):
                break  # El Bridge está apagado: sigue anotado y sale en otra vuelta.
            self._book.told(item["uid"])

    def _check(self) -> None:
        rows = self._book.unsettled()
        try:
            seen = self._wa.status([r["id"] for r in rows][:100])
        except ConnectorError as exc:
            self._book.note("whatsapp", exc.reason)
            return
        self._book.note("whatsapp", "conectado" if seen.get("connected") else "La cuenta de WhatsApp de Codex está desconectada.")
        if seen.get("owner"):
            self._book.know_owner(str(seen["owner"]))
        if seen.get("mode") != self._book.mode and self._book.mode == b.ONLY_BRUNO:
            try:
                self._wa.mode(b.ONLY_BRUNO)  # Ante la duda, el modo que menos escribe.
            except ConnectorError:
                pass
        for row in rows:
            state = (seen.get("sent") or {}).get(row["id"])
            if state and state["status"] != row["status"] and state["status"] in (b.SENT, b.REACHED, b.FAILED):
                self._book.put(row["id"], state["status"], state.get("error"), at=state.get("reached_at") or state.get("at"))
                if state["status"] == b.FAILED:
                    self._failed(row, state.get("error"))
            elif row["status"] == b.UNSURE and row["at"] and self._now() - datetime.fromisoformat(row["at"]) > timedelta(minutes=30):
                self._book.tell(f"duda:{row['id']}", notice(f"No sé si le llegó el aviso de {row['app']} a {row['who'] or 'un tester'}", "En Testers podés reintentarlo: no le va a llegar repetido.", "urgente"))

    def _failed(self, row: dict, error: str | None) -> None:
        self._book.tell(f"fallo:{row['id']}:{self._now().date()}", notice(f"No pude avisarle a {row['who'] or 'un tester'} de {row['app']}",
                        f"{WORDS.get(error or '', 'WhatsApp no lo aceptó').capitalize()}. Se corrige y se reintenta en Testers.", "urgente"))

    def _send(self, row: dict) -> None:
        try:
            answer = self._wa.send(row)
        except ConnectorError as exc:
            answer = {"error": "failed", "reason": exc.reason}
        status, error = answer.get("status"), answer.get("error")
        if status in (b.SENT, b.REACHED, b.FAILED, b.UNSURE):
            self._book.put(row["id"], status, error, at=answer.get("at"))
            self._book.note("next_send", b.iso(self._now() + timedelta(seconds=self._pause())))
            log.info("aviso %s de %s: %s", row["id"][:8], row["package"], status)
            if status == b.FAILED:
                self._failed(row, error)
            if status in (b.SENT, b.REACHED) and row["tester"] == b.OWNER and self._book.mode == b.ONLY_BRUNO:
                self._book.tell(f"valida:{row['package']}", notice(f"Te llegó el aviso de {row['app']}: mirá si está bien",
                                "Salió sólo para vos. Si te gusta, en Testers pasalo a «Todos» y desde ahí se avisa a los demás."))
        elif error in CAN_WAIT:
            # No salió, o no se sabe: se vuelve a preguntar con el mismo id y la cuenta no lo repite.
            self._book.put(row["id"], b.PENDING, error, wait=WAITS[min(row["tries"], len(WAITS)) - 1])
            if row["tries"] == 8:
                self._book.tell(f"espera:{row['id']}", notice(f"Los avisos de {row['app']} están esperando", "La cuenta de WhatsApp de Codex no contesta. Salen solos cuando vuelva.", "urgente"))
        else:
            self._book.put(row["id"], b.FAILED, error or "failed")
            self._failed(row, error)


def bridge(url: str) -> Callable[[dict], None]:
    def deliver(item: dict) -> None:
        body = json.dumps({"source": "testers", "items": [item], "open": None}).encode()
        with urllib.request.urlopen(urllib.request.Request(f"{url}/voice/novelties", body, {"Content-Type": "application/json"}, method="POST"), timeout=30):
            pass
    return deliver


def play_reader() -> Callable[[str, str], list[dict] | None]:
    lab = os.environ.get("TESTERS_LAB_PLAY")  # Ensayo: un archivo dice qué contesta Google.
    if lab:
        return lambda package, name: json.loads(Path(lab).read_text(encoding="utf-8")).get(package, {}).get(name)
    return StoresConnector(load_config().get("tiendas") or {})._play_reader()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%d/%m %H:%M:%S", stream=sys.stdout)
    action = (argv or sys.argv[1:] or ["estado"])[0]
    settings = config()
    if settings is None:
        print("Falta la configuración de testers en este equipo.", file=sys.stderr)
        return 1
    book = open_book(settings)
    if action == "estado":
        seen = book.view()
        print(json.dumps({"modo": seen["mode"], "personas": len(seen["testers"]), "con_celular": sum(bool(t["phone"]) for t in seen["testers"]), "whatsapp": seen["whatsapp"],
                          "ultima_vuelta": seen["service_at"], "problema": seen["problem"],
                          "apps": {a["package"]: {"estado": a["state"], "google": a["play"], "avisos": [d["status"] for d in a["deliveries"]]} for a in seen["apps"]}}, ensure_ascii=False, indent=2))
        return 0
    settle = timedelta(seconds=float(os.environ["TESTERS_LAB_SETTLE"])) if os.environ.get("TESTERS_LAB_SETTLE") else SETTLE
    looker = Looker(book, lambda: config() or settings, play_reader, settle=settle)
    courier = Courier(book, WhatsApp(settings), bridge(os.environ.get("TESTERS_BRIDGE") or "http://127.0.0.1:8000"),
                      **({"pause": lambda: 1.0} if os.environ.get("TESTERS_LAB_WHATSAPP") else {}))
    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())
    while True:
        for step in (looker.tick, courier.tick):
            try:
                step()
            except Exception as exc:  # noqa: BLE001 - una vuelta rota no apaga el servicio; el motivo va sin datos.
                log.error("vuelta fallida: %s", type(exc).__name__)
        book.note("beat", b.iso(b.utcnow()))
        if action == "una-vez" or stop.wait(5):
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
