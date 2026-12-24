"""Qué está ocupando esta computadora, dicho para una persona y con el trabajo al que pertenece.

Los argumentos de un proceso pueden traer claves: se leen acá adentro para reconocerlo y nunca salen en la respuesta.
"""
from __future__ import annotations

import ctypes
import json
import os
import platform
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

MAC = platform.system() == "Darwin"
_LIBC = ctypes.CDLL(None)
TURNS = Path.home() / ".local/state/equipos-prueba/turnos.json"
SHOWN = 6
MIN_RAM, MIN_CPU = 2.0, 3.0  # Porcentaje de la computadora: menos que esto no se nombra.


@dataclass
class Proc:
    pid: int
    ppid: int
    ram_kb: int
    cpu: float  # % de un núcleo
    exe: str
    args: str = field(repr=False, default="")
    unit: str = ""


@dataclass
class Group:
    key: str
    name: str
    detail: str = ""
    kind: str = "app"
    always: bool = False
    ram_kb: int = 0
    cpu: float = 0
    parts: dict[str, int] = field(default_factory=dict)


# ------------------------------------------------------------------ lectura
def _ps(columns: str) -> dict[int, list[str]]:
    # -ww: sin cortar por ancho. LC_ALL=C: el decimal con punto.
    done = subprocess.run(["ps", "-axww" if MAC else "-eww", "-o", columns], capture_output=True, text=True, timeout=10,
                          errors="replace", env={**os.environ, "LC_ALL": "C"}, check=True)
    rows = (line.split(None, columns.count(",")) for line in done.stdout.splitlines())
    return {int(r[0]): r[1:] for r in rows if r and r[0].isdigit()}


def _unit(pid: int) -> str:
    try:
        found = re.findall(r"([^/\n]+)\.service", Path(f"/proc/{pid}/cgroup").read_text())
    except OSError:
        return ""
    return found[-1] if found and not found[-1].startswith("user@") else ""


def _jiffies() -> dict[int, int]:
    out = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                values = (entry / "stat").read_text().rsplit(")", 1)[1].split()
                out[int(entry.name)] = int(values[11]) + int(values[12])
            except (OSError, IndexError, ValueError):
                pass
    return out


def _own_kb(pid: int, resident: int) -> int:
    """Memoria propia del proceso. Sumar la residente cuenta lo compartido una vez por proceso: el simulador de iPhone daba más que toda la Mac."""
    try:
        if MAC:  # La misma cifra que muestra el Monitor de Actividad.
            usage = (ctypes.c_uint64 * 12)()  # rusage_info_v0: uuid (16 bytes) y diez contadores; el octavo es la memoria propia.
            return usage[9] // 1024 if _LIBC.proc_pid_rusage(pid, 0, ctypes.byref(usage)) == 0 and usage[9] else resident
        if resident > 20_000:
            for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
                if line.startswith("Pss:"):
                    return int(line.split()[1])
    except (OSError, ValueError, AttributeError):
        pass
    return resident


def processes() -> list[Proc]:
    import time

    before, began = ({}, 0.0) if MAC else (_jiffies(), time.monotonic())
    if not MAC:
        time.sleep(.5)  # `ps` en Linux da el promedio desde que nació el proceso, no lo de ahora.
    base, args = _ps("pid=,ppid=,rss=,pcpu=,comm="), _ps("pid=,args=")
    after = {} if MAC else _jiffies()
    scale = 1 if MAC else 100 / os.sysconf("SC_CLK_TCK") / max(.1, time.monotonic() - began)
    out = []
    for pid, row in base.items():
        if len(row) < 4:
            continue
        cpu = float(row[2]) if MAC else max(0, after.get(pid, 0) - before.get(pid, after.get(pid, 0))) * scale
        out.append(Proc(pid, int(row[0]), _own_kb(pid, int(row[1])), cpu, row[3], (args.get(pid) or [""])[0], "" if MAC else _unit(pid)))
    return out


