#!/usr/bin/env python3
"""Vuelta atrás de docs/duenos.md: devuelve cada ejecución y su resultado sin ver al rol que la pidió. Con el Bridge apagado.

Uso: devolver_duenos.py <carpeta .data> [--aplicar]. Sin --aplicar sólo muestra. No borra nada y guarda una copia."""
import json
import os
import shutil
import sys
import time
from pathlib import Path


def give_back(data: dict) -> list[str]:
    moved = {}
    for record in data["delegations"]:
        if record.get("asked_by"):
            moved[record["id"]] = record["role"] = record.pop("asked_by")
    for notice in data["notices"]:
        if notice.get("delegation_id") in moved and not notice.get("seen_at"):
            notice["role_id"] = moved[notice["delegation_id"]]
    return list(moved)


def main() -> None:
    path = Path(sys.argv[1]).expanduser() / "voice_delegations.json"
    data = json.loads(path.read_text())
    moved = give_back(data)
    print(f"{len(moved)} ejecuciones: {' '.join(moved)}")
    if "--aplicar" not in sys.argv or not moved:
        return
    copy = path.with_name(f"{path.name}.antes-{int(time.time())}")
    shutil.copy2(path, copy)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    os.chmod(part, path.stat().st_mode & 0o777)
    os.replace(part, path)
    print(f"Listo. Copia: {copy}")


if __name__ == "__main__":
    main()
