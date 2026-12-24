"""El dueño de un agente: un proceso chico, uno por agente, que sobrevive al Bridge.

Tiene las tuberías del agente (Claude o Codex) y anota en ``diario`` todo lo que dice, en orden. El Bridge no
habla con el agente: agrega renglones a ``entrada`` y toca ``timbre``. Así puede reiniciarse, volver a leer el
diario y seguir. No interpreta la conversación ni decide nada, por eso casi nunca cambia; si cambia, los agentes
que ya corren terminan con la versión con la que empezaron y los nuevos usan la nueva.

Se corre suelto (``python -I -S agent_host.py CARPETA FD``) y sólo usa la biblioteca estándar. ``FD`` es el
candado de ``vivo``, tomado por el Bridge antes de lanzarlo: mientras este proceso exista, nadie más lo consigue.

Renglones del diario, ``<letra> <ms> <contenido>``: ``p`` arrancó; ``o`` salida; ``e`` errores; ``i`` una entrada
entregada (o no); ``x`` terminó. Ver docs/ejecutor.md.
"""
import fcntl
import json
import os
import selectors
import signal
import subprocess
import sys
import time

CHUNK = 1 << 16
TICK = 2.0
GRACE = 1.0              # Entre pedirle que termine y matarlo.
LINGER = 2.0             # Lo que se espera la salida pendiente cuando el agente ya terminó.
IDLE_CLOSE = 30.0        # Con el Bridge caído y el turno terminado, cuándo se le cierra la entrada.
IDLE_KILL = 90.0


