"""El freno de los chats que corrigen solos: corta, antes de que corran, los comandos de producción, de mensajes a terceros y de plata.

Claude lo llama antes de cada comando (``PreToolUse``) y un «no» de acá vale también cuando no pide permisos. Es un cinturón más, no una
pared: mira el comando escrito, no lo que hace por dentro un programa. Un mensaje de Bruno en ese chat no lleva este freno.
"""
from __future__ import annotations

import json
import re
import shlex
import sys

_PROD = r"(?:(?<![a-z])prod(?:uccion|uction)?(?![a-z])|--force-prod)"
_VERB = r"(?:deploy|publish|rollback|versions|triggers|secret|d1|r2|kv|queues|pages)\b"
_WRANGLER = rf"wrangler\S*\s+(?:-{{1,2}}[\w-]+(?:=\S+|\s+(?!{_VERB})[^\s-]\S*)?\s+)*{_VERB}"   # Las opciones pueden ir antes: wrangler --env x deploy.
_SCRIPT = r"(?:nienfos-publish\w*|(?:publish|publicar|deploy|desplegar|promote|promover|release|migrate|migrar)[\w-]*\.(?:mjs|js|cjs|ts|sh|py))\b"
_RUN = r"\b(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?[\w:-]*(?:deploy|publish|release|migrate|promote)[\w:-]*"
_ERASE = r"(?:drop\s+(?:table|column|database)|truncate\s+table)\b"
RULES = [
    (rf"{_WRANGLER}[^|;&\n]*{_PROD}|{_SCRIPT}[^|;&\n]*{_PROD}|{_RUN}[^|;&\n]*{_PROD}|wrangler\S*\s[^|;&\n]*{_PROD}[^|;&\n]*\s{_VERB}|(?<![a-z])prod(?:uction)?=(?:1|true|yes)\s[^|;&\n]*(?:{_WRANGLER}|{_SCRIPT}|{_RUN})|=[\"']?{_PROD}[\"']?\s[^|;&\n]*(?:{_WRANGLER}|{_SCRIPT}|{_RUN})|"
     r"\blaunchctl\b[^|;&\n]*\bcom\.nienfos\.|restart_when_idle", "producción"),
    (r"\bgit\b[^|;&\n]*\bpush\b[^|;&\n]*(?:\s-f\b|--force|\s\+[\w/]|\s:[\w/]|\s-d\b|--delete|--mirror)", "reescribir ramas publicadas"),
    (rf"{_ERASE}.*--remote|--remote.*{_ERASE}|^(?!.*-dev\b)(?=.*--remote).*\bdelete\s+from\b|"
     r"\bwrangler\S*\s+(?:delete|d1\s+delete|r2\s+bucket\s+delete|kv\s+namespace\s+delete)\b", "borrar datos"),
    (r"graph\.facebook\.com\S*/messages\b|api\.zeptomail\.|api\.telegram\.org|api\.twilio\.com|api\.resend\.com|\bsendmail\b", "mensajes a terceros"),
    (r"(?:api\.mercadopago\.com|api-m\.paypal\.com|api\.whop\.com|api\.stripe\.com)(?=.*(?:-x\s*(?:post|put|delete|patch)|\s-d\b|--data|--json))|(?:-x\s*(?:post|put|delete|patch)|\s-d\b|--data|--json).*(?:api\.mercadopago\.com|api-m\.paypal\.com|api\.whop\.com|api\.stripe\.com)", "plata"),
    (r"\bstore-release\b|\bfastlane\b|\baltool\b|\beas\s+submit\b|androidpublisher\.googleapis|api\.appstoreconnect\.apple", "tiendas"),
    # Las órdenes las da Bruno desde su charla, no el chat que corrige.
    (r"/voice/(?:executions|delegations|budget/|permissions/|turn\b|stream\b|fallas/[\w-]+/respuesta|nube/(?:prender|apagar))|/jobs/[^/\s]+/(?:interactions/|steer\b)|"
     r"(?:127\.0\.0\.1|localhost)(?::\d+)?/(?:message\b|sessions/[^/\s]+/messages\b(?=.*(?:-x\s*post|\s-d\b|--data|--json)))", "dar órdenes en nombre de Bruno"),
]
_RULES = [(re.compile(pattern, re.I | re.S), what) for pattern, what in RULES]


def forbidden(command: str) -> str:
    """Qué está prohibido de ese comando, o vacío."""
    text = " ".join(command.replace("\\\n", " ").split(" "))
    return next((what for pattern, what in _RULES if pattern.search(text)), "")


def settings() -> str:
    """Lo que recibe Claude con ``--settings``."""
    command = f"{shlex.quote(sys.executable)} {shlex.quote(__file__)}"
    return json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash|Monitor", "hooks": [{"type": "command", "command": command, "timeout": 20}]}]}})


def main() -> None:
    try:
        what = forbidden(str((json.load(sys.stdin).get("tool_input") or {}).get("command") or ""))
    except (ValueError, AttributeError):
        what = "un comando que no se pudo leer"
    if what:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": (
            f"El Bridge no deja hacer esto en una corrección automática: {what}. Dejá listo lo demás y, si hace falta, cerrá la falla con «necesita_ok».")}}))


if __name__ == "__main__":
    main()
