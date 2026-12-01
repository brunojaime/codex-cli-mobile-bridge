"""Flota de equipos (Lenovo, Mac, Batata): estado, selector de equipo y continuidad.

Reglas acordadas con el titular (01/12/2026):
- Orden Mac → Lenovo* → Batata. La Mac atiende siempre salvo poca memoria sostenida o cola.
- Lenovo lleva asterisco: sólo se usa si la Mac está cargada **y** la Lenovo responde, y antes
  se pregunta (Sí / Sí por 4 horas / No → Batata). Sin respuesta en 3 minutos va a Batata.
- Un turno en curso nunca se mueve; sólo se mueve un chat si su equipo desaparece (continuidad).

El módulo no depende de FastAPI para poder usarlo también desde `scripts/flota_espejo.py`.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import platform
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[4]

DEFAULT_FLEET = {
    "order": ["mac", "lenovo", "batata"],
    "confirm_hosts": ["lenovo"],
    "question_timeout_s": 180,
    "remember_hours": 4,
    "sustain_s": 120,
    "min_available_pct": 12.0,
    "max_psi_some_avg60": 25.0,
    "min_macos_memory_level": 15,
    "queue_limit": 3,
    "adopt_after_s": 300,
    "mirror_recent_s": 7200,
}


# ------------------------------------------------------------------ configuración
# El registro de equipos vive FUERA del repo, en custodia de cada equipo (permisos 600). Sin
# registro el Bridge funciona solo, como siempre: no hay /fleet, ni vigilancia, ni espejo.
KEY_HEADER = "X-Fleet-Key"


def registry_file() -> Path:
    return Path(os.environ.get("FLEET_REGISTRY")
                or os.environ.get("FLEET_HOSTS_FILE")
                or os.environ.get("RELEVO_HOSTS_FILE")
                or Path.home() / ".config" / "codex-bridge" / "flota.json")


hosts_file = registry_file  # nombre anterior


def read_registry() -> dict[str, Any]:
    return json.loads(registry_file().read_text())


def fleet_key() -> str | None:
    """Clave compartida de la flota (nunca se imprime ni se registra)."""
    key = os.environ.get("FLEET_KEY")
    if key:
        return key.strip() or None
    try:
        key = read_registry().get("fleet_key")
    except (OSError, ValueError):
        return None
    return key.strip() if isinstance(key, str) and key.strip() else None


def key_matches(given: str | None) -> bool:
    import hmac
    key = fleet_key()
    return bool(key and given and hmac.compare_digest(key.encode(), given.encode()))


def state_dir() -> Path:
    path = Path(os.environ.get("FLEET_STATE_DIR", Path.home() / ".local/state/flota"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_config() -> tuple[dict[str, dict], dict[str, Any]]:
    raw = read_registry()
    fleet = {**DEFAULT_FLEET, **(raw.get("fleet") or {})}
    return raw["hosts"], fleet


def self_host(hosts: dict[str, dict]) -> str | None:
    forced = os.environ.get("FLEET_SELF_HOST")
    if forced:
        return forced
    me = socket.gethostname().lower()
    for name, cfg in hosts.items():
        if any(me == h.lower() for h in cfg.get("match_hostnames", [])):
            return name
    return None


def remote_url(cfg: dict) -> str | None:
    """URL con la que los otros equipos llegan al Bridge PROD de este equipo."""
    return cfg.get("tailnet_bridge") or (cfg.get("bridges") or [None])[0]


def local_url(cfg: dict) -> str | None:
    return (cfg.get("bridges") or [None])[0] or cfg.get("tailnet_bridge")


def url_for(host: str, hosts: dict[str, dict], me: str | None) -> str | None:
    cfg = hosts.get(host) or {}
    return local_url(cfg) if host == me else remote_url(cfg)


def map_path(path: str, src_root: str | None, dest_root: str | None) -> str:
    if not path or not src_root or not dest_root:
        return path
    p, a = path.rstrip("/"), src_root.rstrip("/")
    return dest_root.rstrip("/") + p[len(a):] if p == a or p.startswith(a + "/") else path


# ------------------------------------------------------------------ HTTP entre equipos
class FleetHttpError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def http_json(method: str, url: str, body: Any = None, *, socks5: str | None = None,
              timeout: float = 10) -> Any:
    """JSON por HTTP con la clave de la flota. Con `socks5` (Tailscale userspace) usa curl.

    La clave nunca va en la línea de comandos: a curl se le pasa en un archivo temporal 600.
    """
    key = fleet_key()
    if socks5:
        import tempfile
        cmd = ["curl", "-sS", "-m", str(int(timeout)), "--socks5-hostname", socks5, "-X", method,
               "-H", "Content-Type: application/json", "-w", "\n%{http_code}", url]
        if body is not None:
            cmd += ["--data-binary", "@-"]
        conf = None
        try:
            if key:
                fd, conf = tempfile.mkstemp(prefix="flota-", suffix=".curl")
                with os.fdopen(fd, "w") as fh:
                    fh.write(f'header = "{KEY_HEADER}: {key}"\n')
                cmd += ["-K", conf]
            res = subprocess.run(cmd, input=json.dumps(body) if body is not None else None,
                                 text=True, capture_output=True, timeout=timeout + 5)
        finally:
            if conf:
                Path(conf).unlink(missing_ok=True)
        if res.returncode != 0:
            raise FleetHttpError(f"{url}: {res.stderr.strip()[-200:]}")
        payload, _, code = res.stdout.rpartition("\n")
        if not code.startswith("2"):
            raise FleetHttpError(f"{url}: HTTP {code} {payload[:300]}", int(code or 0))
        return json.loads(payload) if payload else None
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if key:
        headers[KEY_HEADER] = key
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:  # type: ignore[attr-defined]
        detail = exc.read()[:300].decode(errors="ignore")
        raise FleetHttpError(f"{url}: HTTP {exc.code} {detail}", exc.code) from None
    except (OSError, ValueError) as exc:
        raise FleetHttpError(f"{url}: {exc}") from None


# ------------------------------------------------------------------ memoria local
def memory_snapshot() -> dict[str, Any]:
    system = platform.system()
    out: dict[str, Any] = {"platform": system.lower()}
    try:
        if system == "Linux":
            info: dict[str, int] = {}
            for line in Path("/proc/meminfo").read_text().splitlines():
                key, _, rest = line.partition(":")
                parts = rest.split()
                if parts:
                    info[key] = int(parts[0])
            total = info.get("MemTotal", 0)
            avail = info.get("MemAvailable", 0)
            out["total_mb"] = round(total / 1024)
            out["available_mb"] = round(avail / 1024)
            out["available_pct"] = round(100 * avail / total, 1) if total else None
            swap_total = info.get("SwapTotal", 0)
            out["swap_used_pct"] = (round(100 * (swap_total - info.get("SwapFree", 0)) / swap_total, 1)
                                    if swap_total else 0.0)
            psi = Path("/proc/pressure/memory")
            if psi.exists():
                m = re.search(r"some avg10=([\d.]+) avg60=([\d.]+)", psi.read_text())
                if m:
                    out["psi_some_avg60"] = float(m.group(2))
        elif system == "Darwin":
            def sysctl(name: str) -> str:
                return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True,
                                      timeout=5).stdout.strip()
            total = int(sysctl("hw.memsize") or 0)
            out["total_mb"] = round(total / 1048576)
            level = sysctl("kern.memorystatus_level")
            if level.isdigit():
                out["macos_memory_level"] = int(level)
                out["available_pct"] = float(level)
                out["available_mb"] = round(out["total_mb"] * int(level) / 100)
            swap = sysctl("vm.swapusage")
            m = re.search(r"total = ([\d.]+)M\s+used = ([\d.]+)M", swap)
            if m and float(m.group(1)):
                out["swap_used_pct"] = round(100 * float(m.group(2)) / float(m.group(1)), 1)
    except Exception as exc:  # métricas incompletas no deben romper el Bridge
        out["error"] = str(exc)[:200]
    try:
        out["load_avg_1m"] = round(os.getloadavg()[0], 2)
        out["cpus"] = os.cpu_count()
    except OSError:
        pass
    return out


def is_pressured(sample: dict[str, Any], fleet: dict[str, Any]) -> bool:
    avail = sample.get("available_pct")
    if avail is not None and avail < float(fleet["min_available_pct"]):
        return True
    psi = sample.get("psi_some_avg60")
    if psi is not None and psi > float(fleet["max_psi_some_avg60"]):
        return True
    level = sample.get("macos_memory_level")
    if level is not None and level < int(fleet["min_macos_memory_level"]):
        return True
    return False


def force_file() -> Path:
    return state_dir() / "force_overload.json"


def forced_overload(now: float | None = None) -> dict[str, Any] | None:
    """Sobrecarga simulada (pruebas y «poner la Mac en mantenimiento»), con vencimiento."""
    path = force_file()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
    except ValueError:
        return None
    if float(data.get("until", 0)) <= (now or time.time()):
        return None
    return data


class LoadTracker:
    """Muestrea la memoria cada `interval_s`; «cargado» sólo si la presión se sostiene."""

    def __init__(self, fleet: dict[str, Any], *, sampler: Callable[[], dict] = memory_snapshot,
                 interval_s: float = 20.0, clock: Callable[[], float] = time.time):
        self._fleet = fleet
        self._sampler = sampler
        self._interval = interval_s
        self._clock = clock
        self._samples: deque[tuple[float, bool]] = deque(maxlen=64)
        self._last: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def sample(self) -> dict[str, Any]:
        snap = self._sampler()
        with self._lock:
            self._last = snap
            self._samples.append((self._clock(), is_pressured(snap, self._fleet)))
        return snap

    def start(self) -> None:
        if self._thread is not None:
            return

        def loop() -> None:
            while not self._stop.is_set():
                try:
                    self.sample()
                except Exception:
                    pass
                self._stop.wait(self._interval)

        self._thread = threading.Thread(target=loop, name="fleet-load", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def sustained(self) -> tuple[bool, float | None]:
        """(presión sostenida, desde cuándo). Exige muestras que cubran `sustain_s`."""
        sustain = float(self._fleet["sustain_s"])
        now = self._clock()
        with self._lock:
            samples = list(self._samples)
        if not samples or not samples[-1][1]:
            return False, None
        since = samples[-1][0]
        for ts, pressured in reversed(samples):
            if not pressured:
                break
            since = ts
        return (now - since) >= sustain, since

    def last(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._last)


# ------------------------------------------------------------------ selector
@dataclass
class Decision:
    host: str | None
    reason: str
    ask: str | None = None
    fallback: str | None = None
    considered: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"host": self.host, "reason": self.reason, "ask": self.ask,
                "fallback": self.fallback, "considered": self.considered}


def label(hosts: dict[str, dict], name: str | None) -> str:
    if not name:
        return "—"
    return (hosts.get(name) or {}).get("label") or name.capitalize()


def decide(order: list[str], statuses: dict[str, dict | None], hosts: dict[str, dict],
           confirm_hosts: list[str], remembered: dict[str, float], now: float,
           exclude: set[str] | None = None) -> Decision:
    """Elige equipo. `statuses[host]` es None si no responde; `overloaded` marca carga sostenida.

    - El primer equipo del orden que responde y no está cargado gana.
    - Un equipo con asterisco (`confirm_hosts`) requiere confirmación salvo «Sí por N horas» vigente;
      la pregunta lleva como respaldo al siguiente equipo elegible.
    - Si todos están cargados se usa el primero que responde sin asterisco (o el primero que responde).
    """
    exclude = exclude or set()
    notes: list[str] = []
    considered: list[dict[str, Any]] = []
    eligible: list[str] = []
    for name in order:
        if name in exclude or name not in hosts:
            continue
        st = statuses.get(name)
        if st is None:
            notes.append(f"{label(hosts, name)} no responde")
            considered.append({"host": name, "state": "unreachable"})
            continue
        if st.get("missing_workspace"):
            notes.append(f"{label(hosts, name)} no tiene la carpeta del proyecto")
            considered.append({"host": name, "state": "no_workspace"})
            continue
        if st.get("overloaded"):
            notes.append(f"{label(hosts, name)} con poca memoria o cola")
            considered.append({"host": name, "state": "overloaded"})
            continue
        considered.append({"host": name, "state": "ok"})
        eligible.append(name)
    with_folder = [c["host"] for c in considered if c["state"] in ("ok", "overloaded")]
    for i, name in enumerate(eligible):
        if name in confirm_hosts:
            if with_folder == [name]:
                notes.append(f"sólo {label(hosts, name)} tiene la carpeta del proyecto")
                return Decision(name, "; ".join(notes), considered=considered)
            if remembered.get(name, 0) > now:
                notes.append(f"{label(hosts, name)} autorizada por un rato")
                return Decision(name, "; ".join(notes), considered=considered)
            fallback = next((h for h in eligible[i + 1:] if h not in confirm_hosts), None)
            notes.append(f"{label(hosts, name)} conectada: se pregunta antes de usarla")
            return Decision(None, "; ".join(notes), ask=name, fallback=fallback, considered=considered)
        prefix = "; ".join(notes)
        reason = (f"{prefix}; va a {label(hosts, name)}" if prefix else f"{label(hosts, name)} disponible")
        return Decision(name, reason, considered=considered)
    # nadie libre: el primero que responde, prefiriendo los que no piden confirmación
    reachable = [c["host"] for c in considered if c["state"] in ("ok", "overloaded")]
    pick = next((h for h in reachable if h not in confirm_hosts), reachable[0] if reachable else None)
    if pick is None:
        return Decision(None, "; ".join(notes + ["ningún equipo responde"]), considered=considered)
    return Decision(pick, "; ".join(notes + [f"todos cargados: va a {label(hosts, pick)}"]),
                    considered=considered)


# ------------------------------------------------------------------ almacenamiento simple
class JsonStore:
    """Archivo JSON con escritura atómica; suficiente para decenas de registros por día."""

    def __init__(self, path: Path, default: Any):
        self.path = path
        self.default = default
        self.lock = threading.RLock()

    def read(self) -> Any:
        with self.lock:
            if not self.path.exists():
                return json.loads(json.dumps(self.default))
            try:
                return json.loads(self.path.read_text())
            except ValueError:
                return json.loads(json.dumps(self.default))

    def write(self, data: Any) -> None:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
            tmp.replace(self.path)

    def update(self, fn: Callable[[Any], Any]) -> Any:
        with self.lock:
            data = self.read()
            result = fn(data)
            self.write(data)
            return result


def new_id(prefix: str) -> str:
    return f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"


# ------------------------------------------------------------------ espejo (continuidad)
def mirror_dir(origin: str) -> Path:
    path = state_dir() / "espejo" / re.sub(r"[^a-z0-9-]", "", origin.lower())
    path.mkdir(parents=True, exist_ok=True)
    return path


def claude_project_dir(workspace: str) -> Path:
    base = Path(os.environ.get("CLAUDE_PROJECTS_DIR", Path.home() / ".claude" / "projects"))
    return base / re.sub(r"[^A-Za-z0-9]", "-", workspace)


def pack_text(text: str) -> str:
    return base64.b64encode(gzip.compress(text.encode("utf-8"))).decode()


def unpack_text(blob: str) -> str:
    return gzip.decompress(base64.b64decode(blob)).decode("utf-8")


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
