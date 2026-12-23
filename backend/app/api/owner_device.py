"""¿Este pedido salió del teléfono de Bruno?

Los roles trabajan con terminal en esta misma máquina: podrían llamar al Bridge y decir «Sí, envialo». Por eso el sí de
un correo sólo vale si llega desde un teléfono autorizado de la red privada, y no alcanza con un encabezado que lo diga:

- Conexión directa: la dirección la garantiza la red privada.
- Por ``tailscale serve``: llega desde esta máquina con ``X-Forwarded-For``. Ese encabezado lo puede inventar cualquiera,
  así que se comprueba que la conexión no sea de un proceso de este usuario (tailscaled corre como root) y que siga
  abierta después de mirar. Ante cualquier duda, no vale.
"""
from __future__ import annotations

import re
import subprocess
from typing import Callable

from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

LOOPBACK = {"127.0.0.1", "::1"}


class PeerMiddleware:
    """Guarda quién abrió de verdad la conexión y después aplica los encabezados del proxy, como hacía uvicorn."""

    def __init__(self, app) -> None:
        self._app = ProxyHeadersMiddleware(app, trusted_hosts="127.0.0.1")

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] in {"http", "websocket"}:
            scope["bridge_peer"] = scope.get("client")
        await self._app(scope, receive, send)


def lsof(port: int) -> str:
    done = subprocess.run(["/usr/sbin/lsof", "-nP", f"-iTCP:{port}", "-Fn"], capture_output=True, text=True, timeout=5, check=False)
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
