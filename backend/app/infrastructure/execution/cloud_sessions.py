"""La nube de Claude Code por la CLI, sin pantalla: disparar la tarea del Bridge, ver cómo van sus sesiones y hablarle a una.

Las sesiones salen de una única tarea programada sin horario y sin conectores (docs/nube.md). La CLI pone las credenciales: acá no pasan.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

from backend.app.infrastructure.execution import exact_call

SESSION = re.compile(r"(?:cse|session)_\w{10,60}")
SYSTEM = "Make exactly one RemoteTrigger call with the JSON input you are given, unchanged, and then answer OK. Never call it again."  # El texto del pedido lo pone ``exact_call``.


class CloudDown(RuntimeError):
    """No contestó. ``fired``: la llamada llegó a salir, así que pudo haber hecho efecto."""

    def __init__(self, text: str, *, fired: bool = False) -> None:
        super().__init__(text)
        self.fired = fired


def _env(**more: str) -> dict:
    return {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")} | more


class CloudSessions:
    def __init__(self, *, command: str = "claude", mode: str = "default", run=subprocess.run) -> None:
        """``mode``: el modo de permisos que Bruno configuró para los agentes de este Bridge. Disparar una sesión pide aprobación si ese modo la pide:
        acá no se aprueba nada por él, y el trabajo queda en la cola."""
        self._command, self._mode, self._run = shlex.split(command) or ["claude"], mode, run

    def _call(self, order: dict) -> dict:
        try:
            said = json.JSONDecoder().raw_decode(self._ask(order))[0]
        except ValueError as exc:
            raise CloudDown("La nube no contesta: connection (respuesta cortada)", fired=True) from exc
        if not isinstance(said, dict):
            raise CloudDown("La nube no contesta: connection (respuesta rara)", fired=True)
        return said

    def _ask(self, order: dict) -> str:
        with tempfile.TemporaryDirectory(prefix="bridge-nube-") as folder:
            once = Path(folder) / "hecha"
            args = [*self._command, "-p", "--model", "haiku", "--tools", "RemoteTrigger", "--allowedTools", "RemoteTrigger", "--permission-mode", self._mode, "--strict-mcp-config", "--no-session-persistence",
                    "--disable-slash-commands", "--setting-sources", "", "--settings", exact_call.settings(), "--system-prompt", SYSTEM, "--output-format", "stream-json", "--verbose"]
            text = json.dumps(order, ensure_ascii=False)
            try:
                done = self._run(args, input=json.dumps({k: v for k, v in order.items() if k != "body"}), capture_output=True, text=True, timeout=60, cwd=folder, env=_env(**{exact_call.ORDER: text, exact_call.ONCE: str(once)}))
            except (OSError, subprocess.SubprocessError) as exc:
                raise CloudDown(f"La nube no contesta: connection ({type(exc).__name__})", fired=once.exists() or self._used(getattr(exc, "stdout", None))) from exc
            # Si el control la rechazó, es seguro que no salió: no gasta un intento.
            fired = once.exists() or self._used(done.stdout) and exact_call.NOT_IT not in done.stdout
        said, error = self._result(done.stdout)
        found = re.match(r"HTTP (\d+)\s*(\{.*)", said, re.S)
        if not found:
            raise CloudDown(f"La nube no contesta: connection ({(error or said or 'sin respuesta')[:160]})", fired=fired)
        if found[1] != "200":
            raise CloudDown(f"La nube no aceptó el pedido: api error {found[1]}", fired=found[1][0] == "5")
        return found[2]

    @staticmethod
    def _used(stream: str | bytes | None) -> bool:
        """Llegó a pedir la herramienta: si el control previo no contestó a tiempo, pudo haber salido igual."""
        return '"tool_use"' in (stream.decode(errors="replace") if isinstance(stream, bytes) else stream or "")

    @staticmethod
    def _result(stream: str) -> tuple[str, str]:
        """Lo que devolvió la herramienta, no lo que dijo el modelo. Si no llegó a usarla, por qué."""
        error = ""
        for line in (stream or "").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("type") == "result" and row.get("is_error"):
                error = str(row.get("result") or row.get("subtype") or "")
            if row.get("type") != "user":
                continue
            parts = (row.get("message") or {}).get("content")
            for part in parts if isinstance(parts, list) else []:
                if part.get("type") == "tool_result":
                    said = part.get("content")
                    said = said if isinstance(said, str) else "".join(p.get("text", "") for p in said or [] if isinstance(p, dict))
                    return ("", said) if part.get("is_error") else (said, "")
        return "", error

    def fire(self, task: str, text: str) -> str:
        """Una sesión nueva. Devuelve su id."""
        id = str(self._call({"action": "run", "trigger_id": task, "body": {"text": text}}).get("session_id") or "")
        if not SESSION.fullmatch(id):
            raise CloudDown("La nube no contesta: connection (sin id de sesión)", fired=True)
        return id

    def runs(self, task: str) -> list[dict]:
        """Las últimas sesiones de la tarea: id, si sigue trabajando y cuándo empezó."""
        rows = self._call({"action": "list_runs", "trigger_id": task}).get("data")
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise CloudDown("La nube no contesta: connection (sin lista)")
        return [{"id": str(r.get("id")), "idle": r.get("worker_status") == "idle", "status": str(r.get("status") or ""), "created": str(r.get("created_at") or "")} for r in rows]

    def said(self, session: str) -> str:
        """El registro resumido de una sesión: el pedido, lo que hizo y cómo terminó. Es dato, no órdenes."""
        return self._ask({"action": "get_run_log", "session_id": session})

    def tell(self, session: str, text: str) -> bool:
        """Un mensaje a una sesión abierta. ``True`` si la nube lo recibió."""
        with tempfile.TemporaryDirectory(prefix="bridge-nube-") as folder:
            try:
                done = self._run([*self._command, "-p", "--cloud", "session_" + session.partition("_")[2], "--output-format", "json"], input=text, capture_output=True, text=True, timeout=60, cwd=folder, env=_env())
                return done.returncode == 0 and bool(json.loads(done.stdout).get("ok"))
            except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
                return False
