"""Respuestas cortas con un modelo rápido (Haiku por la CLI de Claude).

Se usa para cosas que no necesitan herramientas ni el repo: el acuse de recibo
del modo voz y el resumen de una charla antes de abrir una sesión nueva. Corre
sin herramientas, sin MCP, sin CLAUDE.md y sin guardar sesión, en un directorio
temporal, así arranca en un par de segundos.
"""
from __future__ import annotations

import logging
import shlex
import subprocess
import tempfile

logger = logging.getLogger(__name__)


class ClaudeQuickModel:
    def __init__(self, *, command: str = "claude", model: str = "haiku", effort: str | None = None) -> None:
        self._command = shlex.split(command) or ["claude"]
        self._model = model
        self._effort = effort

    def complete(self, system: str, prompt: str, timeout: float = 10.0) -> str | None:
        args = [
            *self._command,
            "-p",
            "--model",
            self._model,
            *(["--effort", self._effort] if self._effort else []),
            "--tools",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--setting-sources",
            "",
            "--system-prompt",
            system,
        ]
        try:
            result = subprocess.run(
                args,
                input=prompt,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=tempfile.gettempdir(),
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.info("quick model unavailable: %s", type(exc).__name__)
            return None
        if result.returncode != 0:
            logger.info("quick model exited with %s", result.returncode)
            return None
        text = (result.stdout or "").strip()
        return text or None
