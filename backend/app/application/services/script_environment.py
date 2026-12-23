"""Entorno de los scripts que el Bridge corre dentro de un proyecto."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
import sys


def script_environment(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Entorno actual más ``env``, con el Python del Bridge primero en ``PATH``.

    Los scripts generados llaman a ``python3`` y usan PyYAML. El ``python3`` del
    sistema lo trae en Ubuntu pero no en macOS; el del Bridge lo trae siempre.
    """
    merged = {**os.environ, **(env or {})}
    # Sin resolver el enlace: el intérprete real no ve los paquetes del venv.
    own_bin = str(Path(sys.executable).parent)
    rest = [p for p in merged.get("PATH", os.defpath).split(os.pathsep) if p != own_bin]
    merged["PATH"] = os.pathsep.join([own_bin, *rest])
    return merged
