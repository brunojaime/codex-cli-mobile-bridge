"""¿Este pedido salió del teléfono de Bruno?

Los roles trabajan con terminal en esta misma máquina: podrían llamar al Bridge y decir «Sí, envialo». Por eso el sí de
un correo sólo vale si llega desde un teléfono autorizado de la red privada, y no alcanza con un encabezado que lo diga:

- Conexión directa: la dirección la garantiza la red privada.
- Por ``tailscale serve``: llega desde esta máquina con ``X-Forwarded-For``. Ese encabezado lo puede inventar cualquiera,
  así que se comprueba que la conexión no sea de un proceso de este usuario (tailscaled corre como root) y que siga
  abierta después de mirar. Ante cualquier duda, no vale.

Aparte, ``agent_behind`` reconoce los pedidos que hace un agente de este Bridge: no puede darse un permiso ni hablarle a un rol como
si fuera Bruno. Es un cinturón más: un proceso que el agente haya soltado del todo, o que entre por la red privada, no se reconoce.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from contextvars import ContextVar
from typing import Callable

from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

LOOPBACK = {"127.0.0.1", "::1"}
CALLER: ContextVar[dict | None] = ContextVar("caller", default=None)   # Quién hizo el pedido que se está atendiendo.


class PeerMiddleware:
    """Guarda quién abrió de verdad la conexión y después aplica los encabezados del proxy, como hacía uvicorn."""

    def __init__(self, app) -> None:
        self._app = ProxyHeadersMiddleware(app, trusted_hosts="127.0.0.1")

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] in {"http", "websocket"}:
            scope["bridge_peer"] = scope.get("client")
            CALLER.set(scope)
        await self._app(scope, receive, send)


def lsof(port: int) -> str:
    done = subprocess.run([shutil.which("lsof") or "/usr/sbin/lsof", "-nP", f"-iTCP:{port}", "-Fpn"], capture_output=True, text=True, timeout=5, check=False)
    return done.stdout


def local_process_holds(port: int, look: Callable[[int], str] = lsof) -> bool:
    """True si la punta de afuera es de un proceso de este usuario, o si no se puede saber."""
    try:
        names = re.findall(r"^n(\S+)->(\S+)$", look(port), re.MULTILINE)
    except (OSError, subprocess.SubprocessError):
        return True
    # La punta del Bridge tiene que verse: si no, la consulta no sirve o la conexión ya se cerró.
    ours = any(far.endswith(f":{port}") for _, far in names)
    theirs = any(near.endswith(f":{port}") for near, _ in names)
    return theirs or not ours


def from_owner_phone(scope: dict, phones: set[str], look: Callable[[int], str] = lsof) -> bool:
    peer, client = scope.get("bridge_peer"), scope.get("client")
    if not phones or not peer or not client:
        return False
    if peer[0] in phones:
        return True
    return peer[0] in LOOPBACK and client[0] in phones and not local_process_holds(int(peer[1]), look)


def processes() -> dict[int, tuple[int, str]]:
    done = subprocess.run(["ps", "-axww", "-o", "pid=,ppid=,command="], capture_output=True, text=True, timeout=5, check=False)
    rows = (line.split(None, 2) for line in done.stdout.splitlines())
    return {int(r[0]): (int(r[1]), r[2]) for r in rows if len(r) == 3}


def agent_line(scope: dict | None, agents: str, look: Callable[[int], str] = lsof, tree: Callable[[], dict[int, tuple[int, str]]] = processes) -> str | None:
    """El proceso del agente de este Bridge del que desciende quien llama. ``agents``: la carpeta de sus agentes aparte. ``None`` si no es un agente o no se
    puede saber."""
    peer = (scope or {}).get("bridge_peer")
    if not peer or peer[0] not in LOOPBACK:
        return None
    try:
        pid, held = None, ""
        for line in look(int(peer[1])).splitlines():
            held = line[1:] if line.startswith("p") else held
            if line.startswith("n") and line[1:].split("->")[0].endswith(f":{peer[1]}"):
                pid = int(held)
        table = tree() if pid else {}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    me = os.getpid()
    if pid == me:  # El propio Bridge.
        return None
    while pid and pid in table:
        parent, command = table[pid]
        if parent == me or "agent_host.py" in command and agents in command:
            return command
        pid = parent
    return None


def agent_behind(scope: dict | None, agents: str, look: Callable[[int], str] = lsof, tree: Callable[[], dict[int, tuple[int, str]]] = processes) -> bool:
    """True si quien llama desciende de un agente de este Bridge. Si no se puede saber, no lo es."""
    return agent_line(scope, agents, look, tree) is not None


def agent_job(line: str, agents: str) -> str:
    """Qué trabajo es, según la carpeta que lleva ese proceso. Vacío si corre adentro del Bridge."""
    return line.partition(agents.rstrip("/") + "/")[2].split(" ")[0].strip("/")
