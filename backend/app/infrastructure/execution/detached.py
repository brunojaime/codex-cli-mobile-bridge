"""Agentes que corren aparte del Bridge: lanzarlos, hablarles y volver a encontrarlos después de un reinicio.

Cada trabajo tiene su carpeta en ``agentes/`` (junto a la base de chats) con el pedido, el diario de lo que dijo el
agente y lo que se le mandó. ``DetachedProcess`` se usa como un ``Popen``. Al reconectar, el mismo código que lee la
conversación en vivo relee el diario desde el principio: lo ya mandado no se manda de nuevo (cada entrada tiene un id).
Quién tiene al agente es ``agent_host.py``. Ver docs/ejecutor.md.
"""
from __future__ import annotations

import dataclasses
import fcntl
import json
import logging
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import uuid4

from backend.app.infrastructure.execution import activity

log = logging.getLogger("ejecutor")
HOST = Path(__file__).with_name("agent_host.py")
ORPHAN_SECONDS = 3600       # Con el Bridge caído este rato, el agente se detiene: no gasta sin nadie que lo mire.
START_SECONDS = 20.0
ACK_SECONDS = 10.0
ORPHAN_ERROR = "El Bridge estuvo caído demasiado tiempo y el agente se detuvo para no seguir gastando. Lo que alcanzó a hacer quedó en el proyecto."


class LaunchError(RuntimeError):
    """El dueño del agente no arrancó y el agente tampoco: se puede lanzar de la forma común."""


def write_line(process, line: str, *, id: str | None = None, meta: dict | None = None, ack: bool = False) -> bool:
    """Manda un renglón al agente, corra aparte o no. ``False`` si no lo recibió."""
    if isinstance(process, DetachedProcess):
        return process.send(line, id=id, meta=meta, ack=ack)
    if process.stdin is None or process.stdin.closed:
        raise OSError("The agent input is closed.")
    process.stdin.write(line)
    process.stdin.flush()
    return True


class _Lines:
    """La salida del agente como un archivo de texto; lo que se le mandó pasa por ``on_input`` en su lugar exacto."""

    def __init__(self, process: "DetachedProcess", main: bool) -> None:
        self._process, self._main = process, main
        self.items: queue.SimpleQueue = queue.SimpleQueue()
        self.closed = False

    def readline(self) -> str:
        if self.closed:
            return ""
        while True:
            kind, at, value = self.items.get()
            if kind == "line":
                if self._main:
                    activity.record_time.at = at if self._process.replaying else None
                return value + "\n"
            if kind == "end":
                self.close()
                return ""
            if kind == "input":
                activity.record_time.at = at if self._process.replaying else None
                if self._process.on_input is not None:
                    self._process.on_input(*value)
            elif kind == "live":
                activity.record_time.at = None
                self._process.replaying = False
                if self._process.on_live is not None:
                    self._process.on_live()

    def __iter__(self) -> Iterator[str]:
        return iter(self.readline, "")

    def close(self) -> None:
        self.closed = True
        if self._main:
            activity.record_time.at = None
            self._process.drained.set()


class _Input:
    def __init__(self, process: "DetachedProcess") -> None:
        self._process, self._buffer = process, ""
        self.closed = False

    def write(self, text: str) -> None:
        self._buffer += text

    def flush(self) -> None:
        text, self._buffer = self._buffer, ""
        if text and not self._process.send(text):
            raise OSError("The agent input is closed.")

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for attempt in range(30):                     # Sin cerrarle la entrada el agente no termina nunca.
            try:
                return self._process.put({"id": "close", "op": "close"})
            except OSError:
                if attempt == 29 or self._process.exited.is_set():
                    raise
                time.sleep(1)


