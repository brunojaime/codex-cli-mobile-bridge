"""La fábrica de enlatados (nienfos-platform/lab/idea-pipeline), vista desde la cola del regulador.

Vive en otra máquina y ahí hace todo. Esto sólo pide, pregunta, frena y retoma por ssh, con la misma forma que las ejecuciones de siempre,
para que el regulador la mida y la frene como a cualquier trabajo. Arma de a uno: la fábrica rechaza un segundo pedido y la búsqueda no lo manda.
"""
from __future__ import annotations

import json
import re
import subprocess
from typing import Callable

from backend.app.application.services.voice_delegation_service import FAILED, FINISHED, STOPPED, WORKING
from backend.app.novelties.model import clean

COMMAND = "~/.local/share/nienfos-fabrica/fabrica"
STATUS = {"done": FINISHED, "failed": FAILED, "paused": STOPPED}


def _ssh(host: str, command: str, feed: str = "") -> str:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host, f"{COMMAND} {command}"], input=feed, capture_output=True, text=True, timeout=60, check=True).stdout


class Factory:
    def __init__(self, *, host: Callable[[], str], brief: Callable[[str], dict], run: Callable[..., str] = _ssh) -> None:
        self._host, self._brief, self._run = host, brief, run
        self._seen: list[dict] = []
        self._full = False

    def _call(self, command: str, feed: dict | None = None) -> dict:
        try:
            out = self._run(self._host(), command, json.dumps(feed, ensure_ascii=False) if feed is not None else "")
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"La fábrica no aceptó «{command.split()[0]}»: {clean(exc.stderr or exc.stdout or '', 160)}") from exc
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(f"La fábrica no contesta: connection ({type(exc).__name__})") from exc
        try:
            return json.loads(out)
        except ValueError as exc:
            raise RuntimeError("La fábrica contestó algo que no se entiende.") from exc

    # -- lo que usa el regulador ---------------------------------------------------------
    def launch(self, item: dict) -> str:
        """La clave es el id del trabajo: pedirlo dos veces no arma dos."""
        try:
            id = self._id(self._call("pedir", self._brief(item["id"]) | {"clave": item["id"]})["id"])
        except RuntimeError as exc:
            self._full = "ya se está armando" in str(exc)
            raise
        self._note(id, "researching")
        return id

    def resume(self, id: str) -> None:
        self._call(f"seguir {self._id(id)}")
        self._note(id, "researching")

    def stop(self, id: str) -> bool:
        try:
            stopped = bool(self._call(f"frenar {self._id(id)}").get("ok"))
        except (RuntimeError, ValueError):
            return False
        if stopped:
            self._note(id, "paused")
        return stopped

    def _note(self, id: str, status: str) -> None:
        """Lo que se acaba de pedir vale hasta la próxima pregunta: si no, lo viejo diría que sigue andando lo que se frenó."""
        old = next((e for e in self._seen if e["id"] == id), {"id": id})
        self._seen = [*(e for e in self._seen if e["id"] != id), old | {"status": status}]

    def refresh(self) -> None:
        """Pregunta cómo va. Si no contesta, vale lo último que se supo: una red caída no es un trabajo terminado."""
        try:
            seen = self._call("estado")
            self._seen, self._full = seen["enlatados"], seen.get("lugar") is False
        except (RuntimeError, ValueError, KeyError):
            return

    def full(self, id: str) -> str:
        """Por qué no entra ese trabajo ahora. Lo dice la fábrica: también arma los que se piden sin pasar por acá. Si ya lo tomó y acá no se
        supo (se cortó la respuesta), no espera: pedirlo de nuevo devuelve el mismo."""
        return "Espera a que termine alguno de los que está armando la fábrica." if self._full and not any(e.get("clave") == id for e in self._seen) else ""

    def board(self) -> list[dict]:
        return [{"id": e["id"], "status": STATUS.get(e["status"], WORKING), "summary": clean(str(e.get("nota") or ""), 300), "sessions": [str(s) for s in e.get("sesiones") or []]} for e in self._seen]

    def result(self, id: str) -> dict:
        return next((e.get("resultado") or {} for e in self._seen if e["id"] == id), {})

    @staticmethod
    def _id(id: str) -> str:
        if not re.fullmatch(r"idea-[\w-]{4,60}", str(id)):
            raise ValueError("La fábrica devolvió un id que no entiendo.")
        return str(id)
