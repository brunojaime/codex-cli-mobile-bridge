"""Uso de Claude Code (lo que muestra /usage) para la barra de la app.

Un LaunchAgent de la Mac (`com.nienfos.uso-claude`) abre `claude`, escribe /usage cada 5 min
sin pedir nada al modelo y deja el resultado en un JSON. Este router sólo lo lee; en equipos
donde ese archivo no existe responde 404 y la app oculta el indicador.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException

router = APIRouter(tags=["claude-usage"])

# Lo pone el regulador de cupo cuando está encendido: cuánto queda hoy para chats y para lo automático.
budget_view: Callable[[], dict | None] = lambda: None

DEFAULT_PATH = Path.home() / ".local/share/nienfos-runtime/uso-claude/estado.json"


def status_path() -> Path:
    return Path(os.environ.get("CLAUDE_USAGE_STATUS_PATH") or DEFAULT_PATH)


@router.get("/usage/claude")
def get_claude_usage() -> dict[str, Any]:
    path = status_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Este equipo no mide el uso de Claude")
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="No pude leer el uso de Claude")
    if not isinstance(data, dict) or not data.get("barras"):
        raise HTTPException(status_code=503, detail="Todavía no hay datos de uso")
    budget = budget_view()
    return {**data, "presupuesto": budget} if budget else data
