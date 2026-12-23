#!/bin/sh
# Detector de novedades. Lo arranca @nienfos/servicios con el Python del Bridge de este equipo.
cd "$(dirname "$0")/.." || exit 1
for p in "$TAREAS_PYTHON" "$HOME/BridgeProd/.venv/bin/python" "$HOME/.local/share/codex-bridge-runtime/venv312/bin/python" "$HOME/Projects/codex-cli-mobile-bridge/.venv/bin/python"; do
  [ -n "$p" ] && [ -x "$p" ] && exec "$p" -m backend.app.novelties.run "${1:-ensayo}"
done
echo "No encontré el Python del Bridge" >&2; exit 1
