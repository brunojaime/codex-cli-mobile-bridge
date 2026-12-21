"""Botones de respuesta rápida: el rol propone opciones cuando pide una decisión.

Cuando un rol le pide una decisión a Bruno, cierra su respuesta con una línea
aparte ``[[opciones: Sí, mandalo | No]]``. Esa línea no se lee en voz alta ni se
muestra: el Bridge la saca de todo el texto (también mientras se genera, aunque
haya llegado a medias) y la app recibe las opciones aparte, como botones. Tocar
un botón es mandar ese texto como si Bruno lo dijera, así que pasa por el mismo
control de orden explícita para lanzar ejecuciones.
"""
from __future__ import annotations

import re

MIN_OPTIONS = 2
MAX_OPTIONS = 4
MAX_OPTION_CHARS = 48

_MARKER = re.compile(r"\[\[\s*opciones\s*:(?P<body>[^\[\]]*)\]\]", re.IGNORECASE)
_KEYWORD = "[[opciones:"


def _partial_marker_start(text: str) -> int | None:
    """Index where an unfinished marker starts at the end of ``text`` (streaming)."""
    start = text.rfind("[")
    if start < 0:
        return None
    # Back up to a «[[» if the last «[» is its second bracket.
    if start > 0 and text[start - 1] == "[":
        start -= 1
    tail = text[start:]
    if "]]" in tail:
        return None
    compact = re.sub(r"\s+", "", tail).lower()
    keyword = _KEYWORD
    if compact.startswith(keyword) or keyword.startswith(compact):
        return start
    return None


def parse_options(body: str) -> list[str]:
    options: list[str] = []
    seen: set[str] = set()
    for raw in body.split("|"):
        option = re.sub(r"\s+", " ", raw).strip(" \t\"'«»“”.")
        if not option or len(option) > MAX_OPTION_CHARS:
            continue
        key = option.casefold()
        if key in seen:
            continue
        seen.add(key)
        options.append(option)
    options = options[:MAX_OPTIONS]
    return options if len(options) >= MIN_OPTIONS else []


def strip_options(text: str | None) -> str:
    """The text without the options marker (nor a half-written one at the end)."""
    if not text:
        return text or ""
    cleaned = _MARKER.sub("", text)
    cut = _partial_marker_start(cleaned)
    if cut is not None:
        cleaned = cleaned[:cut]
    if cleaned == text:
        return text
    return cleaned.rstrip()


def extract_options(text: str | None) -> tuple[str, list[str]]:
    """(clean text, options of the last complete marker; [] if none)."""
    if not text:
        return text or "", []
    matches = list(_MARKER.finditer(text))
    options = parse_options(matches[-1].group("body")) if matches else []
    return strip_options(text), options
