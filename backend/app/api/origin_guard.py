"""Qué páginas web pueden hablarle al Bridge.

El Bridge no pide clave: confía en que sólo le llega gente de esta máquina o de la red privada. Pero un navegador de esas máquinas
también le puede pedir cosas en nombre de cualquier sitio que esté abierto. El navegador dice de qué sitio viene (``Origin``): los de
afuera no entran. Las webs de Nienfos sólo llegan al contrato de Feedback, que es lo que usan las apps de dev y que lanza un agente.
Otra dirección se suma en ``CORS_ORIGINS`` sin sacar el ``*``: ``["*", "https://otra.example"]``.
Las apps instaladas, los scripts y los agentes no mandan ``Origin`` y siguen igual.
"""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

_FEEDBACK = re.compile(
    r"(/api/v1)?/(health|feedback-contract|feedback-workflow-presets|feedback-batches/start-session|feedback-submissions/[^/]+)"
)
_NIENFOS = (".nienfos.workers.dev", ".nienfos.com")
_TAILNET = ipaddress.ip_network("100.64.0.0/10")


def _host(value: str) -> str:
    try:
        return (urlsplit(value if "//" in value else f"//{value}").hostname or "").rstrip(".").lower()
    except ValueError:
        return ""


def _private(host: str, web: bool) -> bool:
    if host == "localhost" or host.endswith(".localhost"):
        return True
    # Nombre corto de la red privada (http://batata-default-string:8118) o de la casa (mac.local): no existen en internet.
    if web and host and ("." not in host or host.endswith(".local")):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address in _TAILNET


class OriginGuardMiddleware:
    def __init__(self, app, *, trusted: list[str], tailnet_host: str) -> None:
        self._app = app
        self._trusted = {origin.rstrip("/").lower() for origin in trusted if origin != "*"}
        self._tailnet = tailnet_host.lower().partition(".")[2]

    def allows(self, origin: str, path: str) -> bool:
        host = _host(origin)
        return bool(
            origin.rstrip("/").lower() in self._trusted
            or _private(host, origin.lower().startswith(("http://", "https://")))
            or (self._tailnet and host.endswith(f".{self._tailnet}"))
            or (origin.lower().startswith("https://") and host.endswith(_NIENFOS) and _FEEDBACK.fullmatch(path))
        )

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] in {"http", "websocket"}:
            origin = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"origin"), None)
            if origin is not None and not self.allows(origin, scope["path"]):
                if scope["type"] == "websocket":
                    await receive()
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await JSONResponse({"detail": "Este sitio no puede usar el Bridge."}, 403)(scope, receive, send)
                return
        await self._app(scope, receive, send)
