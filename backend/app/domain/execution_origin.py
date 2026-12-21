"""Títulos y origen de los chats que abren las ejecuciones del equipo.

El chat de una ejecución lleva un título corto de lo que se pide («Arreglar
login de PATSA») y el rol que la lanzó va aparte, en ``origin_role``. Los chats
viejos tenían todo en el título («Encargo · Ingeniera · Pedido de Bruno…»);
estas funciones los reconocen y los limpian.
"""
from __future__ import annotations

import re

LEGACY_EXECUTION_PREFIX = "Encargo · "
ORIGIN_ROLES = ("encargado", "vendedora", "tesorero", "ingeniera")
_LEGACY_ROLE_PREFIXES = {
    "Vendedora · ": "vendedora",
    "Tesorero · ": "tesorero",
    "Ingeniera · ": "ingeniera",
    "Encargado · ": "encargado",
}

TITLE_LIMIT = 48

# Muletillas con que suelen arrancar los pedidos armados por un rol.
_FILLER = re.compile(
    r"^\s*(?:"
    r"(?:nuevo\s+)?pedido\s+(?:de|del|que\s+hace)\s+bruno\b[^:.\n—–-]{0,40}[:.—–-]"
    r"|(?:nuevo\s+)?pedido\s+de\s+bruno\b"
    r"|bruno\s+(?:pide|pidió|quiere|necesita)(?:\s+que)?\b\s*:?"
    r"|(?:el\s+)?pedido(?:\s+completo)?\s*:"
    r"|encargo\s*:"
    r"|objetivo\s*:"
    r"|tarea\s*:"
    r"|lo\s+acordado\s*:"
    r"|contexto\s*:"
    r")\s*",
    re.IGNORECASE,
)


def is_origin_role(value: str | None) -> bool:
    return value in ORIGIN_ROLES


def clean_request_title(text: str, limit: int = TITLE_LIMIT) -> str:
    """Título corto sacado del pedido, sin «Pedido de Bruno (por voz):»."""
    clean = " ".join((text or "").replace("*", " ").replace("#", " ").split())
    previous = None
    while clean and clean != previous:
        previous = clean
        clean = _FILLER.sub("", clean, count=1).strip(" :.—–-")
    # Sólo la primera frase o línea: suele ser la que dice qué hay que hacer.
    first = re.split(r"(?<=[.!?])\s|\s[—–]\s", clean, maxsplit=1)[0].rstrip(".")
    clean = first or clean
    if clean:
        clean = clean[0].upper() + clean[1:]
    if len(clean) > limit:
        cut = clean[: limit - 1]
        if " " in cut[limit // 2 :]:
            cut = cut[: cut.rfind(" ")]
        clean = cut.rstrip(" ,;:") + "…"
    return clean or "Ejecución"


def parse_legacy_execution_title(title: str | None) -> tuple[str, str] | None:
    """«Encargo · Ingeniera · Pedido de Bruno: x» → («X», «ingeniera»)."""
    if not (title or "").startswith(LEGACY_EXECUTION_PREFIX):
        return None
    rest = title[len(LEGACY_EXECUTION_PREFIX):]
    role = "encargado"
    for prefix, role_id in _LEGACY_ROLE_PREFIXES.items():
        if rest.startswith(prefix):
            role = role_id
            rest = rest[len(prefix):]
            break
    truncated = rest.endswith("…")
    clean = clean_request_title(rest.rstrip("…"))
    if truncated and not clean.endswith("…"):
        clean += "…"
    return clean, role