class DetachedProcess:
    """Lo que el Bridge usa de un ``Popen``, sobre la carpeta de un agente que corre aparte."""

    def __init__(self, folder: Path, *, popen: subprocess.Popen | None = None, replay: bool = False) -> None:
        self.folder, self._popen, self.replaying = folder, popen, replay
        self.pid = 0
        self.returncode: int | None = None
        self.why: str | None = None
        self.error: str | None = None
        self.on_input: Callable[[dict, bool], None] | None = None
        self.on_live: Callable[[], None] | None = None
        self.started, self.exited, self.drained = threading.Event(), threading.Event(), threading.Event()
        self._write_lock = threading.Lock()
        self._acks: dict[str, bool] = {}
        self._ack = threading.Condition()
        self._mine: set[str] = set()
        self._wake = threading.Event()
        self.inputs: dict[str, dict] = {}
        self._load_inputs()
        if self.inputs:
            self._ring()                              # Un Bridge pudo morir después de escribir y antes de tocar el timbre.
        self.stdout, self.stderr, self.stdin = _Lines(self, True), _Lines(self, False), _Input(self)
        self.stdin.closed = "close" in self.inputs
        self._tail = threading.Thread(target=self._follow, name=f"agente-{folder.name[:8]}", daemon=True)
        self._tail.start()

    # -- entrada ---------------------------------------------------------------------
    def _load_inputs(self) -> None:
        try:
            lines = (self.folder / "entrada").read_bytes().split(b"\n")
        except OSError:
            return
        for line in lines:
            try:
                item = json.loads(line)
                self.inputs[str(item["id"])] = {k: v for k, v in item.items() if k != "data"}
            except (ValueError, KeyError, TypeError):
                continue

    def put(self, item: dict) -> None:
        """Queda en disco antes de avisarle: si el Bridge muere acá, igual se entrega una sola vez."""
        with self._write_lock:
            if item["id"] in self.inputs:
                return
            self._mine.add(item["id"])
            data = json.dumps(item).encode() + b"\n"
            with open(self.folder / "entrada", "r+b") as f:
                end = f.seek(0, os.SEEK_END)
                if end:
                    f.seek(end - 1)
                    if f.read(1) != b"\n":           # Un Bridge anterior murió a mitad de un renglón.
                        data = b"\n" + data
                f.seek(end)
                try:
                    f.write(data)
                    f.flush()
                except OSError:
                    f.truncate(end)
                    raise
            self.inputs[item["id"]] = {k: v for k, v in item.items() if k != "data"}
        self._ring()
        self._wake.set()

    def _ring(self) -> None:
        try:
            bell = os.open(self.folder / "timbre", os.O_WRONLY | os.O_NONBLOCK)
            try:
                os.write(bell, b"!")
            finally:
                os.close(bell)
        except OSError:
            pass                                      # Ya terminó, o el timbre está lleno y va a leer igual.

    def send(self, line: str, *, id: str | None = None, meta: dict | None = None, ack: bool = False) -> bool:
        id = id or uuid4().hex
        if id not in self.inputs:
            if self.stdin.closed or self.exited.is_set():
                return False
            self.put({"id": id, "op": "write", "data": line, **({"meta": meta} if meta else {})})
        if not ack:
            return True
        with self._ack:
            self._ack.wait_for(lambda: id in self._acks or self.exited.is_set(), ACK_SECONDS)
            # Sin respuesta y vivo: quedó escrito y se entrega cuando el agente lea.
            return self._acks.get(id, not self.exited.is_set())

    def stop(self, *, kill: bool = False, why: str = "pedido") -> None:
        if self.exited.is_set():
            return
        try:
            self.put({"id": f"stop-{'kill' if kill else 'term'}", "op": "stop", "kill": kill, "why": why})
        except OSError:                               # Sin disco para el pedido: directo.
            self._signal_agent(signal.SIGKILL if kill else signal.SIGTERM)
        if kill:
            self.drained.set()

    # -- estado -----------------------------------------------------------------------
    @property
    def args(self) -> list[str]:
        """El comando con el que se lanzó, como en un ``Popen``."""
        return json.loads((self.folder / "lanzamiento.json").read_text(encoding="utf-8"))["argv"]

    @property
    def timed_out(self) -> bool:
        return self.why == "tiempo"

    def poll(self) -> int | None:
        return self.returncode if self.exited.is_set() else None

    def wait(self, timeout: float | None = None) -> int:
        """Termina cuando terminó el agente y además se leyó todo lo que dijo."""
        end = None if timeout is None else time.monotonic() + timeout
        for event in (self.exited, self.drained):
            if not event.wait(None if end is None else max(0.0, end - time.monotonic())):
                raise subprocess.TimeoutExpired("agente", timeout or 0)
        return self.returncode if self.returncode is not None else -9

    def terminate(self) -> None:
        self.stop()

    def kill(self) -> None:
        self.stop(kill=True)

    # -- diario ------------------------------------------------------------------------
    def _follow(self) -> None:
        try:
            self._read_journal()
        except Exception as exc:
            log.exception("diario ilegible: %s", self.folder.name)
            self.stop(kill=True, why="diario")
            self._finish({"code": -9, "why": "diario", "error": f"No pude leer el diario del agente: {exc}"})

    def _read_journal(self) -> None:
        rest, pause, seen = b"", .02, 0
        with open(self.folder / "diario", "rb") as journal:
            replay_until = os.fstat(journal.fileno()).st_size if self.replaying else 0
            checked = time.monotonic()
            while True:
                if self.replaying and replay_until is not None and seen >= replay_until:
                    self.stdout.items.put(("live", None, None))
                    replay_until = None
                data = journal.read(1 << 20)
                if data:
                    pause = .02
                    seen += len(data)
                    *lines, rest = (rest + data).split(b"\n")
                    for line in lines:
                        if self._take(line):
                            return
                    continue
                if time.monotonic() - checked > 1:
                    checked = time.monotonic()
                    if not is_alive(self.folder):
                        data = journal.read()         # Lo último que alcanzó a escribir antes de irse.
                        for line in (rest + data).split(b"\n"):
                            if self._take(line):
                                return
                        self._signal_agent(signal.SIGKILL)
                        return self._finish({"code": -9, "why": "perdido", "error": "El proceso que cuidaba al agente se cortó."})
                self._wake.wait(pause)
                pause = .02 if self._wake.is_set() else min(.25, pause * 1.4)
                self._wake.clear()

    def _take(self, line: bytes) -> bool:
        try:
            return self._apply(line)
        except (ValueError, KeyError, TypeError, AttributeError):
            return False                              # Cortado a la mitad.

    def _apply(self, line: bytes) -> bool:
        parts = line.split(b" ", 2)
        if len(parts) != 3:
            return False
        kind, at, content = parts[0], int(parts[1]) / 1000, parts[2]
        if kind == b"o":
            self.stdout.items.put(("line", at, content.decode("utf-8", "replace")))
        elif kind == b"e":
            self.stderr.items.put(("line", at, content.decode("utf-8", "replace")))
        elif kind == b"i":
            value = json.loads(content)
            id = str(value.get("id"))
            with self._ack:
                self._acks[id] = bool(value.get("ok"))
                self._ack.notify_all()
            if id not in self._mine:
                self.stdout.items.put(("input", at, (self.inputs.get(id) or {"id": id}, bool(value.get("ok")))))
        elif kind == b"p":
            self.pid = int(json.loads(content)["pid"])
            self._began = at
            self.started.set()
        elif kind == b"x":
            self._finish(json.loads(content))
            return True
        return False

    def _finish(self, end: dict) -> None:
        self.returncode, self.why, self.error = end.get("code"), end.get("why"), end.get("error")
        if self.returncode is None:
            self.returncode = -9
        if self.error:
            self.stderr.items.put(("line", time.time(), self.error))
        self.exited.set()
        self.started.set()
        with self._ack:
            self._ack.notify_all()
        for stream in (self.stdout, self.stderr):
            stream.items.put(("end", None, None))
        if self._popen is not None:
            try:
                self._popen.wait(10)
            except subprocess.TimeoutExpired:
                pass

    def _signal_agent(self, number: int) -> None:
        """Último recurso, sin su dueño: sólo si ese pid sigue siendo el agente y no otro proceso que heredó el número."""
        began = getattr(self, "_began", None)
        if not self.pid or began is None:
            return
        try:
            done = subprocess.run(["ps", "-o", "etime=", "-p", str(self.pid)], capture_output=True, text=True, timeout=5, check=False)
            age = _seconds(done.stdout.strip())
            if age is not None and abs(time.time() - age - began) < 10:
                os.killpg(self.pid, number)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass


