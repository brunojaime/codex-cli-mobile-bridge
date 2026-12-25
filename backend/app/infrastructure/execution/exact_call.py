"""El modelo rápido hace la llamada que se le preparó, igual y una sola vez, o ninguna. Claude lo corre antes de cada herramienta.

Así la nube se maneja desde un proceso sin pantalla sin que un modelo decida nada: no puede cambiar el pedido, repetirlo ni tocar otra tarea.
"""
from __future__ import annotations

import json
import os
import shlex
import sys

ORDER, ONCE = "BRIDGE_LLAMADA", "BRIDGE_LLAMADA_HECHA"


def refused(said: dict) -> str:
    """Por qué no se hace. Vacío si es exactamente la preparada y todavía no se hizo."""
    if said.get("tool_name") != "RemoteTrigger" or said.get("tool_input") != json.loads(os.environ[ORDER]):
        return "No es la llamada preparada."
    try:
        os.close(os.open(os.environ[ONCE], os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        return "Ya se hizo una vez."
    return ""


def settings() -> str:
    command = f"{shlex.quote(sys.executable)} {shlex.quote(__file__)}"
    return json.dumps({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": command, "timeout": 20}]}]}})


def main() -> None:
    try:
        why = refused(json.load(sys.stdin))
    except Exception:  # noqa: BLE001 - lo que no se entiende no pasa.
        why = "No pude leer la llamada."
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}))


if __name__ == "__main__":
    main()
