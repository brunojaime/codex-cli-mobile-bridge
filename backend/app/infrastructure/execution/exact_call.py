"""El modelo rápido dispara la llamada que se le preparó, una sola vez, o ninguna. Claude lo corre antes de cada herramienta.

Así la nube se maneja desde un proceso sin pantalla sin que un modelo decida nada: el pedido sale siempre del Bridge. Antes el modelo tenía que copiarlo
letra por letra y con una ficha larga se equivocaba («No es la llamada preparada», 31/12/2026); ahora alcanza con que toque la herramienta y acción
correctas, y acá se pone el pedido verdadero. No puede cambiarlo, repetirlo ni tocar otra tarea.
"""
from __future__ import annotations

import json
import os
import shlex
import sys

ORDER, ONCE = "BRIDGE_LLAMADA", "BRIDGE_LLAMADA_HECHA"


NOT_IT = "No es la llamada preparada."


def refused(said: dict) -> str:
    """Por qué no se hace. Vacío si es la herramienta y la acción preparadas y todavía no se hizo."""
    asked = said.get("tool_input")
    if said.get("tool_name") != "RemoteTrigger" or not isinstance(asked, dict) or asked.get("action") != json.loads(os.environ[ORDER])["action"]:
        return NOT_IT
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
    answer = {"permissionDecision": "deny", "permissionDecisionReason": why} if why else {"updatedInput": json.loads(os.environ[ORDER])}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **answer}}))


if __name__ == "__main__":
    main()
