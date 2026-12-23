"""Contador de mensajes de WhatsApp del mes para la hoja de uso de la app.

El servicio `medidor-whatsapp` (nienfos-platform, packages/servicios/tareas/medidor) lee producción cada
5 minutos y deja los totales en un JSON. Este router sólo lo lee. Si la última lectura falló, el archivo
conserva el último dato con su hora y dice por qué; donde el servicio no corre responde 404.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

router = APIRouter(tags=["whatsapp-usage"])

DEFAULT_PATH = Path.home() / ".local/state/nienfos-servicios/medidor-whatsapp.uso.json"


def status_path() -> Path:
    return Path(os.environ.get("WHATSAPP_USAGE_STATUS_PATH") or DEFAULT_PATH)


@router.get("/usage/whatsapp")
def get_whatsapp_usage() -> dict[str, Any]:
    try:
        data = json.loads(status_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Este equipo no lee el contador de WhatsApp")
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="No pude leer el contador de WhatsApp")
    if not isinstance(data, dict) or not isinstance(data.get("numeros"), list):
        raise HTTPException(status_code=503, detail="El contador de WhatsApp no tiene datos válidos")
    return data
