#!/usr/bin/env python3
"""Espejo de chats activos hacia los otros equipos (continuidad de la flota).

Corre cada minuto en los equipos con `"mirror": true` en el registro local de equipos (~/.config/codex-bridge/flota.json) (la Lenovo),
como proceso corto (timer de systemd/launchd): no queda nada residente en memoria.

Cada pasada:
1. Cerco al volver: si otro equipo ya retomó un chat de este equipo (adopción), cancela aquí
   sus trabajos activos y lo archiva, para que nunca corra en dos equipos a la vez.
2. Toma los chats con trabajo en curso o actividad reciente de los Bridges locales.
3. Envía a cada equipo su estado y, sólo si cambió, la transcripción de Claude (comprimida).

Uso: flota_espejo.py [--dry-run] [--bridges URL ...]
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import importlib.util  # noqa: E402

# Se carga el módulo por ruta para no importar todo el paquete del Bridge (memoria mínima).
_spec = importlib.util.spec_from_file_location(
    "fleet_service", REPO_ROOT / "backend/app/application/services/fleet_service.py")
fs = importlib.util.module_from_spec(_spec)
sys.modules["fleet_service"] = fs
_spec.loader.exec_module(fs)  # type: ignore[union-attr]

STATE = fs.JsonStore(fs.state_dir() / "espejo-envio.json",
                     {"sent": {}, "active": [], "fenced": {}, "last_peer_ok": {}})


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def parse_ts(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def sha256_file_upto(path: Path, size: int) -> str:
    digest = hashlib.sha256()
    left = size
    with open(path, "rb") as fh:
        while left > 0:
            chunk = fh.read(min(1 << 20, left))
            if not chunk:
                break
            digest.update(chunk)
            left -= len(chunk)
    return digest.hexdigest()


def prefix_sha256(path: Path, size: int) -> str:
    return sha256_file_upto(path, size)


def summarize(detail: dict, limit: int = 6) -> str:
    msgs = [m for m in detail.get("messages", []) if m.get("visibility", "visible") == "visible"
            and m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()]
    lines = []
    for m in msgs[-limit:]:
        who = "Bruno" if m["role"] == "user" else "Agente"
        text = " ".join(m["content"].split())
        lines.append(f"- **{who}:** {text[:700]}{'…' if len(text) > 700 else ''}")
    return "\n".join(lines)


def is_active(summary: dict, detail: dict | None) -> bool:
    run = (detail or {}).get("current_run") or {}
    return bool(summary.get("has_pending_messages") or run.get("is_active"))


def collect(bridges: list[str], recent_s: float, fenced: dict) -> list[dict]:
    now = time.time()
    out = []
    for base in bridges:
        try:
            rows = (fs.http_json("GET", base.rstrip("/") + "/sessions/page?limit=100", timeout=20) or {}).get("items") or []
        except fs.FleetHttpError as exc:
            try:
                rows = fs.http_json("GET", base.rstrip("/") + "/sessions?compact=true", timeout=30) or []
            except fs.FleetHttpError:
                log(f"aviso: no pude leer {base}: {exc}")
                continue
        for s in rows:
            if s.get("archived_at") or s["id"] in fenced:
                continue
            recent = now - parse_ts(s.get("updated_at")) <= recent_s
            if not (s.get("has_pending_messages") or recent):
                continue
            try:
                detail = fs.http_json("GET", f"{base.rstrip('/')}/sessions/{s['id']}?limit=12&transcript=window",
                                      timeout=20)
            except fs.FleetHttpError:
                detail = None
            provider = (detail or {}).get("provider_session_id") or s.get("provider_session_id") or ""
            agents = ((detail or s).get("agent_configuration") or {}).get("agents") or []
            if isinstance(agents, dict):
                agents = list(agents.values())
            generator = next((a for a in agents if a.get("agent_id") == "generator"), {})
            item = {"id": s["id"], "title": s.get("title"), "workspace_path": s.get("workspace_path"),
                    "provider_session_id": provider or None, "model": generator.get("model"),
                    "active": is_active(s, detail), "updated_at": s.get("updated_at"),
                    "summary": summarize(detail or {}), "bridge": base}
            if provider.startswith("claude:"):
                path = fs.claude_project_dir(s.get("workspace_path") or "") / f"{provider.split(':', 1)[1]}.jsonl"
                if path.exists():
                    item["_transcript_path"] = str(path)
            out.append(item)
    return out


def fence(hosts: dict, me: str, socks: str | None, bridges: list[str], dry: bool) -> list[dict]:
    """Chats de este equipo que otro ya retomó: se cancelan y archivan aquí."""
    state = STATE.read()
    fenced = state.get("fenced", {})
    done = []
    adopted: dict[str, dict] = {}
    for name, cfg in hosts.items():
        if name == me or cfg.get("enabled", True) is False or not fs.remote_url(cfg):
            continue
        try:
            for a in fs.http_json("GET", fs.remote_url(cfg).rstrip("/") + f"/fleet/adoptions?origin={me}",
                                  socks5=socks, timeout=10) or []:
                if a.get("status") == "adopted":
                    adopted.setdefault(a["origin_session_id"], a)
        except fs.FleetHttpError:
            continue
    for sid, rec in adopted.items():
        if sid in fenced:
            continue
        for base in bridges:
            try:
                detail = fs.http_json("GET", f"{base.rstrip('/')}/sessions/{sid}?limit=1&transcript=window",
                                      timeout=15)
            except fs.FleetHttpError:
                continue
            run = (detail or {}).get("current_run") or {}
            jobs = [st["job_id"] for st in run.get("stages", [])
                    if st.get("job_id") and st.get("job_status") in ("pending", "running", "queued")]
            if not dry:
                for job in jobs:
                    try:
                        fs.http_json("POST", f"{base.rstrip('/')}/jobs/{job}/cancel", {}, timeout=20)
                    except fs.FleetHttpError as exc:
                        log(f"aviso: no pude cancelar {job}: {exc}")
                try:
                    fs.http_json("PUT", f"{base.rstrip('/')}/sessions/{sid}/archive", {"archived": True}, timeout=20)
                except fs.FleetHttpError as exc:
                    log(f"aviso: no pude archivar {sid}: {exc}")
                fenced[sid] = {"at": time.time(), "moved_to": rec.get("host"), "new_session_id": rec.get("session_id"),
                               "cancelled_jobs": jobs, "bridge": base}
            done.append({"session_id": sid, "moved_to": rec.get("host"), "cancelled_jobs": jobs})
            break
    if not dry and done:
        STATE.update(lambda d: d.setdefault("fenced", {}).update(fenced))
    return done


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true", help="espejar aunque el equipo no tenga mirror:true")
    parser.add_argument("--bridges", nargs="*")
    args = parser.parse_args()

    hosts, cfg = fs.load_config()
    me = fs.self_host(hosts)
    if me is None:
        log("este equipo no figura en la configuración de equipos")
        return 2
    mine = hosts[me]
    if not (mine.get("mirror") or args.force):
        print(json.dumps({"host": me, "skipped": "mirror deshabilitado"}))
        return 0
    socks = mine.get("socks5")
    bridges = args.bridges or mine.get("mirror_bridges") or mine.get("bridges") or []
    report: dict = {"host": me, "at": time.time(), "peers": {}}

    report["fenced"] = fence(hosts, me, socks, bridges, args.dry_run)
    state = STATE.read()
    items = collect(bridges, float(cfg["mirror_recent_s"]), state.get("fenced", {}))
    by_id = {i["id"]: i for i in items}
    # chats que estaban activos y ya no figuran (archivados): se informan inactivos
    for sid in state.get("active", []):
        if sid not in by_id and sid not in state.get("fenced", {}):
            by_id[sid] = {"id": sid, "active": False}
    report["sessions"] = len(by_id)
    report["active"] = sorted(i["id"] for i in by_id.values() if i.get("active"))

    # Las transcripciones se leen en bloques sólo para el hash; el contenido se lee y comprime
    # recién al enviarlo y nunca se decodifica a texto (memoria acotada aunque pesen decenas de MB).
    texts: dict[str, tuple[Path, str]] = {}
    for item in by_id.values():
        path = item.pop("_transcript_path", None)
        if path:
            digest = hashlib.sha256()
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    digest.update(chunk)
            texts[item["id"]] = (Path(path), digest.hexdigest())
            item["transcript_sha"] = texts[item["id"]][1]

    sent_bytes = 0
    for name, peer in hosts.items():
        if name == me or peer.get("enabled", True) is False or not fs.remote_url(peer):
            continue
        base = fs.remote_url(peer).rstrip("/")
        try:
            known = fs.http_json("GET", f"{base}/fleet/mirror/{me}/hashes", socks5=socks, timeout=10) or {}
        except fs.FleetHttpError as exc:
            report["peers"][name] = f"sin conexión: {str(exc)[:120]}"
            continue
        payload = []
        for item in by_id.values():
            entry = dict(item)
            got = texts.get(item["id"])
            have = known.get(item["id"])
            if isinstance(have, str):  # receptor anterior: sólo informa el hash
                have = {"sha": have, "size": None}
            if got and (not have or have.get("sha") != got[1]):
                path, _sha = got
                size = path.stat().st_size
                offset = (have or {}).get("size")
                if offset and offset < size and prefix_sha256(path, offset) == have.get("sha"):
                    with open(path, "rb") as fh:
                        fh.seek(offset)
                        extra = fh.read(size - offset)
                    entry["transcript_append_gz_b64"] = base64.b64encode(gzip.compress(extra)).decode()
                    entry["transcript_offset"] = offset
                    entry["transcript_sha"] = sha256_file_upto(path, size)
                    sent_bytes += len(entry["transcript_append_gz_b64"])
                else:
                    data = path.read_bytes()  # el archivo sigue creciendo: hash de lo que se manda
                    entry["transcript_sha"] = hashlib.sha256(data).hexdigest()
                    entry["transcript_gz_b64"] = base64.b64encode(gzip.compress(data)).decode()
                    sent_bytes += len(entry["transcript_gz_b64"])
            payload.append(entry)
        if args.dry_run:
            report["peers"][name] = f"dry-run: {len(payload)} chats"
            continue
        try:
            res = fs.http_json("POST", f"{base}/fleet/mirror", {"origin": me, "sent_at": time.time(),
                                                                 "sessions": payload},
                               socks5=socks, timeout=60)
            report["peers"][name] = res
            STATE.update(lambda d, n=name: d.setdefault("last_peer_ok", {}).__setitem__(n, time.time()))
        except fs.FleetHttpError as exc:
            report["peers"][name] = f"error: {str(exc)[:160]}"
    report["sent_kb"] = round(sent_bytes / 1024, 1)
    if not args.dry_run:
        STATE.update(lambda d: d.__setitem__("active", report["active"]))
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