def turns(path: Path = TURNS) -> dict[str, dict[str, Any]]:
    """Quién tiene el simulador y el emulador, y para qué (`equipo-prueba`)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8")).get("turnos") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)}


# ------------------------------------------------------------------ nombres
SECRET = re.compile(r"\S*(?:://\S+@|(?:key|token|secret|passw\w*|clave|contraseña|bearer)\s*[=: ]\s*)\S+|\b[A-Za-z0-9_+/=-]{28,}\b", re.IGNORECASE)


def plain(text: str, limit: int = 90) -> str:
    text = " ".join(SECRET.sub("…", str(text or "")).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def copy_name(folder: str) -> str:
    """«work-polo-barber-uat» → «polo barber uat»."""
    return re.sub(r"[-_]+", " ", re.sub(r"^work-", "", folder)).strip()


PARTS = (
    (r"(^|/)(workerd|wrangler)|/wrangler/|miniflare", "servidor de prueba"),
    (r"chrome|chromium|headless_shell|playwright", "navegador"),
    (r"qemu-system|/emulator/", "emulador"),
    (r"gradle|kotlin", "compilación Android"),
    (r"xcodebuild|swift-frontend|swift-build|/clang|ibtool|actool", "compilación iPhone"),
    (r"esbuild|/vite|rollup|/tsc|svelte-kit|dart|flutter", "compilación"),
    (r"pytest|vitest|/jest|maestro", "pruebas"),
    (r"ffmpeg|whisper|remotion", "video y audio"),
    (r"(^|/)(rsync|scp|syncthing)( |$)", "copia de archivos"),
    (r"(^|/)git( |$)", "git"),
)


def part(proc: Proc) -> str:
    text = f"{proc.exe} {proc.args[:400]}"
    return next((name for pattern, name in PARTS if re.search(pattern, text)), "")


SERVICES = (
    (r"syncthing", "Sincronización entre equipos"),
    (r"docker|containerd|com\.docker", "Docker"),
    (r"tailscale", "Red privada"),
    (r"nienfos-servicio|/nienfos-servicios/|/nienfos-(vigia|ronda|canal|codigos|reels|estudio|reuniones)", "Servicios de Nienfos"),
)
SYSTEM = re.compile(r"^(/System/|/usr/libexec/|/usr/sbin/|/sbin/|/Library/Apple/|\[|\()|(^|/)(systemd|gnome-|Xorg|Xwayland|gdm|pipewire|wireplumber|"
                    r"pulseaudio|dbus|ibus|snapd|NetworkManager|tracker-|evolution-|xdg-|gvfs|gjs|mutter|init$|kworker|WindowServer|launchd|sshd|cupsd)")


def classify(proc: Proc) -> tuple[str, str, str]:
    """(clave, nombre, tipo) de lo que no cuelga de un trabajo."""
    exe, args = proc.exe, proc.args
    if re.search(r"backend\.app\.|/BridgeProd/|/codex-cli-mobile-bridge/|codex-bridge-runtime|codex-mobile-(bridge|control)|codex-bridge", f"{args} {proc.unit}"):
        return "bridge", "Bridge", "bridge"
    for pattern, name in SERVICES:
        if re.search(pattern, f"{exe} {args[:600]} {proc.unit}"):
            return f"servicio:{name}", name, "service"
    if folder := re.search(r"/(work-[\w.-]+)", args):
        return f"copia:{folder[1]}", f"Pruebas de {copy_name(folder[1])}", "work"
    if lab := re.match(r"lab-(?:enlatado-)?(.+)", proc.unit):
        return f"lab:{lab[1]}", f"Demo de {copy_name(lab[1])}", "work"
    if app := re.search(r"/([^/]+)\.app/", exe):
        name = re.sub(r" (Helper|Web|Networking|Renderer|GPU).*$", "", app[1]).replace("Google Chrome", "Chrome")
        if not exe.startswith(("/System/", "/usr/")):
            return f"app:{name}", name, "app"
    if re.search(r"chrome|chromium", exe + args[:200]):
        return "app:Chrome", "Chrome", "app"
    if SYSTEM.search(exe) or SYSTEM.search(args.split(" ", 1)[0]):
        return "sistema", "macOS" if MAC else "Sistema", "system"
    if project := re.search(r"/Projects/([\w.-]+)/", args):
        return f"proyecto:{project[1]}", f"Procesos de {copy_name(project[1])}", "work"
    if re.search(r"(^|/)(claude|codex)$", exe):
        return "agente", "Agente suelto", "agent"
    name = os.path.basename(exe) or "Otro"
    if re.match(r"(node|workerd|esbuild|python[\d.]*|java|ruby|bash|sh|zsh)$", name):
        return "otros", "Otros programas y pruebas", "app"
    return f"exe:{name}", name, "app"


def device(proc: Proc) -> str | None:
    if re.search(r"/qemu-system-|(^|/)qemu-system|/sdk/emulator/|/Sdk/emulator/", f"{proc.exe} {proc.args[:200]}"):
        return "android"
    if re.search(r"launchd_sim|/CoreSimulator/|/Simulator\.app/|\.simruntime/", f"{proc.exe} {proc.args[:300]}"):
        return "ios"
    return None


# CoreSimulatorService queda siempre residente en la Mac: sólo cuenta como simulador si hay uno encendido.
def simulator_on(procs: Iterable[Proc]) -> bool:
    return any(re.search(r"(^|/)launchd_sim( |$)", f"{p.exe} {p.args[:80]}") for p in procs)


def group(procs: list[Proc], *, jobs: dict[int, dict[str, str]], held: dict[str, dict[str, Any]], ram_kb: int, cores: int,
          me: int | None = None) -> list[dict[str, Any]]:
    """jobs: pid del agente → {"title": …}. ram_kb y cores: los de la computadora."""
    by_pid = {p.pid: p for p in procs}
    sim = simulator_on(procs)
    groups: dict[str, Group] = {}

    def owner(proc: Proc) -> tuple[str | None, bool]:
        """El trabajo del que cuelga, y si cuelga del Bridge."""
        seen, current, bridge = set(), proc, False
        while current and current.pid not in seen:
            seen.add(current.pid)
            if current.pid in jobs:
                return str(current.pid), bridge
            bridge = bridge or current.pid == me
            current = by_pid.get(current.ppid)
        return None, bridge

    for proc in procs:
        kind = device(proc)
        if kind == "ios" and not sim:
            kind = None
        job, bridge = owner(proc)
        if kind:
            turn = held.get(kind) or {}
            why = plain(turn.get("motivo") or "")
            holder = jobs.get(int(owner(by_pid[turn["pid"]])[0] or 0), {}).get("title", "") if turn.get("pid") in by_pid else ""
            found = groups.setdefault(kind, Group(kind, "Emulador Android" if kind == "android" else "Simulador de iPhone",
                                                  why or plain(holder) or ("en uso" if turn else "encendido, sin nadie anotado"), "device", True))
        elif job:
            title = jobs[int(job)].get("title") or "un trabajo"
            talk = title.startswith("Voz · ")
            found = groups.setdefault(f"job:{job}", Group(f"job:{job}", plain(title.removeprefix("Voz · ")), "Charla de Equipo" if talk else "", "job"))
        elif bridge and proc.pid == me:
            found = groups.setdefault("bridge", Group("bridge", "Bridge", kind="bridge"))
        else:
            key, name, what = classify(proc)
            found = groups.setdefault(key, Group(key, plain(name, 60), kind=what))
        found.ram_kb += proc.ram_kb
        found.cpu += proc.cpu
        label = part(proc)
        if label and found.kind in {"job", "work"}:
            found.parts[label] = found.parts.get(label, 0) + proc.ram_kb

    rows = []
    for item in groups.values():
        ram, cpu = 100 * item.ram_kb / max(1, ram_kb), item.cpu / max(1, cores)
        if not item.detail and item.parts:
            item.detail = "con " + " y ".join(sorted(item.parts, key=item.parts.get, reverse=True)[:2])
        if item.always or ((ram >= MIN_RAM or cpu >= MIN_CPU) and item.kind != "system"):
            rows.append((item.always, max(ram, cpu), {
                "name": item.name, "detail": item.detail, "kind": item.kind,
                "ram_gb": round(item.ram_kb / 1024 ** 2, 1), "cpu_pct": min(100, round(cpu)),
            }))
    rows.sort(key=lambda r: -r[1])
    keep = [r for r in rows if r[0]]
    keep += [r for r in rows if not r[0]][: max(0, SHOWN - len(keep))]
    return [r[2] for r in sorted(keep, key=lambda r: -r[1])]


def running_jobs(container: Any) -> dict[int, dict[str, str]]:
    """Los agentes que lanzó este Bridge. Si una versión anterior no lo sabe decir, quedan sin título."""
    service = getattr(container, "message_service", None)
    live = getattr(getattr(service, "_execution_provider", None), "_processes", None) or {}
    pids = {job: getattr(process, "pid", None) for job, process in list(live.items())}
    titles: dict[str, str] = {}
    try:
        titles = {r["job_id"]: r["session_title"] for r in service.runs_overview()["runs"]}
    except Exception:
        for job in pids:
            try:
                titles[job] = service.get_session(service.get_job(job).session_id).title
            except Exception:
                continue
    return {pid: {"title": titles.get(job) or "Un agente trabajando"} for job, pid in pids.items() if pid}


def read(container: Any = None, *, ram_kb: int, list_processes: Callable[[], list[Proc]] = processes) -> list[dict[str, Any]]:
    return group(list_processes(), jobs=running_jobs(container) if container else {}, held=turns(), ram_kb=ram_kb,
                 cores=os.cpu_count() or 1, me=os.getpid())