def _seconds(etime: str) -> int | None:
    """``[[dd-]hh:]mm:ss`` de ps."""
    if not etime:
        return None
    days, _, clock = etime.rpartition("-")
    total = 0
    for part in clock.split(":"):
        total = total * 60 + int(part)
    return total + int(days or 0) * 86400


def is_alive(folder: Path) -> bool:
    try:
        fd = os.open(folder / "vivo", os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def _own_service() -> str | None:
    """El servicio de systemd en el que corre este proceso; ``None`` si no hay (macOS, una terminal)."""
    try:
        lines = Path("/proc/self/cgroup").read_text().splitlines()
    except OSError:
        return None
    group = next((line.split(":", 2)[2] for line in lines if line.startswith("0::")), "")
    return group if group.rstrip("/").rsplit("/", 1)[-1].endswith(".service") else None


class Spool:
    """Las carpetas de los agentes y el candado que dice qué Bridge manda."""

    def __init__(self, root: Path, *, launching: bool = True, orphan_seconds: float = ORPHAN_SECONDS, lock_seconds: float = 15.0) -> None:
        self.root, self.launching, self._orphan_seconds = root, launching, orphan_seconds
        self.note = ""
        self._lock_fd: int | None = None
        self._prefix: list[str] = []
        self._env: dict[str, str] = {}
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(root, 0o700)
        self._take_lock(lock_seconds)
        if self.owner and launching:
            self._leave_service()

    @property
    def owner(self) -> bool:
        return self._lock_fd is not None

    @property
    def ready(self) -> bool:
        """Si los trabajos nuevos salen aparte."""
        return self.owner and self.launching

    def _take_lock(self, seconds: float) -> None:
        fd = os.open(self.root / "bridge.lock", os.O_RDWR | os.O_CREAT, 0o600)
        end = time.monotonic() + seconds
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._lock_fd = fd
                return
            except OSError:
                if time.monotonic() >= end:
                    os.close(fd)
                    self.note = "otro Bridge usa la misma carpeta"
                    log.warning("ejecutor apagado: %s", self.note)
                    return
                time.sleep(.1)

    def _leave_service(self) -> None:
        """systemd mata todo lo que está en el grupo del servicio al reiniciarlo: cada agente necesita uno propio."""
        service = _own_service()
        if service is None:
            return
        self._env = {"XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"}
        prefix = ["systemd-run", "--user", "--scope", "--quiet", "--collect"]
        try:
            done = subprocess.run([*prefix, "cat", "/proc/self/cgroup"], env={**os.environ, **self._env}, capture_output=True, text=True, timeout=15, check=True)
            if service in done.stdout or ".scope" not in done.stdout:
                raise OSError("systemd-run no cambió de grupo")
            self._prefix = prefix
        except (OSError, subprocess.SubprocessError) as exc:
            self.launching = False
            self.note = f"systemd no permite separar a los agentes ({type(exc).__name__})"
            log.warning("ejecutor apagado: %s", self.note)

    def close(self) -> None:
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None

    # -- trabajos -----------------------------------------------------------------------
    def folder(self, job_id: str) -> Path:
        return self.root / job_id

    def create(self, job_id: str, request: dict) -> None:
        folder = self.folder(job_id)
        folder.mkdir(mode=0o700)
        try:
            self._write(folder / "trabajo.json", {**request, "created_ns": time.time_ns()})
        except OSError:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    def update(self, job_id: str, **values) -> None:
        path = self.folder(job_id) / "trabajo.json"
        self._write(path, {**json.loads(path.read_text(encoding="utf-8")), **values})

    def request(self, job_id: str) -> dict:
        try:
            return json.loads((self.folder(job_id) / "trabajo.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def forget(self, job_id: str) -> None:
        shutil.rmtree(self.folder(job_id), ignore_errors=True)

    def entries(self) -> list[tuple[str, dict]]:
        """Los trabajos guardados, del más viejo al más nuevo."""
        found = [(p.name, self.request(p.name)) for p in self.root.iterdir() if p.is_dir()]
        return sorted(found, key=lambda e: e[1].get("created_ns", 0))

    def launched(self, job_id: str) -> bool:
        """Si el agente llegó a arrancar (o está arrancando). Si no, se puede lanzar sin riesgo de hacerlo dos veces."""
        folder = self.folder(job_id)
        try:
            return is_alive(folder) or (folder / "diario").stat().st_size > 0
        except OSError:
            return False

    @staticmethod
    def _write(path: Path, value: dict) -> None:
        draft = path.with_suffix(".tmp")
        with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
        os.replace(draft, path)

    # -- agentes -------------------------------------------------------------------------
    def launch(self, job_id: str, argv: list[str], *, cwd: str | None, stdin: bool = True, timeout: float | None = None) -> DetachedProcess:
        if shutil.which(argv[0]) is None:
            raise FileNotFoundError(argv[0])
        folder = self.folder(job_id)
        try:
            for name in ("diario", "entrada", "timbre", "vivo"):   # Restos de un intento que nunca arrancó.
                (folder / name).unlink(missing_ok=True)
            self._write(folder / "lanzamiento.json", {
                "argv": argv, "cwd": cwd, "stdin": stdin, "bridge_lock": str(self.root / "bridge.lock"), "orphan_seconds": self._orphan_seconds,
                "deadline": time.time() + timeout if timeout and timeout > 0 else None,
            })
            for name in ("diario", "entrada"):
                os.close(os.open(folder / name, os.O_WRONLY | os.O_CREAT, 0o600))
            os.mkfifo(folder / "timbre", 0o600)
            alive = os.open(folder / "vivo", os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(alive, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with open(os.open(folder / "dueno.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "wb") as out:
                    popen = subprocess.Popen(
                        [*self._prefix, sys.executable, "-I", "-S", str(HOST), str(folder), str(alive)], env={**os.environ, **self._env},
                        stdin=subprocess.DEVNULL, stdout=out, stderr=out, pass_fds=(alive,), start_new_session=True,
                    )
            finally:
                os.close(alive)
        except OSError as exc:
            raise LaunchError(str(exc)) from exc
        process = DetachedProcess(folder, popen=popen)
        process.started.wait(START_SECONDS)
        if process.why == "perdido" and not process.pid:
            raise LaunchError("El dueño del agente no arrancó: " + _tail(folder / "dueno.log"))
        if process.why == "inicio":
            raise FileNotFoundError(process.error or argv[0])
        return process

    def attach(self, job_id: str) -> DetachedProcess:
        return DetachedProcess(self.folder(job_id), replay=True)


def _tail(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-400:].strip()
    except OSError:
        return ""


def pack(execution) -> dict:
    """Un pedido en la cola, como JSON."""
    return dataclasses.asdict(execution)


def unpack_options(value: dict | None, kind):
    if not value:
        return None
    known = {f.name for f in dataclasses.fields(kind)}
    return kind(**{k: tuple(v) if isinstance(v, list) else v for k, v in value.items() if k in known})
