#!/bin/sh
# Aviso a testers. Lo arranca @nienfos/servicios con el Python del Bridge de este equipo.
cd "$(dirname "$0")/.." || exit 1
for p in "$TAREAS_PYTHON" "$HOME/BridgeProd/.venv/bin/python" "$HOME/.local/share/codex-bridge-runtime/venv312/bin/python"; do
  [ -n "$p" ] && [ -x "$p" ] && exec "$p" -m backend.app.testers.run "${1:-estado}"
done
echo "No encontré el Python del Bridge" >&2; exit 1
