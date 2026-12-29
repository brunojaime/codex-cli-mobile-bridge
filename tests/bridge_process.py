"""Un Bridge completo en su propio proceso, para reiniciarlo o matarlo de verdad."""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Corre en su propia sesión: si a pytest lo cortan (tope de tiempo, ``kill``), no hay limpieza que valga y quedaba
# abierto para siempre. Por eso mira una tubería cuya otra punta sólo tiene pytest: al cerrarse, se cierra solo.
RUN = """import os, signal, sys, threading
def watch(pytest=int(sys.argv[1])):
    os.read(pytest, 1)
    os.killpg(0, signal.SIGKILL)
threading.Thread(target=watch, daemon=True).start()
from backend.app.main import run; run()"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class BridgeProcess:
    opened: list[BridgeProcess] = []

    @classmethod
    def close_all(cls) -> None:
        """Lo que una prueba dejó abierto, también si falló antes de cerrarlo (lo llama ``conftest.py``)."""
        while cls.opened:
            cls.opened.pop().stop()

    def __init__(self, folder: Path, **env: str) -> None:
        self.folder, self.port = folder, free_port()
        self.workspace = folder / "proyectos" / "demo"
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.data = folder / "datos"
        self.env = {
            **{k: v for k, v in os.environ.items() if k in {"PATH", "LANG", "TMPDIR", "XDG_RUNTIME_DIR", "USER"}},
            "HOME": str(folder / "home"), "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1",
            "API_HOST": "127.0.0.1", "API_PORT": str(self.port), "CHAT_STORE_PATH": str(self.data / "chat.sqlite3"),
            "PROJECTS_ROOT": str(folder / "proyectos"), "CODEX_WORKDIR": str(self.workspace), "AI_PROVIDER": "claude",
            "AGENT_EXECUTOR": "true", "AUDIO_TRANSCRIPTION_BACKEND": "disabled", "PUSH_NOTIFICATIONS_ENABLED": "false",
            "CLAUDE_COMMAND": f"{sys.executable} {ROOT / 'tests/fixtures/scripted_claude.py'}", "CLAUDE_CHROME": "false",
            "AGENT_EXECUTOR_ORPHAN_MINUTES": "2",  # Sus agentes tampoco esperan la hora de siempre a un Bridge que no vuelve.
            **env,
        }
        self.data.mkdir(exist_ok=True)
        (folder / "home").mkdir(exist_ok=True)
        self.process: subprocess.Popen | None = None
        self.lifeline: int | None = None

    def start(self) -> float:
        """Arranca y devuelve cuánto tardó en atender."""
        began = time.monotonic()
        self._hang_up()
        watched, self.lifeline = os.pipe()
        try:
            with open(self.folder / "bridge.log", "ab") as out:
                self.process = subprocess.Popen([sys.executable, "-c", RUN, str(watched)], cwd=self.data, env=self.env,
                                                stdout=out, stderr=out, pass_fds=(watched,), start_new_session=True)
        finally:
            os.close(watched)
        self.opened.append(self)
        while time.monotonic() - began < 60:
            try:
                self.get("/health")
                return time.monotonic() - began
            except (OSError, urllib.error.URLError):
                if self.process.poll() is not None:
                    break
                time.sleep(.05)
        raise AssertionError((self.folder / "bridge.log").read_text()[-3000:])

    def stop(self, *, hard: bool = True) -> None:
        if self.process and self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGKILL if hard else signal.SIGTERM)
            self.process.wait(20)
        self._hang_up()

    def _hang_up(self) -> None:
        if self.lifeline is not None:
            os.close(self.lifeline)
            self.lifeline = None

    def request(self, method: str, path: str, body: dict | None = None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, headers={"content-type": "application/json"},
                                         data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read() or b"null")

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, body: dict | None = None):
        return self.request("POST", path, body or {})

    def say(self, message: str, **extra) -> dict:
        return self.post("/message", {"message": message, "workspace_path": str(self.workspace), **extra})

    def job(self, job_id: str) -> dict:
        return self.get(f"/response/{job_id}")

    def until(self, check, seconds: float = 25.0, what: str = ""):
        end = time.monotonic() + seconds
        while True:
            value = check()
            if value:
                return value
            if time.monotonic() > end:
                raise AssertionError(f"no llegó: {what}\n" + (self.folder / "bridge.log").read_text()[-1500:])
            time.sleep(.05)

    def finished(self, job_id: str, seconds: float = 25.0) -> dict:
        return self.until(lambda: (j := self.job(job_id))["status"] in {"completed", "failed", "cancelled"} and j, seconds, "fin del trabajo")
