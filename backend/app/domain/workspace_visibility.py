"""Technical working copies are real folders but not projects to pick.

Clones such as ``work-peluquerias-sdk-latest`` or ``nienfos-operator-<id>``
live next to projects in the projects root. They stay valid destinations for
existing chats and validations; only the selection lists hide them.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from typing import TypeVar

DEFAULT_WORKING_COPY_PREFIXES = ("work-", "nienfos-operator-")

T = TypeVar("T")


def working_copy_prefixes() -> tuple[str, ...]:
    raw = os.environ.get("BRIDGE_WORKING_COPY_PREFIXES")
    if raw is None:
        return DEFAULT_WORKING_COPY_PREFIXES
    return tuple(p.strip().casefold() for p in raw.split(",") if p.strip())


def is_working_copy(name: str) -> bool:
    folded = (name or "").casefold()
    return any(folded.startswith(prefix) for prefix in working_copy_prefixes())


def selectable_workspaces(workspaces: Iterable[T], *, include_copies: bool = False) -> list[T]:
    items = list(workspaces)
    if include_copies:
        return items
    return [w for w in items if not is_working_copy(getattr(w, "name", ""))]
