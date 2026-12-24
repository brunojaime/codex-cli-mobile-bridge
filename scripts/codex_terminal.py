#!/usr/bin/env python3
"""codex_terminal — que `codex` escrito en una terminal ande igual que dentro del Bridge (docs/codex-terminal.md).

    codex_terminal.py revisar             mira modelo y programa; sale con 1 si algo está mal. No gasta cupo.
    codex_terminal.py arreglar [--modelo M]   corrige lo que esté mal, con respaldo al lado de cada archivo
    codex_terminal.py volver              deja los dos archivos como estaban antes de `arreglar`

No toca la cuenta, las credenciales ni el modelo del Bridge.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

RESPALDO = ".antes-codex-terminal"
INICIO, FIN = "# >>> codex por terminal >>>", "# <<< codex por terminal <<<"
# Va antes del corte «If not running interactively» de .bashrc: `ssh equipo codex …` no pasa de ahí.
# La carpeta sólo tiene `codex`, así que no cambia qué versión de otro programa se usa.
BLOQUE = f"""{INICIO}
case ":$PATH:" in
    *":$HOME/.local/share/codex-terminal/bin:"*) ;;
    *) export PATH="$HOME/.local/share/codex-terminal/bin:$PATH" ;;
esac
{FIN}
"""
LANZADOR = """#!/bin/sh
# Instalado por scripts/codex_terminal.py del Bridge: usa el codex más nuevo de nvm, no el de snap.
codex=$(ls -d "$HOME"/.nvm/versions/node/*/bin/codex 2>/dev/null | sort -V | tail -n 1)
[ -n "$codex" ] || { echo "codex: no hay ninguno instalado con nvm" >&2; exit 127; }
PATH="$(dirname "$codex"):$PATH"
export PATH
exec "$codex" "$@"
"""
MODELO = re.compile(r'^model\s*=\s*"([^"\n]*)"[^\n]*$', re.M)


def rutas(home: Path) -> dict[str, Path]:
    return {"config": home / ".codex/config.toml", "catalogo": home / ".codex/models_cache.json",
            "bashrc": home / ".bashrc", "lanzador": home / ".local/share/codex-terminal/bin/codex"}


def raiz(texto: str) -> str:
    """Las claves de arriba, antes de la primera sección: `model` de un perfil es otra cosa."""
    corte = re.search(r"^\s*\[", texto, re.M)
    return texto[:corte.start()] if corte else texto


def admitidos(home: Path) -> list[str]:
    """Los modelos que OpenAI ofrece a esta cuenta; Codex refresca esa lista solo, cada vez que corre."""
    try:
        modelos = json.loads(rutas(home)["catalogo"].read_text())["models"]
        return [m["slug"] for m in modelos if m.get("visibility") == "list"]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def modelo_elegido(home: Path) -> str | None:
    try:
        hallado = MODELO.search(raiz(rutas(home)["config"].read_text()))
    except OSError:
        return None
    return hallado.group(1) if hallado else None


def programa(home: Path) -> str:
    """Qué `codex` toca en una sesión no interactiva, que es la que caía en snap."""
    limpio = {"HOME": str(home), "PATH": os.environ.get("CODEX_TERMINAL_PATH", "/usr/local/bin:/usr/bin:/bin:/snap/bin")}
    orden = '[ -f "$HOME/.bashrc" ] && . "$HOME/.bashrc"; command -v codex'
    return subprocess.run(["bash", "--norc", "-c", orden], env=limpio, text=True, capture_output=True, timeout=20).stdout.strip()


def problemas(home: Path) -> list[str]:
    mal, elegido, lista = [], modelo_elegido(home), admitidos(home)
    if elegido and not lista:
        mal.append("No hay lista de modelos de la cuenta: corré codex una vez y repetí.")
    elif elegido and elegido not in lista:
        mal.append(f"El modelo {elegido} no lo admite la cuenta. Admitidos: {', '.join(lista)}.")
    usado = programa(home)
    if not usado or "/snap/" in usado:
        mal.append(f"Por terminal responde {usado or 'ningún codex'}, no el de nvm que usa el Bridge.")
    return mal


def guardar(destino: Path, texto: str, modo: int) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, temporal = tempfile.mkstemp(dir=destino.parent, prefix=f".{destino.name}.")
    with os.fdopen(fd, "w") as archivo:
        archivo.write(texto)
    os.chmod(temporal, modo)
    os.replace(temporal, destino)


def cambiar(destino: Path, texto: str) -> None:
    destino = destino.resolve()
    modo, respaldo = destino.stat().st_mode & 0o777, destino.with_name(destino.name + RESPALDO)
    if not respaldo.exists():
        guardar(respaldo, destino.read_text(), modo)
    guardar(destino, texto, modo)


def arreglar(home: Path, modelo: str | None = None) -> list[str]:
    ruta, hecho, elegido, lista = rutas(home), [], modelo_elegido(home), admitidos(home)
    if modelo and modelo not in lista:
        raise SystemExit(f"La cuenta no admite {modelo}. Admitidos: {', '.join(lista) or 'sin lista'}.")
    if elegido and lista and (modelo or elegido not in lista) and elegido != (modelo or lista[0]):
        nuevo, texto = modelo or lista[0], ruta["config"].read_text()
        arriba = raiz(texto)
        cambiar(ruta["config"], MODELO.sub(f'model = "{nuevo}"', arriba, count=1) + texto[len(arriba):])
        hecho.append(f"Modelo: {elegido} → {nuevo}")
    usado = programa(home)
    if not usado or "/snap/" in usado:
        if not list(home.glob(".nvm/versions/node/*/bin/codex")):
            raise SystemExit("No hay un codex instalado con nvm en este equipo.")
        guardar(ruta["lanzador"], LANZADOR, 0o755)
        texto = ruta["bashrc"].read_text()
        if INICIO not in texto:
            cambiar(ruta["bashrc"], BLOQUE + texto)
        hecho.append(f"Programa: {usado or 'ninguno'} → {programa(home)}")
    return hecho


def volver(home: Path) -> list[str]:
    hecho = []
    for nombre in ("config", "bashrc"):
        destino = rutas(home)[nombre].resolve()
        respaldo = destino.with_name(destino.name + RESPALDO)
        if respaldo.exists():
            os.replace(respaldo, destino)
            hecho.append(f"Restaurado {destino}")
    return hecho


def main() -> int:
    partes = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    partes.add_argument("accion", choices=("revisar", "arreglar", "volver"))
    partes.add_argument("--modelo", help="uno de los admitidos; si falta, el primero que ofrece la cuenta")
    pedido, home = partes.parse_args(), Path.home()
    if pedido.accion != "revisar":
        hecho = arreglar(home, pedido.modelo) if pedido.accion == "arreglar" else volver(home)
        print("\n".join(hecho) or "Nada para cambiar.")
        if pedido.accion == "volver":
            return 0
    mal = problemas(home)
    print("\n".join(mal) or f"Bien: {modelo_elegido(home) or 'modelo por defecto'} con {programa(home)}")
    return 1 if mal else 0


if __name__ == "__main__":
    sys.exit(main())
