"""Estado de esta computadora y limpieza, para la app (docs/estado-equipos.md).

- GET  /machine/status   lo que mide y lo que está crítico. Liviano: lo pide el Panel.
- GET  /machine/detail   además, qué la ocupa y la última limpieza.
- GET  /machine/clean    la limpieza en curso o la última.
- POST /machine/clean    empieza a limpiar. No recibe rutas ni comandos: qué se borra lo decide `cleaner.py`.

Cada Bridge habla sólo de su computadora; la app le pregunta directo a cada uno.
"""
from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, FastAPI, HTTPException

from backend.app.machine import cleaner, occupants
from backend.app.machine.alerts import DISK_GB, Watch, hot_limit
from backend.app.machine.probe import Probe

log = logging.getLogger(__name__)
EVERY_S = 30
FRESH_S = 4     # Con la pantalla abierta no se vuelve a medir más seguido que esto.
ROOT = Path(__file__).resolve().parents[3]


def launch(ident: str, state: Path) -> None:
    """En otro proceso y otra sesión: una limpieza larga no frena al Bridge ni muere con él."""
    with (state / "salida.log").open("w") as out:
        subprocess.Popen([sys.executable, "-B", "-m", "backend.app.machine.cleaner", "limpiar", ident], cwd=ROOT, stdin=subprocess.DEVNULL,
                         stdout=out, stderr=subprocess.STDOUT, start_new_session=True)


class Machine:
    def __init__(self, container: Any = None, *, probe: Callable[[], dict] | None = None, state: Path | None = None,
                 start_clean: Callable[[str, Path], None] = launch, list_occupants: Callable[..., list] = occupants.read) -> None:
        self._container, self._probe = container, probe or Probe().read
        self._state, self._start, self._occupants = state or cleaner.places().state, start_clean, list_occupants
        self._watch, self._sample = Watch(), {}
        self._lock, self._cleaning, self._listing = threading.Lock(), threading.Lock(), threading.Lock()
        self._listed: tuple[float, list] = (0, [])
        self._stop = threading.Event()

    def measure(self) -> dict[str, Any]:
        with self._lock:
            if not self._sample or time.time() - self._sample["ts"] >= FRESH_S:
                self._sample = self._probe()
                self._watch.feed(self._sample)
            return self._sample

    def start(self) -> None:
        def loop() -> None:
            while not self._stop.is_set():
                try:
                    self.measure()
                except Exception:
                    log.exception("machine: no pude medir")
                self._stop.wait(EVERY_S)

        threading.Thread(target=loop, name="machine-probe", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict[str, Any]:
        sample = self.measure()
        with self._lock:
            alerts = self._watch.alerts()
        return {**sample, "host": socket.gethostname(), "alerts": alerts, "limits": {"disk_gb": DISK_GB, "celsius": hot_limit(sample)},
                "cleaning": (self.clean_status() or {}).get("state") == "running"}

    def detail(self) -> dict[str, Any]:
        status = self.status()
        with self._listing:
            if time.time() - self._listed[0] >= FRESH_S:
                ram = int(((status.get("memory") or {}).get("total_gb") or 16) * 1024 ** 2)
                try:
                    self._listed = (time.time(), self._occupants(self._container, ram_kb=ram))
                except Exception as error:  # Sin la lista, lo medido sirve igual.
                    log.warning("machine: no pude ver los procesos: %s", type(error).__name__)
                    self._listed = (time.time(), None)
            return {**status, "occupants": self._listed[1], "clean": self.clean_status()}

    def clean_status(self) -> dict[str, Any] | None:
        return cleaner.status(self._state)

    def clean(self) -> dict[str, Any]:
        with self._cleaning:
            current = self.clean_status()
            if current and current["state"] == "running":
                return current
            now = time.time()
            free = cleaner.shutil.disk_usage(cleaner.places().disk).free / cleaner.GB
            first = {"id": uuid.uuid4().hex[:12], "state": "running", "dry_run": False, "started_at": now, "launched_at": now, "finished_at": None, "phase": "Empezando",
                     "done": 0, "total": 0, "free_before_gb": round(free, 1), "free_gb": round(free, 1), "removed": [], "kept": [], "message": ""}
            self._state.mkdir(parents=True, exist_ok=True, mode=0o700)
            cleaner.write(self._state / "estado.json", first)
            try:
                self._start(first["id"], self._state)
            except OSError as error:
                cleaner.write(self._state / "estado.json", {**first, "state": "failed", "finished_at": now, "message": "No pude empezar a limpiar."})
                raise HTTPException(status_code=503, detail="No pude empezar a limpiar.") from error
            return first


def install_machine(app: FastAPI, container: Any) -> Machine:
    machine = Machine(container)
    router = APIRouter(prefix="/machine", tags=["machine"])

    @router.get("/status")
    def status() -> dict[str, Any]:
        return machine.status()

    @router.get("/detail")
    def detail() -> dict[str, Any]:
        return machine.detail()

    @router.get("/clean")
    def clean_status() -> dict[str, Any]:
        return machine.clean_status() or {"state": "none"}

    @router.post("/clean", status_code=202)
    def clean() -> dict[str, Any]:
        return machine.clean()

    app.include_router(router)
    app.include_router(router, prefix="/api/v1")

    @app.on_event("startup")
    async def start_machine() -> None:
        if os.environ.get("MACHINE_PROBE", "on").lower() not in {"0", "off", "no"}:
            machine.start()

    @app.on_event("shutdown")
    async def stop_machine() -> None:
        machine.stop()

    app.state.machine = machine
    return machine
