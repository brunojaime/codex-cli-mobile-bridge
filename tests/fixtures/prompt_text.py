"""El pedido del usuario dentro del mensaje que el Bridge le arma al agente."""

from __future__ import annotations

import re

_BEFORE = re.compile(
    r".*?\n(?:User request|User message|Current request):\n", re.DOTALL
)
_AFTER = re.compile(
    r"\n+(?:Acceptance intake|Bridge handoff context \(metadata)", re.IGNORECASE
)


def said_by_user(prompt: str) -> str:
    """Saca los avisos que el Bridge agrega antes y después del pedido."""
    while match := _BEFORE.match(prompt):
        prompt = prompt[match.end() :]
    return _AFTER.split(prompt, maxsplit=1)[0]
