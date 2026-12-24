"""Lo que está en curso dentro del Bridge y un reinicio cortaría: pedidos sin contestar y programas que espera.

Los agentes que corren aparte no figuran acá (docs/ejecutor.md).
"""
from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_READS = {"GET", "HEAD", "OPTIONS"}
_lock = threading.Lock()
_items: dict[int, tuple[str, float]] = {}
_next = 0
_own: ContextVar[frozenset[int]] = ContextVar("bridge_work_own", default=frozenset())


@contextmanager
def track(label: str) -> Iterator[None]:
    global _next
    with _lock:
        _next += 1
        key = _next
        _items[key] = (label, time.monotonic())
    token = _own.set(_own.get() | {key})
    try:
        yield
    finally:
        _own.reset(token)
        with _lock:
            _items.pop(key, None)


def current() -> list[str]:
    """Lo que está en curso, sin contar al propio pedido que pregunta."""
    own = _own.get()
    with _lock:
        items = [item for key, item in _items.items() if key not in own]
    now = time.monotonic()
    return [f"{label} ({int(now - since)} s)" for label, since in items]


class BridgeWorkMiddleware:
    """Cuenta cada pedido que cambia algo hasta que termina, con lo que haya dejado para después de responder."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] in _READS or scope["path"].endswith("/maintenance/drain"):
            await self.app(scope, receive, send)
            return
        with track(f"{scope['method']} {scope['path']}"):
            await self.app(scope, receive, send)
