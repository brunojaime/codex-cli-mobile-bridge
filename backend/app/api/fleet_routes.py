"""Flota: estado de los equipos, elección de equipo para chats nuevos y continuidad.

Endpoints (todos bajo /fleet):
- GET  /status                    estado de ESTE equipo (memoria, carga, trabajos, versión)
- GET  /peers                     estado de todos los equipos (None = no responde)
- GET  /overview                  equipos + chats de todos + preguntas pendientes (para el front)
- POST /placements                elegir equipo y crear el chat (puede quedar esperando respuesta)
- GET  /placements[/{id}]         registros; el vencimiento de la pregunta se resuelve aquí también
- POST /placements/{id}/answer    respuesta a «¿Lo corro en la Lenovo?» (titular o agente autorizado)
- POST/DELETE /overload           simular carga (pruebas, mantenimiento) con vencimiento
- POST /preferences               «Sí por 4 horas» propagado entre equipos
- POST /mirror, GET /mirror/{origin}/hashes   espejo de chats activos de otro equipo
- POST /adopt, GET/POST /adoptions            continuidad cuando un equipo deja de responder

Sólo existe si el equipo tiene registro local (~/.config/codex-bridge/flota.json) con clave de
flota. Los endpoints entre Bridges exigen la cabecera X-Fleet-Key; los que usa el front
(overview, crear/consultar/responder una ubicación) quedan abiertos como el resto del Bridge.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from backend.app.application.services import fleet_service as fs

log = logging.getLogger(__name__)

CHOICES_YES = {"yes", "si", "sí", "lenovo", "confirm"}
CHOICES_YES_REMEMBER = {"yes_4h", "si_4h", "remember", "lenovo_4h"}
CHOICES_NO = {"no", "fallback", "batata", "decline"}

CONTINUATION = (
    "CONTINUIDAD AUTOMÁTICA: {origin} dejó de responder durante más de {minutes} minutos mientras "
    "este chat trabajaba, así que el sistema lo pasó a {target}.\n"
    "- Carpeta en este equipo: {workspace}\n"
    "- Retomá el trabajo desde donde quedó. Antes revisá el estado de los archivos y de git: los "
    "cambios llegan por Syncthing y puede faltar lo último que {origin} no llegó a enviar.\n"
    "- No ejecutes `relevo` ni intentes devolver el trabajo a {origin}.\n"
)


class PlacementRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    workspace_path: str | None = Field(default=None, max_length=1000)
    agent_profile_id: str | None = Field(default=None, max_length=120)
    turn_summaries_enabled: bool = False
    message: str | None = Field(default=None, max_length=200_000)
    origin_host: str | None = Field(default=None, max_length=40)
    client_request_id: str | None = Field(default=None, max_length=120)


class AnswerRequest(BaseModel):
    choice: str = Field(..., min_length=1, max_length=20)
    by: str = Field(default="titular", max_length=60)


class OverloadRequest(BaseModel):
    minutes: float = Field(default=15, gt=0, le=24 * 60)
    reason: str = Field(default="simulación", max_length=200)


class PreferencesRequest(BaseModel):
    remember: dict[str, float] = Field(default_factory=dict)


class MirrorSession(BaseModel):
    id: str
    title: str | None = None
    workspace_path: str | None = None
    provider_session_id: str | None = None
    model: str | None = None
    active: bool = False
    updated_at: str | None = None
    summary: str | None = None
    bridge: str | None = None
    transcript_sha: str | None = None
    transcript_gz_b64: str | None = None
    # envío incremental: sólo lo agregado al final desde `transcript_offset` (bytes)
    transcript_append_gz_b64: str | None = None
    transcript_offset: int | None = None


class MirrorRequest(BaseModel):
    origin: str = Field(..., pattern=r"^[a-z0-9-]+$")
    sent_at: float | None = None
    sessions: list[MirrorSession] = Field(default_factory=list)


class SimulateDownRequest(BaseModel):
    host: str = Field(..., pattern=r"^[a-z0-9-]+$")
    minutes: float = Field(default=15, gt=0, le=240)
    only_sessions: list[str] | None = None
    reason: str = Field(default="prueba de continuidad", max_length=200)


class AdoptRequest(BaseModel):
    origin: str = Field(..., pattern=r"^[a-z0-9-]+$")
    session_ids: list[str] | None = None
    reason: str = Field(default="equipo sin respuesta", max_length=300)
    coordinator: str | None = None


class AdoptionRecord(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Fleet:
    """Estado y lógica de flota de este Bridge. Una instancia por proceso."""

    def __init__(self, container: Any):
        self.container = container
        hosts, cfg = fs.load_config()
        self.fleet_cfg = cfg
        self.tracker = fs.LoadTracker(cfg)
        sd = fs.state_dir()
        self.placements = fs.JsonStore(sd / "placements.json", {"items": []})
        self.prefs = fs.JsonStore(sd / "preferencias.json", {"remember": {}})
        self.adoptions = fs.JsonStore(sd / "adopciones.json", {"items": []})
        self.seen = fs.JsonStore(sd / "vistos.json", {"hosts": {}})
        self.simulation = fs.JsonStore(sd / "simulacion.json", {"down": {}})
        self._cache: dict[str, tuple[float, Any]] = {}
        self._cache_lock = threading.Lock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.monitor_enabled = False

    # ------------------------------------------------------------ config
    @property
    def config(self) -> tuple[dict[str, dict], dict[str, Any], str | None]:
        hosts, cfg = fs.load_config()
        self.fleet_cfg = cfg
        return hosts, cfg, fs.self_host(hosts)

    def _cached(self, key: str, ttl: float, fn):
        now = time.time()
        with self._cache_lock:
            hit = self._cache.get(key)
            if hit and now - hit[0] < ttl:
                return hit[1]
        value = fn()
        with self._cache_lock:
            self._cache[key] = (time.time(), value)
        return value

    def invalidate(self, prefix: str = "") -> None:
        with self._cache_lock:
            for key in list(self._cache):
                if key.startswith(prefix):
                    del self._cache[key]

    # ------------------------------------------------------------ estado local
    def local_status(self) -> dict[str, Any]:
        hosts, cfg, me = self.config
        from backend.app.domain.entities.job import JobStatus

        running = pending = 0
        try:
            for job in self.container.message_service.list_summary_jobs():
                if job.status == JobStatus.RUNNING:
                    running += 1
                elif job.status == JobStatus.PENDING:
                    pending += 1
        except Exception as exc:  # pragma: no cover - persistencia caída
            log.warning("fleet: no pude contar trabajos: %s", exc)
        memory = self.tracker.last() or self.tracker.sample()
        sustained, since = self.tracker.sustained()
        forced = fs.forced_overload()
        reasons = []
        if forced:
            reasons.append(f"carga simulada: {forced.get('reason', '')}".strip())
        if sustained:
            reasons.append("poca memoria sostenida")
        if pending >= int(cfg["queue_limit"]):
            reasons.append(f"{pending} trabajos en cola")
        settings = self.container.settings
        try:
            from backend.app.api.routes import _backend_commit
            commit = _backend_commit()
        except Exception:
            commit = None
        return {
            "host": me,
            "label": fs.label(hosts, me),
            "server_name": settings.server_name,
            "commit": commit,
            "memory": memory,
            "pressured_now": fs.is_pressured(memory, cfg),
            "overloaded": bool(reasons),
            "overloaded_reasons": reasons,
            "pressured_since": since,
            "forced": forced,
            "jobs": {"running": running, "pending": pending},
            "monitor": self.monitor_enabled,
            "ts": time.time(),
        }

    def simulated_down(self, host: str) -> dict[str, Any] | None:
        """Corte simulado (pruebas): este Bridge trata a `host` como caído hasta `until`."""
        rec = (self.simulation.read().get("down") or {}).get(host)
        if rec and float(rec.get("until", 0)) > time.time():
            return rec
        return None

    def peer_status(self, host: str, *, fresh: bool = False) -> dict[str, Any] | None:
        hosts, _cfg, me = self.config
        if host != me and self.simulated_down(host):
            return None
        if host == me:
            return self._cached("status:self", 0 if fresh else 5, self.local_status)

        def fetch() -> dict[str, Any] | None:
            cfg = hosts.get(host) or {}
            if cfg.get("enabled", True) is False:
                return None
            url = fs.remote_url(cfg)
            if not url:
                return None
            socks = (hosts.get(me) or {}).get("socks5")
            try:
                return fs.http_json("GET", url.rstrip("/") + "/fleet/status", socks5=socks, timeout=8)
            except fs.FleetHttpError as exc:
                if exc.status == 404:  # Bridge sin la flota todavía: responde, sin métricas
                    try:
                        health = fs.http_json("GET", url.rstrip("/") + "/health", socks5=socks, timeout=8)
                        return {"host": host, "label": fs.label(hosts, host), "fleet": False,
                                "overloaded": False, "commit": (health or {}).get("backend_commit")}
                    except fs.FleetHttpError:
                        return None
                return None

        return self._cached(f"status:{host}", 0 if fresh else 10, fetch)

    def statuses(self, *, fresh: bool = False) -> dict[str, dict | None]:
        hosts, _cfg, _me = self.config
        names = list(hosts)
        with ThreadPoolExecutor(max_workers=max(1, len(names))) as pool:
            results = list(pool.map(lambda h: self.peer_status(h, fresh=fresh), names))
        return dict(zip(names, results))

    # ------------------------------------------------------------ preferencias
    def remembered(self) -> dict[str, float]:
        data = self.prefs.read()
        now = time.time()
        return {h: float(t) for h, t in (data.get("remember") or {}).items() if float(t) > now}

    def merge_remember(self, remember: dict[str, float]) -> dict[str, float]:
        def apply(data):
            current = data.setdefault("remember", {})
            for host, until in remember.items():
                current[host] = max(float(current.get(host, 0)), float(until))
            return dict(current)
        return self.prefs.update(apply)

    def broadcast(self, path: str, body: Any) -> dict[str, str]:
        hosts, _cfg, me = self.config
        socks = (hosts.get(me) or {}).get("socks5")
        out: dict[str, str] = {}
        for name, cfg in hosts.items():
            if name == me or cfg.get("enabled", True) is False:
                continue
            url = fs.remote_url(cfg)
            if not url:
                continue
            try:
                fs.http_json("POST", url.rstrip("/") + path, body, socks5=socks, timeout=10)
                out[name] = "ok"
            except fs.FleetHttpError as exc:
                out[name] = str(exc)[:160]
        return out

    # ------------------------------------------------------------ placements
    def _find(self, data: dict, placement_id: str) -> dict | None:
        return next((p for p in data["items"] if p["id"] == placement_id), None)

    def get_placement(self, placement_id: str) -> dict[str, Any]:
        self.resolve_expired()
        rec = self._find(self.placements.read(), placement_id)
        if rec is None:
            raise HTTPException(404, "Pedido de ubicación inexistente")
        return self._view(rec)

    def _view(self, rec: dict) -> dict[str, Any]:
        hosts, _cfg, _me = self.config
        view = dict(rec)
        q = rec.get("question")
        if q and rec.get("status") == "question":
            view["question"] = {**q, "host_label": fs.label(hosts, q.get("host")),
                                "fallback_label": fs.label(hosts, q.get("fallback")),
                                "seconds_left": max(0, int(q["deadline"] - time.time()))}
        return view

    def create_placement(self, req: PlacementRequest) -> dict[str, Any]:
        hosts, cfg, me = self.config
        if req.client_request_id:  # idempotencia ante reintentos del cliente
            existing = next((p for p in self.placements.read()["items"]
                             if p.get("client_request_id") == req.client_request_id), None)
            if existing:
                return self._view(existing)
        now = time.time()
        statuses = self.with_workspace(self.statuses(fresh=True), req.workspace_path,
                                       req.origin_host or me)
        decision = fs.decide(cfg["order"], statuses, hosts, cfg["confirm_hosts"], self.remembered(), now)
        rec: dict[str, Any] = {
            "id": fs.new_id("ubicacion"),
            "created_at": now,
            "decided_on": me,
            "origin_host": req.origin_host or me,
            "client_request_id": req.client_request_id,
            "request": req.model_dump(exclude={"client_request_id"}),
            "decision": decision.to_dict(),
            "status": "deciding",
        }
        if decision.ask:
            rec["status"] = "question"
            rec["question"] = {"host": decision.ask, "fallback": decision.fallback,
                               "asked_at": now, "deadline": now + float(cfg["question_timeout_s"]),
                               "text": f"{decision.reason.split(';')[0].strip().capitalize()}. "
                                       f"¿Lo corro en la {fs.label(hosts, decision.ask)}?"}
            self.placements.update(lambda d: d["items"].append(rec))
            return self._view(rec)
        if decision.host is None:
            rec["status"] = "failed"
            rec["error"] = decision.reason
            self.placements.update(lambda d: d["items"].append(rec))
            return self._view(rec)
        rec["status"] = "placing"
        self.placements.update(lambda d: d["items"].append(rec))
        return self._execute(rec["id"], decision.host, decision.reason, decided_by="selector")

    def path_exists(self, host: str, path: str) -> bool:
        hosts, _cfg, me = self.config
        if host == me:
            return Path(path).is_dir()
        url = fs.remote_url(hosts.get(host) or {})
        if not url:
            return False
        from urllib.parse import quote
        try:
            res = fs.http_json("GET", f"{url.rstrip('/')}/fleet/path?path={quote(path)}",
                               socks5=(hosts.get(me) or {}).get("socks5"), timeout=8)
            return bool((res or {}).get("exists"))
        except fs.FleetHttpError as exc:
            return exc.status == 404  # Bridge sin la flota: no se puede saber, se intenta

    def with_workspace(self, statuses: dict[str, dict | None], workspace: str | None,
                       origin: str) -> dict[str, dict | None]:
        """Marca los equipos que responden pero no tienen la carpeta del proyecto."""
        if not workspace:
            return statuses
        hosts, _cfg, _me = self.config
        src_root = (hosts.get(origin) or {}).get("projects_root")
        out = dict(statuses)
        names = [h for h, st in statuses.items() if st is not None]

        def check(name: str) -> tuple[str, bool]:
            mapped = fs.map_path(workspace, src_root, (hosts.get(name) or {}).get("projects_root"))
            return name, self.path_exists(name, mapped)
        with ThreadPoolExecutor(max_workers=max(1, len(names))) as pool:
            for name, exists in pool.map(check, names):
                if not exists:
                    out[name] = {**(statuses[name] or {}), "missing_workspace": True}
        return out

    def _claim(self, placement_id: str, expected: str) -> dict | None:
        """Compare-and-set a `placing`: evita ejecutar dos veces (respuesta y vencimiento a la vez)."""
        def apply(data):
            rec = self._find(data, placement_id)
            if rec is None or rec.get("status") != expected:
                return None
            rec["status"] = "placing"
            return dict(rec)
        return self.placements.update(apply)

    def _execute(self, placement_id: str, host: str, reason: str, *, decided_by: str) -> dict[str, Any]:
        hosts, _cfg, me = self.config
        rec = self._find(self.placements.read(), placement_id)
        assert rec is not None
        req = rec["request"]
        origin = rec.get("origin_host") or me
        target_cfg = hosts.get(host) or {}
        workspace = req.get("workspace_path")
        if workspace:
            workspace = fs.map_path(workspace, (hosts.get(origin) or {}).get("projects_root"),
                                    target_cfg.get("projects_root"))
        body: dict[str, Any] = {"title": req.get("title"),
                                "turn_summaries_enabled": bool(req.get("turn_summaries_enabled"))}
        if workspace:
            body["workspace_path"] = workspace
        if req.get("agent_profile_id") and host == origin:
            body["agent_profile_id"] = req["agent_profile_id"]
        url = fs.url_for(host, hosts, me)
        socks = (hosts.get(me) or {}).get("socks5") if host != me else None
        result: dict[str, Any] = {"host": host, "label": fs.label(hosts, host),
                                  "app_url": target_cfg.get("app_url"), "workspace_path": workspace,
                                  "reason": reason, "decided_by": decided_by, "at": time.time()}
        status, error = "placed", None
        try:
            session = fs.http_json("POST", url.rstrip("/") + "/sessions", body, socks5=socks, timeout=30)
            result["session_id"] = session["id"]
            result["workspace_path"] = session.get("workspace_path") or workspace
            if req.get("message"):
                job = fs.http_json("POST", f"{url.rstrip('/')}/sessions/{session['id']}/messages",
                                   {"message": req["message"]}, socks5=socks, timeout=30)
                result["job_id"] = (job or {}).get("job_id") or (job or {}).get("id")
        except fs.FleetHttpError as exc:
            status, error = "failed", str(exc)[:400]

        def apply(data):
            current = self._find(data, placement_id)
            current["status"] = status
            current["result"] = result
            if error:
                current["error"] = error
            return dict(current)
        final = self.placements.update(apply)
        self.invalidate("overview")
        return self._view(final)

    def answer(self, placement_id: str, choice: str, by: str) -> dict[str, Any]:
        hosts, cfg, me = self.config
        choice = choice.strip().lower()
        rec = self._find(self.placements.read(), placement_id)
        if rec is None:
            raise HTTPException(404, "Pedido de ubicación inexistente")
        if rec.get("status") != "question":
            return self._view(rec)  # ya resuelto: idempotente
        question = rec["question"]
        if choice in CHOICES_YES | CHOICES_YES_REMEMBER:
            target = question["host"]
            remember = choice in CHOICES_YES_REMEMBER
            reason = (f"Mac cargada; {fs.label(hosts, target)} confirmada por {by}"
                      + (f" (por {cfg['remember_hours']} h)" if remember else ""))
        elif choice in CHOICES_NO:
            remember = False
            target = question.get("fallback")
            if not target:
                alt = fs.decide(cfg["order"], self.with_workspace(
                    self.statuses(fresh=True), rec["request"].get("workspace_path"),
                    rec.get("origin_host") or me), hosts, cfg["confirm_hosts"],
                    {}, time.time(), exclude={question["host"]})
                target = alt.host or question["host"]
            reason = f"Mac cargada; {fs.label(hosts, question['host'])} rechazada por {by}"
        else:
            raise HTTPException(422, f"Respuesta no válida: {choice}")
        if self._claim(placement_id, "question") is None:
            return self.get_placement(placement_id)

        def note(data):
            current = self._find(data, placement_id)
            current["answer"] = {"choice": choice, "by": by, "at": time.time()}
        self.placements.update(note)
        if remember:
            until = time.time() + float(cfg["remember_hours"]) * 3600
            self.merge_remember({question["host"]: until})
            self.broadcast("/fleet/preferences", {"remember": {question["host"]: until}})
        return self._execute(placement_id, target, reason, decided_by=by)

    def resolve_expired(self) -> list[str]:
        hosts, cfg, _me = self.config
        now = time.time()
        expired = [p for p in self.placements.read()["items"]
                   if p.get("status") == "question" and float(p["question"]["deadline"]) <= now]
        done = []
        for rec in expired:
            question = rec["question"]
            target = question.get("fallback")
            if not target:
                alt = fs.decide(cfg["order"], self.with_workspace(
                    self.statuses(fresh=True), rec["request"].get("workspace_path"),
                    rec.get("origin_host") or _me), hosts, cfg["confirm_hosts"],
                    {}, now, exclude={question["host"]})
                target = alt.host or question["host"]
            if self._claim(rec["id"], "question") is None:
                continue

            def note(data, pid=rec["id"]):
                current = self._find(data, pid)
                current["answer"] = {"choice": "timeout", "by": "sin respuesta", "at": time.time()}
            self.placements.update(note)
            minutes = round(float(cfg["question_timeout_s"]) / 60)
            self._execute(rec["id"], target,
                          f"Mac cargada; sin respuesta en {minutes} min sobre {fs.label(hosts, question['host'])}",
                          decided_by="vencimiento")
            done.append(rec["id"])
        return done

    def list_placements(self, status: str | None, limit: int) -> list[dict[str, Any]]:
        self.resolve_expired()
        items = self.placements.read()["items"]
        if status:
            items = [p for p in items if p.get("status") == status]
        return [self._view(p) for p in items[-limit:]][::-1]

    # ------------------------------------------------------------ overview para el front
    def overview(self, with_sessions: bool, limit: int) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            hosts, cfg, me = self.config
            statuses = self.statuses()
            socks = (hosts.get(me) or {}).get("socks5")
            out_hosts = []
            for name in cfg["order"] + [h for h in hosts if h not in cfg["order"]]:
                if name not in hosts:
                    continue
                st = statuses.get(name)
                out_hosts.append({
                    "name": name, "label": fs.label(hosts, name), "app_url": hosts[name].get("app_url"),
                    "reachable": st is not None, "overloaded": bool(st and st.get("overloaded")),
                    "overloaded_reasons": (st or {}).get("overloaded_reasons") or [],
                    "fleet": bool(st and st.get("fleet", True)), "commit": (st or {}).get("commit"),
                    "memory": (st or {}).get("memory"), "jobs": (st or {}).get("jobs"),
                    "is_self": name == me, "confirm": name in cfg["confirm_hosts"],
                })
            sessions: list[dict[str, Any]] = []
            questions: list[dict[str, Any]] = []

            def fetch(name: str) -> tuple[list, list]:
                if statuses.get(name) is None:
                    return [], []
                url = fs.url_for(name, hosts, me)
                peer_socks = socks if name != me else None
                got_sessions, got_questions = [], []
                if with_sessions:
                    try:
                        try:  # listado paginado: liviano aunque el equipo tenga cientos de chats
                            rows = (fs.http_json("GET", url.rstrip("/") + f"/sessions/page?limit={min(limit, 100)}",
                                                 socks5=peer_socks, timeout=12) or {}).get("items") or []
                        except fs.FleetHttpError as exc:
                            if exc.status not in (404, 405):
                                raise
                            rows = fs.http_json("GET", url.rstrip("/") + "/sessions?compact=true",
                                                socks5=peer_socks, timeout=20) or []
                        rows = [r for r in rows if not r.get("archived_at")][:limit]
                        for r in rows:
                            got_sessions.append({
                                "host": name, "host_label": fs.label(hosts, name),
                                "app_url": hosts[name].get("app_url"),
                                "id": r["id"], "title": r.get("title"),
                                "workspace_path": r.get("workspace_path"),
                                "workspace_name": r.get("workspace_name"),
                                "updated_at": r.get("updated_at"),
                                "last_message_at": r.get("last_message_at"),
                                "last_message_preview": r.get("last_message_preview"),
                                "running": bool(r.get("has_pending_messages")),
                            })
                    except Exception as exc:  # un equipo lento o raro no tumba el panel
                        log.info("fleet overview: sesiones de %s no disponibles: %s", name, exc)
                if name == me:
                    got_questions = self.list_placements("question", 20)
                elif (statuses.get(name) or {}).get("fleet", True):
                    try:
                        got_questions = fs.http_json(
                            "GET", url.rstrip("/") + "/fleet/placements?status=question",
                            socks5=peer_socks, timeout=8) or []
                    except fs.FleetHttpError:
                        got_questions = []
                return got_sessions, got_questions

            with ThreadPoolExecutor(max_workers=max(1, len(hosts))) as pool:
                for got_sessions, got_questions in pool.map(fetch, list(hosts)):
                    sessions.extend(got_sessions)
                    for q in got_questions:
                        q["answer_via"] = fs.label(hosts, q.get("decided_on"))
                        q["answer_url"] = (hosts.get(q.get("decided_on")) or {}).get("app_url")
                        questions.append(q)
            sessions.sort(key=lambda s: s.get("updated_at") or "", reverse=True)
            placed = {}
            for p in self.placements.read()["items"][-200:]:
                res = p.get("result") or {}
                if res.get("session_id"):
                    placed[res["session_id"]] = {"host": res.get("host"), "label": res.get("label"),
                                                 "reason": res.get("reason"),
                                                 "decided_by": res.get("decided_by")}
            for s in sessions:
                if s["id"] in placed:
                    s["placement"] = placed[s["id"]]
            adopted = self.adoptions.read()["items"][-50:]
            return {"self": me, "self_label": fs.label(hosts, me), "order": cfg["order"],
                    "hosts": out_hosts, "sessions": sessions, "questions": questions,
                    "adoptions": adopted, "remembered": self.remembered(), "ts": time.time()}

        return self._cached(f"overview:{int(with_sessions)}:{limit}", 8, build)

    # ------------------------------------------------------------ espejo y continuidad
    def store_mirror(self, req: MirrorRequest) -> dict[str, Any]:
        folder = fs.mirror_dir(req.origin)
        stored = 0
        for s in req.sessions:
            if not re.fullmatch(r"[A-Za-z0-9-]{1,80}", s.id):
                raise HTTPException(422, f"Id de chat inválido: {s.id[:40]}")
            meta_path = folder / f"{s.id}.json"
            meta: dict[str, Any] = {}
            if meta_path.exists():
                try:
                    meta = json.loads(meta_path.read_text())
                except ValueError:
                    meta = {}
            # sólo se actualizan los campos enviados: un aviso «ya no está activo» no borra el resto
            transcript_fields = {"transcript_gz_b64", "transcript_append_gz_b64", "transcript_offset",
                                 "transcript_sha"}
            meta.update({k: v for k, v in s.model_dump(exclude=transcript_fields).items()
                         if v is not None or k not in meta})
            meta["received_at"] = time.time()
            raw_path = folder / f"{s.id}.jsonl"
            if s.transcript_gz_b64:
                raw = gzip.decompress(base64.b64decode(s.transcript_gz_b64))
                if s.transcript_sha and hashlib.sha256(raw).hexdigest() != s.transcript_sha:
                    raise HTTPException(422, f"Transcripción alterada en {s.id}")
                tmp = folder / f"{s.id}.jsonl.tmp"
                tmp.write_bytes(raw)
                tmp.replace(raw_path)
                (folder / f"{s.id}.jsonl.gz").unlink(missing_ok=True)
                meta["transcript_sha"] = hashlib.sha256(raw).hexdigest()
                meta["transcript_size"] = len(raw)
                stored += 1
            elif s.transcript_append_gz_b64:
                extra = gzip.decompress(base64.b64decode(s.transcript_append_gz_b64))
                current = raw_path.stat().st_size if raw_path.exists() else -1
                if current != s.transcript_offset:
                    raise HTTPException(409, f"Desfase en {s.id}: tengo {current} bytes, llegó desde {s.transcript_offset}")
                with open(raw_path, "ab") as fh:
                    fh.write(extra)
                digest = file_sha256(raw_path)
                if s.transcript_sha and digest != s.transcript_sha:
                    with open(raw_path, "r+b") as fh:
                        fh.truncate(current)
                    raise HTTPException(422, f"Transcripción alterada en {s.id}")
                meta["transcript_sha"] = digest
                meta["transcript_size"] = current + len(extra)
                stored += 1
            meta_path.write_text(json.dumps(meta, ensure_ascii=False))
        self._mark_seen(req.origin, "mirror")
        return {"origin": req.origin, "sessions": len(req.sessions), "transcripts": stored}

    def mirror_hashes(self, origin: str) -> dict[str, dict | None]:
        folder = fs.mirror_dir(origin)
        out = {}
        for meta_path in folder.glob("*.json"):
            try:
                meta = json.loads(meta_path.read_text())
            except ValueError:
                continue
            raw_path = folder / f"{meta['id']}.jsonl"
            if raw_path.exists() and meta.get("transcript_sha"):
                out[meta["id"]] = {"sha": meta["transcript_sha"], "size": raw_path.stat().st_size}
            else:
                out[meta["id"]] = None
        return out

    def _mark_seen(self, host: str, how: str) -> None:
        if self.simulated_down(host):
            return

        def apply(data):
            rec = data["hosts"].setdefault(host, {})
            rec["last_ok"] = time.time()
            rec["last_ok_via"] = how
            rec.pop("down_since", None)
        self.seen.update(apply)

    def adopted_ids(self, origin: str) -> set[str]:
        return {a["origin_session_id"] for a in self.adoptions.read()["items"]
                if a.get("origin") == origin and a.get("status") == "adopted"}

    def record_adoptions(self, items: list[dict[str, Any]]) -> int:
        def apply(data):
            known = {(a.get("origin"), a.get("origin_session_id")) for a in data["items"]}
            added = 0
            for item in items:
                key = (item.get("origin"), item.get("origin_session_id"))
                if key not in known:
                    data["items"].append(item)
                    known.add(key)
                    added += 1
            return added
        return self.adoptions.update(apply)

    def adopt(self, req: AdoptRequest) -> dict[str, Any]:
        """Retoma en ESTE equipo los chats activos espejados de `origin`."""
        hosts, cfg, me = self.config
        folder = fs.mirror_dir(req.origin)
        already = self.adopted_ids(req.origin)
        service = self.container.message_service
        results = []
        for meta_path in sorted(folder.glob("*.json")):
            meta = json.loads(meta_path.read_text())
            sid = meta["id"]
            if req.session_ids is not None and sid not in req.session_ids:
                continue
            if req.session_ids is None and not meta.get("active"):
                continue
            if sid in already:
                results.append({"origin_session_id": sid, "status": "already"})
                continue
            src_root = (hosts.get(req.origin) or {}).get("projects_root")
            workspace = fs.map_path(meta.get("workspace_path") or "", src_root,
                                    (hosts.get(me) or {}).get("projects_root"))
            item = {"origin": req.origin, "origin_session_id": sid, "host": me,
                    "label": fs.label(hosts, me), "app_url": (hosts.get(me) or {}).get("app_url"),
                    "title": meta.get("title"), "workspace_path": workspace,
                    "reason": req.reason, "coordinator": req.coordinator or me, "at": time.time()}
            if not workspace or not Path(workspace).is_dir():
                item.update(status="failed", error=f"La carpeta {workspace or '?'} no existe en {fs.label(hosts, me)}")
                results.append(item)
                continue
            title = f"{(meta.get('title') or 'Chat')[:150]} (desde {fs.label(hosts, req.origin)})"
            provider = meta.get("provider_session_id") or ""
            transcript = folder / f"{sid}.jsonl"
            legacy = folder / f"{sid}.jsonl.gz"
            try:
                if provider.startswith("claude:") and (transcript.exists() or legacy.exists()):
                    claude_id = provider.split(":", 1)[1]
                    blob = transcript.read_bytes() if transcript.exists() else gzip.decompress(legacy.read_bytes())
                    text = blob.decode("utf-8", errors="replace")
                    src_ws = meta.get("workspace_path") or ""
                    if src_ws and src_ws != workspace:
                        text = text.replace(json.dumps(src_ws)[1:-1], json.dumps(workspace)[1:-1])
                    target_dir = fs.claude_project_dir(workspace)
                    target_dir.mkdir(parents=True, exist_ok=True)
                    target = target_dir / f"{claude_id}.jsonl"
                    if target.exists() and not text.startswith(target.read_text(errors="ignore")):
                        raise ValueError("Ya existe otra sesión de Claude con ese id en este equipo")
                    tmp = target.with_suffix(".jsonl.tmp")
                    tmp.write_text(text)
                    tmp.replace(target)
                    session = service.create_session_resuming_provider(
                        title=title, workspace_path=workspace,
                        provider_session_id=provider, model=meta.get("model"))
                    item["mode"] = "claude_resume"
                else:
                    session = service.create_session(title=title, workspace_path=workspace)
                    item["mode"] = "summary"
                minutes = round(float(cfg["adopt_after_s"]) / 60)
                message = CONTINUATION.format(origin=fs.label(hosts, req.origin), minutes=minutes,
                                              target=fs.label(hosts, me), workspace=workspace)
                if item["mode"] == "summary" and meta.get("summary"):
                    message += "\nContexto del chat original (últimos mensajes):\n" + meta["summary"]
                job = service.submit_message(message, session_id=session.id)
                item.update(status="adopted", session_id=session.id, job_id=job.id)
            except Exception as exc:
                item.update(status="failed", error=str(exc)[:300])
            results.append(item)
        new_items = [r for r in results if r.get("status") in ("adopted", "failed")]
        self.record_adoptions([r for r in new_items if r.get("status") == "adopted"])
        if any(r.get("status") == "adopted" for r in new_items):
            self.broadcast("/fleet/adoptions", {"items": [r for r in new_items if r.get("status") == "adopted"]})
        self.invalidate("overview")
        return {"host": me, "origin": req.origin, "results": results}

    def monitor_pass(self) -> dict[str, Any]:
        """Detecta equipos caídos con chats activos espejados y coordina su continuidad."""
        hosts, cfg, me = self.config
        statuses = self.statuses(fresh=True)
        now = time.time()

        def track(data):
            for name, st in statuses.items():
                rec = data["hosts"].setdefault(name, {})
                if st is not None:
                    rec["last_ok"] = now
                    rec.pop("down_since", None)
                else:
                    rec.setdefault("down_since", now)
            return json.loads(json.dumps(data["hosts"]))
        seen = self.seen.update(track)
        actions = []
        espejo = fs.state_dir() / "espejo"
        origins = [p.name for p in espejo.iterdir()] if espejo.exists() else []
        for origin in origins:
            if origin == me or statuses.get(origin) is not None:
                continue
            down_since = (seen.get(origin) or {}).get("down_since")
            if down_since is None or now - down_since < float(cfg["adopt_after_s"]):
                continue
            pending = [json.loads(p.read_text()) for p in fs.mirror_dir(origin).glob("*.json")]
            adopted = self.adopted_ids(origin)
            todo = [m["id"] for m in pending if m.get("active") and m["id"] not in adopted]
            simulated = self.simulated_down(origin)
            if simulated and simulated.get("only_sessions") is not None:
                todo = [sid for sid in todo if sid in simulated["only_sessions"]]
            if not todo:
                continue
            coordinator = next((h for h in cfg["order"] if h != origin and statuses.get(h) is not None), None)
            if coordinator != me:
                actions.append({"origin": origin, "skipped": f"coordina {coordinator}"})
                continue
            decision = fs.decide(cfg["order"], statuses, hosts, cfg["confirm_hosts"], {}, now,
                                 exclude={origin} | set(cfg["confirm_hosts"]))
            target = decision.host or me
            reason = f"{fs.label(hosts, origin)} sin respuesta desde hace {int((now - down_since) / 60)} min"
            body = {"origin": origin, "session_ids": todo, "reason": reason, "coordinator": me}
            try:
                if target == me:
                    res = self.adopt(AdoptRequest(**body))
                else:
                    url = fs.remote_url(hosts[target])
                    res = fs.http_json("POST", url.rstrip("/") + "/fleet/adopt", body,
                                       socks5=(hosts.get(me) or {}).get("socks5"), timeout=120)
                    done = [r for r in res.get("results", []) if r.get("status") == "adopted"]
                    self.record_adoptions(done)
                actions.append({"origin": origin, "target": target, "result": res})
                log.warning("fleet: continuidad de %s en %s: %s", origin, target, res)
            except Exception as exc:
                actions.append({"origin": origin, "target": target, "error": str(exc)[:300]})
        return {"me": me, "actions": actions}

    # ------------------------------------------------------------ hilos de fondo
    def start(self) -> None:
        hosts, _cfg, me = self.config
        self.tracker.start()
        port = self.container.settings.api_port
        mine = fs.local_url((hosts.get(me) or {})) or ""
        import os
        flag = os.environ.get("FLEET_MONITOR", "auto").lower()
        self.monitor_enabled = flag in ("1", "true", "yes") or (
            flag == "auto" and me is not None and mine.rstrip("/").endswith(f":{port}"))

        def loop(fn, every: float, name: str) -> None:
            def run():
                while not self._stop.wait(every):
                    try:
                        fn()
                    except Exception:
                        log.exception("fleet: fallo en %s", name)
            t = threading.Thread(target=run, name=name, daemon=True)
            t.start()
            self._threads.append(t)

        loop(self.resolve_expired, 10, "fleet-questions")
        if self.monitor_enabled:
            loop(self.monitor_pass, 30, "fleet-monitor")

    def stop(self) -> None:
        self._stop.set()
        self.tracker.stop()


def require_fleet_key(x_fleet_key: str | None = Header(default=None, alias=fs.KEY_HEADER)) -> None:
    if not fs.key_matches(x_fleet_key):
        raise HTTPException(status_code=403, detail="Falta la clave de la flota o no coincide")


def install_fleet(app: FastAPI, container: Any) -> Fleet | None:
    if not fs.registry_file().exists():
        log.info("fleet: sin registro de equipos; el Bridge funciona solo")
        return None
    if not fs.fleet_key():
        log.warning("fleet: el registro no tiene clave de flota; la flota queda deshabilitada")
        return None
    try:
        fleet = Fleet(container)
    except (OSError, ValueError, KeyError) as exc:
        log.warning("fleet: registro de equipos inválido (%s); la flota queda deshabilitada", exc)
        return None
    app.state.fleet = fleet
    router = APIRouter(prefix="/fleet", tags=["fleet"])
    key = Depends(require_fleet_key)

    @router.get("/status", dependencies=[key])
    def status() -> dict[str, Any]:
        return fleet.peer_status(fleet.config[2], fresh=True) or {}

    @router.get("/path", dependencies=[key])
    def path_info(path: str = Query(..., min_length=1, max_length=1000)) -> dict[str, Any]:
        return {"exists": Path(path).is_dir()}

    @router.get("/peers", dependencies=[key])
    def peers(fresh: bool = False) -> dict[str, Any]:
        return {"self": fleet.config[2], "statuses": fleet.statuses(fresh=fresh)}

    @router.get("/overview")
    def overview(sessions: bool = True, limit: int = Query(default=40, ge=1, le=200)) -> dict[str, Any]:
        return fleet.overview(sessions, limit)

    @router.post("/placements", status_code=201)
    def create(payload: PlacementRequest) -> dict[str, Any]:
        return fleet.create_placement(payload)

    @router.get("/placements", dependencies=[key])
    def placements(status: str | None = None, limit: int = Query(default=50, ge=1, le=500)) -> list[dict]:
        return fleet.list_placements(status, limit)

    @router.get("/placements/{placement_id}")
    def placement(placement_id: str) -> dict[str, Any]:
        return fleet.get_placement(placement_id)

    @router.post("/placements/{placement_id}/answer")
    def answer(placement_id: str, payload: AnswerRequest) -> dict[str, Any]:
        return fleet.answer(placement_id, payload.choice, payload.by)

    @router.post("/overload", dependencies=[key])
    def overload(payload: OverloadRequest) -> dict[str, Any]:
        data = {"until": time.time() + payload.minutes * 60, "reason": payload.reason, "since": time.time()}
        fs.force_file().write_text(json.dumps(data))
        fleet.invalidate("status")
        return data

    @router.delete("/overload", dependencies=[key])
    def clear_overload() -> dict[str, Any]:
        fs.force_file().unlink(missing_ok=True)
        fleet.invalidate("status")
        return {"cleared": True}

    @router.post("/simulate-down", dependencies=[key])
    def simulate_down(payload: SimulateDownRequest) -> dict[str, Any]:
        rec = {"until": time.time() + payload.minutes * 60, "since": time.time(),
               "only_sessions": payload.only_sessions, "reason": payload.reason}
        fleet.simulation.update(lambda d: d.setdefault("down", {}).__setitem__(payload.host, rec))
        fleet.invalidate("status")
        return rec

    @router.delete("/simulate-down/{host}", dependencies=[key])
    def end_simulation(host: str) -> dict[str, Any]:
        fleet.simulation.update(lambda d: d.setdefault("down", {}).pop(host, None))
        fleet.invalidate("status")
        return {"ended": host}

    @router.delete("/preferences/{host}", dependencies=[key])
    def forget(host: str) -> dict[str, Any]:
        fleet.prefs.update(lambda d: d.setdefault("remember", {}).pop(host, None))
        return {"remember": fleet.remembered()}

    @router.post("/preferences", dependencies=[key])
    def preferences(payload: PreferencesRequest) -> dict[str, Any]:
        return {"remember": fleet.merge_remember(payload.remember)}

    @router.post("/mirror", dependencies=[key])
    def mirror(payload: MirrorRequest) -> dict[str, Any]:
        return fleet.store_mirror(payload)

    @router.get("/mirror/{origin}/hashes", dependencies=[key])
    def mirror_hashes(origin: str) -> dict[str, Any]:
        return fleet.mirror_hashes(origin)

    @router.post("/adopt", dependencies=[key])
    def adopt(payload: AdoptRequest) -> dict[str, Any]:
        return fleet.adopt(payload)

    @router.get("/adoptions", dependencies=[key])
    def adoptions(origin: str | None = None) -> list[dict[str, Any]]:
        items = fleet.adoptions.read()["items"]
        return [a for a in items if origin is None or a.get("origin") == origin]

    @router.post("/adoptions", dependencies=[key])
    def record(payload: AdoptionRecord) -> dict[str, Any]:
        return {"added": fleet.record_adoptions(payload.items)}

    @router.post("/monitor/pass", dependencies=[key])
    def monitor_now() -> dict[str, Any]:
        return fleet.monitor_pass()

    app.include_router(router)
    app.include_router(router, prefix="/api/v1")

    @app.on_event("startup")
    async def start_fleet() -> None:
        fleet.start()

    @app.on_event("shutdown")
    async def stop_fleet() -> None:
        fleet.stop()

    return fleet