class Host:
    def __init__(self, folder: str) -> None:
        self.folder = folder
        with open(self.path("lanzamiento.json"), encoding="utf-8") as f:
            self.spec = json.load(f)
        self.journal = os.open(self.path("diario"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        self.bell = os.open(self.path("timbre"), os.O_RDWR | os.O_NONBLOCK)
        self.input = open(self.path("entrada"), "rb")
        self.rest = b""                          # Renglón de entrada a medio escribir.
        self.queue: list[dict] = []              # Lo que falta entregar, en orden.
        self.sent = 0                            # Bytes ya entregados del primero.
        self.partial = {"o": bytearray(), "e": bytearray()}
        self.last = b""                          # Último renglón del agente: dice si el turno terminó.
        self.last_at = time.monotonic()
        self.waiting = False                     # Contestó, pero le quedan tareas de fondo: no está terminado.
        self.away_since: float | None = None
        self.why: str | None = None
        self.kill_at: float | None = None
        self.child: subprocess.Popen | None = None
        self.selector = selectors.SelectSelector()

    def path(self, name: str) -> str:
        return os.path.join(self.folder, name)

    # -- diario --------------------------------------------------------------------
    def note(self, kind: str, content: bytes) -> None:
        data = b"%s %d %s\n" % (kind.encode(), time.time() * 1000, content)
        failing = None
        while data:
            try:
                data = data[os.write(self.journal, data):]
                failing = None
            except InterruptedError:
                continue
            except OSError:
                # Disco lleno: el agente queda frenado (nadie le lee la salida), no se pierde nada. No para siempre.
                failing = failing or time.monotonic()
                if time.monotonic() - failing > 1800:
                    self.signal(signal.SIGKILL)
                    os._exit(75)
                time.sleep(1)

    def note_json(self, kind: str, value: dict) -> None:
        self.note(kind, json.dumps(value).encode())

    # -- agente ----------------------------------------------------------------------
    def start(self) -> bool:
        try:
            self.child = subprocess.Popen(
                self.spec["argv"], cwd=self.spec.get("cwd"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                stdin=subprocess.PIPE if self.spec.get("stdin", True) else subprocess.DEVNULL, start_new_session=True,
            )
        except OSError as exc:
            self.note_json("x", {"code": 127, "why": "inicio", "error": f"{type(exc).__name__}: {exc}"})
            return False
        self.note_json("p", {"pid": self.child.pid, "host": os.getpid()})
        for kind, stream in (("o", self.child.stdout), ("e", self.child.stderr)):
            os.set_blocking(stream.fileno(), False)
            self.selector.register(stream, selectors.EVENT_READ, kind)
        if self.child.stdin:
            os.set_blocking(self.child.stdin.fileno(), False)
        self.selector.register(self.bell, selectors.EVENT_READ, "bell")
        return True

    def signal(self, number: int) -> None:
        if self.child is None or self.child.poll() is not None:
            return
        try:
            os.killpg(self.child.pid, number)
        except OSError:
            try:
                self.child.send_signal(number)
            except OSError:
                pass

    def stop(self, why: str, *, kill: bool = False) -> None:
        self.why = self.why or why
        self.signal(signal.SIGKILL if kill else signal.SIGTERM)
        self.kill_at = min(self.kill_at or float("inf"), time.monotonic() + GRACE)

    def read(self, stream, kind: str) -> bool:
        """Lee lo que haya. ``False`` cuando esa tubería se cerró."""
        try:
            data = os.read(stream.fileno(), CHUNK)
        except (BlockingIOError, InterruptedError):
            return True
        except OSError:
            data = b""
        if not data:
            if self.partial[kind]:
                self.note(kind, bytes(self.partial[kind]))
                self.partial[kind] = bytearray()
            self.selector.unregister(stream)
            return False
        lines = data.split(b"\n")
        self.partial[kind] += lines[0]
        if len(lines) == 1:
            return True
        lines[0] = bytes(self.partial[kind])
        self.partial[kind] = bytearray(lines.pop())
        for line in lines:
            self.note(kind, line)
        if kind == "o":
            self.last_at = time.monotonic()
            for line in lines:
                if b'"background_tasks_changed"' not in line or not self.take_tasks(line):
                    self.last = line
        return True

    def take_tasks(self, line: bytes) -> bool:
        """El aviso de qué tareas de fondo siguen vivas; no cambia si el turno terminó."""
        try:
            event = json.loads(line)
        except ValueError:
            return False
        if not isinstance(event, dict) or event.get("subtype") != "background_tasks_changed":
            return False
        self.waiting = any(not task.get("ambient") for task in event.get("tasks") or [])
        return True

    # -- entrada ----------------------------------------------------------------------
    def take_input(self) -> None:
        try:
            while len(os.read(self.bell, 4096)) == 4096:
                pass
        except (BlockingIOError, InterruptedError):
            pass
        data = self.rest + self.input.read()
        *lines, self.rest = data.split(b"\n")
        for line in lines:
            try:
                item = json.loads(line)
            except ValueError:
                continue                         # Un Bridge que murió escribiendo: ese renglón nunca se dio por entregado.
            if not isinstance(item, dict):
                continue
            if item.get("op") == "stop":
                self.note_json("i", {"id": item.get("id"), "ok": True})
                self.stop(str(item.get("why") or "pedido"), kill=bool(item.get("kill")))
            else:
                item["raw"] = str(item.pop("data", "")).encode()
                self.queue.append(item)

    def deliver(self) -> None:
        """Entrega lo pendiente sin bloquearse: si el agente no lee, se sigue anotando lo que dice."""
        stdin = self.child.stdin
        while self.queue:
            item = self.queue[0]
            ok = stdin is not None and not stdin.closed
            if ok and item.get("op") == "close":
                self.close_input()
            elif ok:
                try:
                    self.sent += os.write(stdin.fileno(), item["raw"][self.sent:self.sent + CHUNK])
                    if self.sent < len(item["raw"]):
                        continue
                except (BlockingIOError, InterruptedError):
                    if stdin not in self.selector.get_map():
                        self.selector.register(stdin, selectors.EVENT_WRITE, "in")
                    return
                except OSError:
                    ok = False
                    self.close_input()
            self.queue.pop(0)
            self.sent = 0
            self.note_json("i", {"id": item.get("id"), "ok": ok or item.get("op") == "close"})
        if stdin is not None and not stdin.closed and stdin in self.selector.get_map():
            self.selector.unregister(stdin)

    def close_input(self) -> None:
        stdin = self.child.stdin
        if stdin is None or stdin.closed:
            return
        if stdin in self.selector.get_map():
            self.selector.unregister(stdin)
        try:
            stdin.close()
        except OSError:
            pass

    # -- límites -----------------------------------------------------------------------
    def bridge_present(self) -> bool:
        """El Bridge tiene tomado ``bridge.lock`` mientras vive; el sistema lo suelta aunque muera de golpe."""
        try:
            fd = os.open(self.spec["bridge_lock"], os.O_RDONLY)
        except OSError:
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return False
        except OSError:
            return True
        finally:
            os.close(fd)

    def turn_over(self) -> bool:
        if self.waiting or len(self.last) > 4_000_000:
            return False
        try:
            event = json.loads(self.last)
        except ValueError:
            return False
        return isinstance(event, dict) and (event.get("type") == "result" or event.get("method") == "turn/completed")

    def check_limits(self) -> None:
        now = time.monotonic()
        if self.kill_at is not None:
            if now >= self.kill_at:
                self.signal(signal.SIGKILL)
            return
        deadline = self.spec.get("deadline")
        if deadline and time.time() >= deadline:
            return self.stop("tiempo", kill=True)
        if self.bridge_present():
            self.away_since = None
            return
        self.away_since = self.away_since or now
        away = now - self.away_since
        if away >= float(self.spec.get("orphan_seconds") or 3600):
            return self.stop("huerfano")
        quiet = min(away, now - self.last_at)
        if quiet >= IDLE_CLOSE and not self.queue and self.turn_over():
            # Terminó el turno y no hay quién le cierre la entrada: que no quede esperando para siempre.
            if self.child.stdin is not None:
                self.close_input()
            if quiet >= IDLE_KILL:
                self.stop("terminado")

    def run(self) -> int:
        wake_r, wake_w = os.pipe()
        for fd in (wake_r, wake_w):
            os.set_blocking(fd, False)
        signal.set_wakeup_fd(wake_w, warn_on_full_buffer=False)
        signal.signal(signal.SIGCHLD, lambda *_: None)
        for number in (signal.SIGHUP, signal.SIGINT):
            signal.signal(number, lambda *_: None)   # No SIG_IGN: lo heredaría el agente.
        signal.signal(signal.SIGTERM, lambda *_: self.stop("sistema"))   # Apagado del equipo.
        if not self.start():
            return 0
        self.selector.register(wake_r, selectors.EVENT_READ, "wake")
        self.take_input()
        self.deliver()
        next_check = 0.0
        while self.child.poll() is None:
            for key, _ in self.selector.select(.1 if self.kill_at else TICK):
                if key.data in ("o", "e"):
                    self.read(key.fileobj, key.data)
                elif key.data == "bell":
                    self.take_input()
                    self.deliver()
                elif key.data == "in":
                    self.deliver()
                else:
                    try:
                        os.read(wake_r, 4096)
                    except OSError:
                        pass
            if self.kill_at or time.monotonic() >= next_check:
                next_check = time.monotonic() + TICK
                self.check_limits()
        # Terminó: se anota lo que quedaba en las tuberías. Un nieto que las tenga abiertas no lo demora.
        end = time.monotonic() + LINGER
        while time.monotonic() < end:
            pending = [k for k in list(self.selector.get_map().values()) if k.data in ("o", "e")]
            if not pending:
                break
            ready = [k for k, _ in self.selector.select(.1) if k.data in ("o", "e")]
            for key in ready:
                self.read(key.fileobj, key.data)
        for kind, rest in self.partial.items():
            if rest:
                self.note(kind, bytes(rest))
        self.take_input()
        for item in self.queue:
            self.note_json("i", {"id": item.get("id"), "ok": item.get("op") == "close"})
        self.note_json("x", {"code": self.child.returncode, "why": self.why})
        return 0


if __name__ == "__main__":
    raise SystemExit(Host(sys.argv[1]).run())
