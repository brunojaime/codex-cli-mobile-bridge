"""El freno de quien releva un pedido: puede mirar todo lo del proyecto y no puede cambiar nada.

Claude lo llama antes de cada herramienta (``PreToolUse``). A diferencia de ``execution_guard`` no busca comandos malos: cada comando se
reescribe para correr adentro de una caja del sistema, sin red, que sólo escribe en una carpeta temporal y no puede leer nada de la carpeta
personal salvo el proyecto. La web se mira con ``ver-web <dirección>``, un GET, y sólo en los sitios de ese proyecto. Lo que escribió
el cliente puede intentar dar órdenes: con esto, aunque alguien le haga caso, no hay nada para romper ni para contar.
"""
from __future__ import annotations

import json
import os
import pwd
import re
import shlex
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

_WEB = re.compile(r"\s*ver-web\s+['\"]?(https://[\w./?=&%:~+,@-]+)['\"]?\s*")
# Programas que harían algo por fuera de la caja: otro proceso del sistema lo ejecuta por ellos.
_OUTSIDE = ("/usr/bin/open", "/usr/bin/osascript", "/usr/bin/security", "/bin/launchctl", "/usr/bin/ssh", "/usr/bin/at", "/usr/bin/crontab", "/usr/bin/sudo")


def profile(roots: list[str], tmp: str, *, web: bool = False) -> str:
    """La caja (``sandbox-exec``). ``web``: con red y sin nada más; la usa sólo ``ver-web``."""
    where = lambda paths: " ".join(f"(subpath {json.dumps(p)})" for p in paths)  # noqa: E731
    homes = sorted({os.path.realpath(os.path.expanduser("~")), os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)})
    return "\n".join([
        "(version 1)", "(allow default)", "" if web else "(deny network*)", "(deny appleevent-send)",
        "(deny mach-lookup (global-name \"com.apple.SecurityServer\") (global-name \"com.apple.securityd.xpc\") (global-name \"com.apple.coreservices.launchservicesd\"))",
        "(deny file-write*)", f"(allow file-write* {where([tmp])} (literal \"/dev/null\") (literal \"/dev/stdout\") (literal \"/dev/stderr\") (literal \"/dev/tty\") (subpath \"/dev/fd\"))",
        f"(deny file-read* {where([*homes, '/Volumes', '/private/tmp', '/private/var/folders'])})", f"(allow file-read* {where([*roots, tmp])})", f"(allow file-read-metadata {where(homes)})",
        f"(deny process-exec {' '.join(f'(literal {json.dumps(p)})' for p in _OUTSIDE)})"])


def boxed(command: str, roots: list[str], tmp: str) -> str:
    inner = f"export HOME={shlex.quote(tmp)} TMPDIR={shlex.quote(tmp)} GIT_CONFIG_GLOBAL=/dev/null GIT_OPTIONAL_LOCKS=0 GIT_PAGER=cat; {command}"
    return f"/usr/bin/sandbox-exec -p {shlex.quote(profile(roots, tmp))} /bin/bash -c {shlex.quote(inner)}"


def look(url: str, hosts: list[str], tmp: str) -> str | None:
    """El GET permitido, o ``None`` si ese sitio no es de este proyecto. Sin seguir redirecciones: llevarían a otro lado."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.hostname not in hosts or port not in (None, 443) or "@" in parts.netloc:
        return None
    get = f"curl -sS --max-time 25 --proto =https -D - -- {shlex.quote(url)} | head -c 60000"
    return f"/usr/bin/sandbox-exec -p {shlex.quote(profile([], tmp, web=True))} /bin/bash -c {shlex.quote(get)}"


def inside(path: str, cwd: str, roots: list[str]) -> bool:
    real = os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
    return any(real == r or real.startswith(r.rstrip("/") + "/") for r in roots)


def decide(call: dict, *, roots: list[str], tmp: str, hosts: list[str]) -> dict:
    """``{"command": …}`` con lo que hay que correr, ``{}`` si pasa igual o ``{"no": motivo}``."""
    tool, given, cwd = call.get("tool_name"), call.get("tool_input") or {}, call.get("cwd") or roots[0]
    if tool == "Bash":
        command = str(given.get("command") or "")
        if given.get("run_in_background"):
            return {"no": "un comando de fondo"}
        if "ver-web" in command:
            page = look(m[1], hosts, tmp) if (m := _WEB.fullmatch(command)) else None
            return {"command": page} if page else {"no": f"esa dirección. «ver-web https://…» va solo en el comando y mira únicamente: {', '.join(hosts) or 'nada'}"}
        return {"command": boxed(command, roots, tmp)}
    if tool in ("Read", "Glob", "Grep"):
        path = str(given.get("file_path") or given.get("path") or cwd)
        pattern = str(given.get("pattern") or "") if tool == "Glob" else ""
        if not inside(path, cwd, [*roots, tmp]) or pattern.startswith(("/", "~")) or ".." in pattern:
            return {"no": "leer fuera de la copia del proyecto"}
        return {}
    return {"no": f"la herramienta {tool}"}


def settings(roots: list[str], tmp: str, hosts: list[str]) -> str:
    """Lo que recibe Claude con ``--settings``."""
    given = json.dumps({"roots": [os.path.realpath(r) for r in roots], "tmp": os.path.realpath(tmp), "hosts": hosts})
    command = f"{shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).resolve()))} {shlex.quote(given)}"
    return json.dumps({"hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": command, "timeout": 20}]}]}})


def available() -> bool:
    """Sin la caja del sistema no se releva: el freno no puede ser una promesa."""
    return shutil.which("/usr/bin/sandbox-exec") is not None


def main() -> None:
    call: dict = {}
    try:
        call = json.load(sys.stdin)
        answer = decide(call, **json.loads(sys.argv[1]))
    except Exception:  # noqa: BLE001 - lo que no se entiende, no corre.
        answer = {"no": "algo que no se pudo leer"}
    out = {"hookEventName": "PreToolUse", "permissionDecision": "deny" if "no" in answer else "allow"}
    if "no" in answer:
        out["permissionDecisionReason"] = f"Este relevamiento es de sólo lectura y no permite {answer['no']}."
    elif "command" in answer:
        out["updatedInput"] = {**call["tool_input"], "command": answer["command"]}
    print(json.dumps({"hookSpecificOutput": out}))


if __name__ == "__main__":
    main()
