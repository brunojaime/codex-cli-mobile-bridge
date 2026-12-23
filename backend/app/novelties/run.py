"""El proceso del detector: `python -m backend.app.novelties.run ensayo|real|estado|una-vez`.

«ensayo» lee las fuentes de verdad y sólo anota qué habría avisado. «real» entrega a la bandeja del Bridge.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

from backend.app.application.services.role_connectors import (
    CalendarConnector, ConnectorError, GestionConnector, MailConnector, Reading, load_config)
from backend.app.application.services.role_connectors_ops import build_ops
from backend.app.novelties.adapters import ADAPTERS, Mail
from backend.app.novelties.closing import Closer
from backend.app.novelties.dates import ART
from backend.app.novelties.desk import CONFIG
from backend.app.novelties.detector import Detector, read_config, single, utcnow
from backend.app.novelties.inbox import Inbox
from backend.app.novelties.interpreter import ClaudeReader
from backend.app.novelties.scout import Scout

HOME = Path(os.environ.get("NOVEDADES_DIR") or "~/.local/share/nienfos-novedades").expanduser()
BRIDGE = os.environ.get("NOVEDADES_BRIDGE") or "http://127.0.0.1:8000"


class BridgeSource:
    """El tablero del equipo vive en el Bridge: se lee por su dirección local."""

    id, name = "bridge", "el Bridge"

    def __init__(self, url: str = BRIDGE) -> None:
        self._url = url

    def read(self, params: dict) -> Reading:
        try:
            with urllib.request.urlopen(f"{self._url}/voice/connectors/bridge", timeout=20) as answer:
                body = json.load(answer)
        except (OSError, ValueError):
            raise ConnectorError("sin_conexion", "El Bridge no responde.") from None
        if not body.get("ok"):
            raise ConnectorError("lectura", str(body.get("motivo") or "El Bridge no pudo leer su tablero."))
        return Reading("Bridge", body["datos"], list(body.get("avisos") or []))


def mail_authentic(config: dict):
    command = os.path.expanduser(str(config.get("comando") or "nienfos-mail"))

    def check(id: str) -> bool:
        try:
            done = subprocess.run([command, "autenticidad", id, "--json"], capture_output=True, text=True, timeout=60, check=False)
            return done.returncode == 0 and json.loads(done.stdout).get("autentico") is True
        except (OSError, ValueError, subprocess.TimeoutExpired, AttributeError):
            return False
    return check


def build(config: dict, bridge: str = BRIDGE) -> tuple[list, list]:
    section = lambda name: config.get(name) if isinstance(config.get(name), dict) else {}  # noqa: E731
    connectors = [BridgeSource(bridge), MailConnector(section("correo")), CalendarConnector(section("calendario")),
                  GestionConnector(section("gestion")), *build_ops(config)]
    return connectors, [a(mail_authentic(section("correo"))) if a is Mail else a() for a in ADAPTERS]


def backfill(connectors: list, adapters: list, detector: Detector, deliver, id: str = "relevamientos", days: int = 45) -> dict:
    """Lee los resúmenes de reuniones que ya existían y entrega sus compromisos en silencio. Las fechas pasadas quedan sin fecha:
    no se sabe si ya se cumplieron y no corresponde alarmar por algo viejo."""
    from backend.app.novelties.interpreter import interpret
    from backend.app.novelties.model import LOG, uid

    connector, adapter, now = next(c for c in connectors if c.id == id), next(a for a in adapters if a.id == id), utcnow()
    poll = adapter.items(connector.read({"dias": str(days), "limite": "10"}).data, now, {})
    today = now.astimezone(ART).date().isoformat()
    lines = interpret(poll.items, lambda i: uid(id, i.key, i.state), detector._drafted, detector.allowed, detector.spent, today=today)
    rows, found, unread = [], 0, sum(1 for line in lines if line.unread)
    for line in [line for line in lines if not line.unread]:  # Lo que no se pudo leer queda para el detector, que reintenta.
        for c in line.commitments:
            if c.get("due") and str(c["due"]) < today:
                c["due"] = None
        found += len(line.commitments)
        rows.append(Detector._row(id, line) | {"level": LOG, "quiet": True})
    saved = deliver({"source": id, "items": rows, "open": None}) if rows else {"nuevas": 0}
    if found and saved.get("nuevas"):
        deliver({"source": id, "open": None, "items": [{
            "uid": uid(id, f"repaso:{today}", "1"), "role": "vendedora", "level": "normal", "topic": "reuniones:resumenes",
            "title": f"Cargué los compromisos de {sum(1 for l in lines if l.commitments)} reuniones grabadas: {found} en total",
            "detail": "Preguntame qué compromisos tenés y decime cuáles ya están: los cierro o los corrijo."}]})
    return {"reuniones": len(lines), "sin_leer": unread, "compromisos": found, **saved}


def get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=20) as answer:
        return json.load(answer)


def post(url: str, body: dict) -> dict:
    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="novedades")
    parser.add_argument("modo", choices=("ensayo", "real", "estado", "una-vez", "oportunidades", "repaso", "cierres"))
    parser.add_argument("--sin-modelo", action="store_true")
    parser.add_argument("--solo", help="fuentes separadas por coma")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%d/%m %H:%M:%S", stream=sys.stdout)
    trial = args.modo not in ("real", "oportunidades", "repaso", "cierres") and not (args.modo == "estado" and not (HOME / "ensayo").exists())
    trial = trial or (args.modo in ("oportunidades", "repaso", "cierres") and os.environ.get("NOVEDADES_ENSAYO") == "1")
    home = HOME / "ensayo" if trial else HOME
    connectors, adapters = build(load_config())
    if args.solo:
        connectors = [c for c in connectors if c.id in args.solo.split(",")]
    said = home / "habria-avisado.jsonl"

    def write(kind: str, value: dict) -> None:
        fd = os.open(said, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as stream:
            stream.write(json.dumps({"hora": utcnow().isoformat(timespec="seconds"), "que": kind, **value}, ensure_ascii=False) + "\n")

    inbox = Inbox(home / "bandeja.sqlite3", lambda notice: write("aviso", notice)) if trial else None
    deliver = inbox.receive if inbox else lambda body: post(f"{BRIDGE}/voice/novelties", body)
    detector = Detector(connectors, deliver, path=home / "detector.sqlite3", config=lambda: read_config(CONFIG.expanduser()),
                        model=None if args.sin_modelo else ClaudeReader(), adapters=adapters,
                        pending=(lambda: []) if trial else lambda: get(f"{BRIDGE}/voice/commitments")["compromisos"])
    scout = Scout(read=lambda: get(f"{BRIDGE}/voice/opportunities/senales"), deliver=lambda body: post(f"{BRIDGE}/voice/opportunities", body),
                  model=None if args.sin_modelo else lambda name: ClaudeReader(model=name, timeout=240.0), state=home / "oportunidades.json",
                  config=lambda: read_config(CONFIG.expanduser()), now=utcnow, spent=detector.spent, allowed=detector.allowed)
    closer = Closer(commitments=lambda: get(f"{BRIDGE}/voice/commitments")["compromisos"], connectors=connectors,
                    deliver=lambda body: post(f"{BRIDGE}/voice/closings", body), authentic=mail_authentic(load_config().get("correo") or {}),
                    state=home / "cierres.json", config=lambda: read_config(CONFIG.expanduser()), now=utcnow)
    if args.modo == "cierres":
        # Una pasada a pedido. En «ensayo» muestra cada pendiente con su prueba y no entrega nada.
        print(json.dumps(closer.look() if trial else closer.run(), ensure_ascii=False, indent=2))
        return 0
    if args.modo == "repaso":
        # Carga inicial, una vez: los compromisos de las reuniones ya grabadas. Quedan en el registro y se cuenta el total.
        print(json.dumps(backfill(connectors, adapters, detector, deliver), ensure_ascii=False))
        return 0
    if args.modo == "oportunidades":
        # Una pasada a pedido: muestra qué propondría. En «ensayo» no entrega nada.
        if trial:
            scout._deliver = lambda body: {"nuevas": len(body.get("oportunidades") or [])}
        print(json.dumps(scout.run(force=True), ensure_ascii=False, indent=2))
        return 0
    if args.modo == "estado":
        print(json.dumps(detector.status(), ensure_ascii=False, indent=2))
        return 0
    with single(home / "detector.lock"):
        if args.modo == "una-vez":
            for id in detector.due():
                print(json.dumps(detector.poll(id), ensure_ascii=False))
            return 0
        stop = threading.Event()
        for sign in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sign, lambda *_: stop.set())

        def note(result: dict) -> None:
            if result.get("nuevas") or result.get("error") or result.get("base"):
                logging.info("%s", json.dumps(result, ensure_ascii=False))
        if inbox:
            def ticking() -> None:
                while not stop.wait(20):
                    inbox.tick()
            threading.Thread(target=ticking, daemon=True).start()
        else:
            def reporting() -> None:
                while True:
                    try:
                        post(f"{BRIDGE}/voice/novelties/estado", detector.status())
                    except (OSError, ValueError, urllib.error.URLError):
                        pass
                    if stop.wait(60):
                        return
            threading.Thread(target=reporting, daemon=True).start()
        if not inbox:
            def closing() -> None:
                while not stop.wait(300):
                    try:
                        if closer.due():
                            logging.info("cierres: %s", json.dumps(closer.run(), ensure_ascii=False))
                    except Exception as exc:  # noqa: BLE001 - la marca del día ya se guardó: no insiste en bucle.
                        logging.error("cierres: %s", type(exc).__name__)
            threading.Thread(target=closing, daemon=True).start()

            def scouting() -> None:
                while not stop.wait(600):
                    try:
                        if scout.due():
                            logging.info("oportunidades: %s", scout.run()["resultado"])
                    except Exception as exc:  # noqa: BLE001
                        logging.error("oportunidades: %s", type(exc).__name__)
            threading.Thread(target=scouting, daemon=True).start()
        detector.run(stop, note=note)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
