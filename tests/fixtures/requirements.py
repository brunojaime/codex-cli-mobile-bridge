"""Herramientas del equipo que algunas pruebas usan de verdad."""

from __future__ import annotations

import shutil

import pytest

needs_flutter = pytest.mark.skipif(
    shutil.which("flutter") is None,
    reason="flutter no está en el PATH de este equipo (la prueba corre `flutter create`)",
)
