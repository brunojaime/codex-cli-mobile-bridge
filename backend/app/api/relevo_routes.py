"""Relevo entre equipos: botón «Pasar a Batata» de la app.

El backend sólo lanza `scripts/relevo.py ir <destino> --todo` desacoplado (nueva sesión de
proceso) y expone su estado. Una sola ejecución a la vez: si hay una en curso se devuelve esa.
El script cierra ordenadamente todos los chats activos (incluido el del propio Bridge que lo
lanzó), así que no puede depender de ningún job del Bridge para sobrevivir.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.app.api.routes import get_message_service

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "relevo.py"
_lock = threading.Lock()

router = APIRouter(prefix="/relevo", tags=["relevo"])



def runs_dir() -> Path:
    path = Path(os.environ.get("RELEVO_RUNS_DIR", Path.home() / ".local/state/relevo/runs"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def hosts_file() -> Path:
    """Registro local de equipos, compartido con la flota (fuera del repo)."""
    return Path(os.environ.get("RELEVO_HOSTS_FILE") or os.environ.get("FLEET_REGISTRY")
                or Path.home() / ".config" / "codex-bridge" / "flota.json")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # un proceso zombie (terminado sin recolectar) no cuenta como vivo
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except OSError:
        return True


def _run_view(meta: dict[str, Any]) -> dict[str, Any]:
    folder = runs_dir() / meta["id"]
    log_lines = []
    log_path = folder / "progress.log"
    if log_path.exists():
        log_lines = [line for line in log_path.read_text(errors="ignore").splitlines() if line.strip()]
    result = None
    result_path = folder / "result.json"
    if result_path.exists() and result_path.stat().st_size:
        try:
            result = json.loads(result_path.read_text())
        except ValueError:
            result = None
    exit_path = folder / "exit_code"
    exit_code = int(exit_path.read_text()) if exit_path.exists() else None
    if exit_code is None and _alive(int(meta["pid"])):
        status = "running"
    elif exit_code == 0 and result is not None:
        status = "finished"
    else:
        status = "failed"
    projects = (result or {}).get("proyectos", [])
    return {
        **meta,
        "status": status,
        "exit_code": exit_code,
        "progress": log_lines[-12:],
        "projects": projects,
        "error": None if status != "failed" else (log_lines[-1] if log_lines else "El relevo terminó sin resultado"),
    }


def _latest() -> dict[str, Any] | None:
    metas = []
    for meta_path in runs_dir().glob("*/meta.json"):
        try:
            metas.append(json.loads(meta_path.read_text()))
        except ValueError:
            continue
    return max(metas, key=lambda m: m["started_at"]) if metas else None


class RelevoStartRequest(BaseModel):
    destination: str = Field(..., min_length=1, max_length=40, pattern=r"^[a-z0-9-]+$")


def _remote_bridge(cfg: dict[str, Any]) -> str | None:
    return cfg.get("tailnet_bridge") or (cfg.get("bridges") or [None])[0]


def _reachable(url: str, socks5: str | None = None) -> bool:
    import urllib.request

    if socks5:  # equipos con Tailscale en modo userspace salen por su proxy SOCKS
        try:
            res = subprocess.run(
                ["curl", "-s", "-m", "12", "-o", "/dev/null", "-w", "%{http_code}",
                 "--socks5-hostname", socks5, url.rstrip("/") + "/health"],
                capture_output=True, text=True, timeout=20)
            return res.stdout.strip().startswith("2")
        except Exception:
            return False
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/health", timeout=12) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


@router.get("/destinations")
def destinations(check: bool = True) -> dict[str, Any]:
    try:
        hosts = json.loads(hosts_file().read_text())["hosts"]
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=503, detail=f"Configuración de equipos no disponible: {exc}") from exc
    import socket
    from concurrent.futures import ThreadPoolExecutor

    me = socket.gethostname().lower()
    current = None
    socks = None
    candidates = []
    for name, cfg in hosts.items():
        if any(me == h.lower() for h in cfg.get("match_hostnames", [])):
            current, socks = name, cfg.get("socks5")
            continue
        configured = cfg.get("enabled", True) is not False and bool(_remote_bridge(cfg))
        candidates.append((name, cfg, configured))
    with ThreadPoolExecutor(max_workers=max(1, len(candidates))) as pool:
        reach = list(pool.map(
            lambda c: _reachable(_remote_bridge(c[1]), socks) if (check and c[2]) else c[2], candidates))
    items = []
    for (name, cfg, configured), ok in zip(candidates, reach):
        note = cfg.get("note") if not configured else (None if ok else "No responde ahora")
        items.append({"name": name, "label": cfg.get("label") or name.capitalize(),
                      "enabled": bool(configured and ok), "configured": configured,
                      "reachable": bool(ok), "note": note})
    return {"current": current, "destinations": items}


class ImportSessionRequest(BaseModel):
    workspace_path: str = Field(..., min_length=1, max_length=1000)
    title: str | None = Field(default=None, max_length=120)
    claude_session_id: str = Field(..., pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    transcript_gz_b64: str = Field(..., min_length=1)
    path_from: str | None = Field(default=None, max_length=1000)
    path_to: str | None = Field(default=None, max_length=1000)
    model: str | None = Field(default=None, max_length=120)


def claude_projects_root() -> Path:
    return Path(os.environ.get("CLAUDE_PROJECTS_DIR", Path.home() / ".claude" / "projects"))


def claude_project_dir(workspace_path: str) -> Path:
    import re

    return claude_projects_root() / re.sub(r"[^A-Za-z0-9]", "-", workspace_path)


@router.post("/import-session", status_code=201)
def import_session(payload: ImportSessionRequest, service=Depends(get_message_service)) -> dict[str, Any]:
    """Recibe la transcripción de una sesión de Claude de otro equipo y abre un chat que la retoma."""
    import base64
    import gzip

    workspace = Path(payload.workspace_path)
    if not workspace.is_dir():
        raise HTTPException(status_code=404, detail=f"La carpeta {workspace} no existe en este equipo")
    try:
        text = gzip.decompress(base64.b64decode(payload.transcript_gz_b64)).decode("utf-8")
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Transcripción ilegible: {exc}") from exc
    if payload.path_from and payload.path_to and payload.path_from != payload.path_to:
        text = text.replace(json.dumps(payload.path_from)[1:-1], json.dumps(payload.path_to)[1:-1])
    target_dir = claude_project_dir(str(workspace))
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{payload.claude_session_id}.jsonl"
    if target.exists():
        current = target.read_text(errors="ignore")
        # Ida y vuelta: la copia local es el comienzo de la misma conversación, que siguió en otro
        # equipo; se actualiza. Una sesión distinta con el mismo id nunca se pisa.
        if not text.startswith(current):
            raise HTTPException(status_code=409, detail="Ya existe en este equipo una sesión de Claude con ese id y otro contenido")
    tmp = target.with_suffix(".jsonl.tmp")
    tmp.write_text(text)
    tmp.replace(target)
    try:
        session = service.create_session_resuming_provider(
            title=payload.title, workspace_path=str(workspace),
            provider_session_id=f"claude:{payload.claude_session_id}", model=payload.model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"session_id": session.id, "provider_session_id": session.provider_session_id,
            "transcript_path": str(target), "lines": text.count("\n")}


@router.post("/runs", status_code=202)
def start_run(payload: RelevoStartRequest) -> dict[str, Any]:
    with _lock:
        latest = _latest()
        if latest is not None:
            view = _run_view(latest)
            if view["status"] == "running":
                return {**view, "already_running": True}
        names = {d["name"] for d in destinations(check=False)["destinations"] if d["configured"]}
        if payload.destination not in names:
            raise HTTPException(status_code=400, detail=f"Destino no habilitado: {payload.destination}")
        run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        folder = runs_dir() / run_id
        folder.mkdir(parents=True)
        # Un shell mínimo deja constancia del código de salida aunque el backend se reinicie.
        command = (
            f'"{sys.executable}" "{SCRIPT}" ir "{payload.destination}" --todo '
            f'> "{folder}/result.json" 2> "{folder}/progress.log"; echo $? > "{folder}/exit_code"'
        )
        process = subprocess.Popen(
            ["/bin/sh", "-c", command],
            cwd=str(REPO_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        threading.Thread(target=process.wait, daemon=True).start()  # evita procesos zombie
        meta = {"id": run_id, "destination": payload.destination, "pid": process.pid,
                "started_at": time.time()}
        (folder / "meta.json").write_text(json.dumps(meta))
        return {**_run_view(meta), "already_running": False}


@router.get("/runs/latest")
def latest_run() -> dict[str, Any]:
    latest = _latest()
    if latest is None:
        return {"status": "none"}
    return _run_view(latest)


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    meta_path = runs_dir() / Path(run_id).name / "meta.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail="Relevo no encontrado")
    return _run_view(json.loads(meta_path.read_text()))
