"""Segunda tanda de fuentes de los roles: apps, GitHub, Cloudflare, servicios, Claude, tiendas, Meta y WhatsApp.

Misma puerta y misma respuesta que ``role_connectors``. Dónde se corta la escritura:

- App Store: el permiso se firma por pedido con esa única lectura; Apple rechaza cualquier otra.
- WhatsApp: clave propia que abre sólo la lectura de los chats de Nienfos, y vence.
- Servicios y Claude: archivos y comandos locales de consulta, sin credencial.
- Observa, GitHub, Cloudflare, Google Play y Meta: la credencial que existe también escribe. Acá sólo salen
  las direcciones de una lista cerrada, y al rol nunca le llega la credencial. Si aparece un acceso propio de
  lectura en ``~/.private/nienfos-conectores/<conector>.json``, se usa ése sin tocar nada más.
"""
from __future__ import annotations

import base64
import html
import io
import json
import os
import re
import shutil
import stat
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from backend.app.application.services.role_connectors import (
    BadQuery,
    ConnectorError,
    Reading,
    _int,
    _no_redirect,
    http_json,
    local,
    parse_at,
    read_access,
)

MAX_FILE = 15_000_000
READ_ONLY = "sólo lectura"
CLOSED_LIST = "lista cerrada de lecturas (la credencial también escribe)"
ACCESS_DIR = "~/.private/nienfos-conectores"
SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
ENVIRONMENTS = {"dev": "dev", "qa": "qa", "prod": "prod", "produccion": "prod", "producción": "prod"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def env_value(path: str, name: str) -> str | None:
    """Una variable de un ``.env`` propio. El valor no sale de este proceso."""
    file = Path(path).expanduser()
    try:
        info = file.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ConnectorError("acceso_inseguro", "El archivo del acceso no es de este usuario: no lo uso.")
        for line in file.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.removeprefix("export ").partition("=")
            if sep and key.strip() == name:
                return value.strip().strip("'\"") or None
    except OSError:
        return None
    return None


def slug(params: dict[str, str], name: str) -> str | None:
    value = (params.get(name) or "").strip()
    if not value:
        return None
    if not SLUG.fullmatch(value) or ".." in value:
        raise BadQuery(f"«{name}» no es un nombre válido.")
    return value


def view(params: dict[str, str], options: tuple[str, ...]) -> str:
    value = params.get("ver") or options[0]
    if value not in options:
        raise BadQuery(f"«ver» puede ser: {', '.join(options)}.")
    return value


def together(jobs: dict[str, Callable[[], Any]], warnings: list[str], what: str) -> dict[str, Any]:
    """Varias lecturas a la vez. Lo que falla se avisa por nombre; si falla todo, no es una lectura."""
    done: dict[str, Any] = {}
    failed: dict[str, ConnectorError] = {}

    def run(name: str) -> None:
        try:
            done[name] = jobs[name]()
        except ConnectorError as exc:
            failed[name] = exc
        except BadQuery as exc:
            failed[name] = ConnectorError("no_existe", str(exc))

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(run, jobs))
    if failed and not done:
        raise next(iter(failed.values()))
    if failed:
        warnings.append(f"No pude leer {what} de: " + ", ".join(
            f"{name} ({exc.reason})" for name, exc in sorted(failed.items())))
    return {name: done[name] for name in jobs if name in done}


def rejected(service: str, status: int) -> ConnectorError:
    if status == 401:
        return ConnectorError("acceso_rechazado", f"{service} no acepta el acceso: venció o fue revocado.")
    if status == 403:
        return ConnectorError("sin_permiso", f"{service} no permite esa lectura con el acceso que hay.")
    if status == 429:
        return ConnectorError("rate_limited", f"{service} pidió esperar: demasiadas consultas seguidas.")
    return ConnectorError("servicio", f"{service} respondió con error ({status}).")


def http_file(url: str, token: str) -> tuple[int, bytes]:
    """Un archivo, sin seguir a otra dirección con el acceso puesto."""
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "User-Agent": "nienfos-bridge-conectores/1"})
    try:
        with _no_redirect().open(request, timeout=30) as response:
            raw = response.read(MAX_FILE + 1)
            if len(raw) > MAX_FILE:
                raise ConnectorError("respuesta", "El archivo es demasiado grande para leerlo por acá.")
            return response.status, raw
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except (OSError, ValueError):
        raise ConnectorError("sin_conexion", "No responde (red o servicio caído).") from None


def word_text(raw: bytes) -> str:
    """El texto de un .docx: párrafos y celdas en orden."""
    with zipfile.ZipFile(io.BytesIO(raw)) as box:
        info = box.getinfo("word/document.xml")
        if info.file_size > MAX_FILE:
            raise ValueError("demasiado grande")
        xml = box.read(info).decode("utf-8")
    xml = re.sub(r"<w:(?:br|cr)\b[^>]*>|</w:p>", "\n", re.sub(r"<w:tab\b[^>]*/>", "\t", xml))
    return html.unescape(re.sub(r"<[^>]+>", "", xml)).strip()


def pdf_text(raw: bytes) -> str:
    """El texto de un PDF, en otro proceso con tiempo máximo: el archivo es de afuera."""
    tool = shutil.which("pdftotext") or "/opt/homebrew/bin/pdftotext"
    try:
        done = subprocess.run([tool, "-layout", "-enc", "UTF-8", "-", "-"], input=raw, capture_output=True, timeout=30, check=True)
    except FileNotFoundError:
        raise ConnectorError("configuracion", "En esta máquina falta la herramienta para leer PDF.") from None
    except (OSError, subprocess.SubprocessError):
        raise ValueError("PDF ilegible") from None
    return done.stdout.decode("utf-8", "replace").strip()


class PendingConnector:
    """Fuente todavía sin conectar: el rol puede decir qué falta en vez de callarla."""

    pending = True
    params: frozenset[str] = frozenset()
    cache_seconds = 0.0
    usage = ""

    def __init__(self, id: str, name: str, reason: str) -> None:
        self.id, self.name, self.reason = id, name, reason

    def probe(self) -> dict[str, str]:
        return {}

    def read(self, params: dict[str, str]) -> Reading:
        raise ConnectorError("falta_conectar", self.reason)


class Keyed:
    """Un conector con credencial: la propia de lectura si está; si no, la que ya existía."""

    id = ""

    def __init__(self, config: dict, http=http_json, now: Callable[[], datetime] = utcnow) -> None:
        self._config = config
        self._file = config.get("acceso") or f"{ACCESS_DIR}/{self.id}.json"
        self._http = http
        self._now = now

    def _own(self) -> dict[str, Any] | None:
        return read_access(self._file) if os.path.lexists(Path(self._file).expanduser()) else None

    def access(self) -> dict[str, Any]:
        return self._own() or {}

    @property
    def permission(self) -> str:
        return READ_ONLY if os.path.lexists(Path(self._file).expanduser()) else CLOSED_LIST

    def _borrowed(self) -> str | None:
        path, name = self._config.get("env"), self._config.get("clave")
        return env_value(path, name) if path and name else None

    def _token(self) -> str:
        own = self._own()
        token = own["token"] if own else self._borrowed()
        if not token:
            raise ConnectorError("sin_acceso", "Falta el acceso en esta máquina.")
        return token


# -- apps (Nienfos Observa) ------------------------------------------------------------

class AppsConnector(Keyed):
    id, name = "apps", "Estado y errores de las apps (Observa)"
    params = frozenset({"ver", "app", "ambiente", "horas", "dias"})
    cache_seconds = 60.0
    usage = ("apps: estado y errores de las apps por ambiente (ambiente=dev|qa|prod), ver=app con app=<nombre>, "
             "ver=errores con app=<worker> y horas=, ver=alertas con dias=")
    _TOOLS = frozenset({"estado_general", "inventario", "app", "errores", "alertas"})
    STALE = timedelta(minutes=20)

    def probe(self) -> dict[str, str]:
        return {}

    def _call(self, tool: str, arguments: dict | None = None) -> Any:
        if tool not in self._TOOLS:
            raise ConnectorError("solo_lectura", "Este acceso sólo lee.")
        origin = str(self._config.get("origen") or "https://observa.nienfos.com").rstrip("/")
        status, body = self._http("POST", f"{origin}/mcp", self._token(), {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": tool, "arguments": arguments or {}}})
        if status != 200:
            raise rejected("Observa", status)
        try:
            result = body["result"]
            text = result["content"][0]["text"]
            if result.get("isError"):
                raise ConnectorError("servicio", "Observa no pudo hacer esa consulta.")
            return json.loads(text)
        except (KeyError, IndexError, TypeError, ValueError):
            raise ConnectorError("respuesta", "Observa respondió algo que no entiendo.") from None

    @staticmethod
    def _traffic(w: dict) -> dict:
        return {"app": w["app"], "ambiente": w["env"], "servicio": w["script"], "pedidos": w["requests"],
                "errores": w["errors"], "porcentaje_errores": round(100 * (w.get("errorRate") or 0), 1),
                "demora_p99_ms": w.get("wallP99Ms")}

    @staticmethod
    def _alert(a: dict, where: dict[str, tuple[str, str]]) -> dict:
        subject = str(a["subject"])
        # Las sondas se llaman «app/ambiente dirección»; los servicios, por su nombre.
        app, env = where.get(subject) or (
            tuple(subject.split(" ")[0].split("/", 1)) if "/" in subject.split(" ")[0] else (subject, None))
        return {"app": app, "ambiente": env, "servicio": subject,
                "gravedad": "crítica" if a.get("severity") == "critical" else "atención", "que": a.get("summary"),
                "desde": local(a.get("opened_at")), "hasta": local(a.get("resolved_at"))}

    @staticmethod
    def _down(p: dict) -> dict:
        name, _, url = str(p["target"]).partition(" ")
        app, _, env = name.partition("/")
        return {"app": app, "ambiente": env or None, "direccion": url or None, "respondio": p.get("status"),
                "esperado": p.get("expected"), "motivo": p.get("error"), "hora": local(p.get("ts"))}

    def read(self, params: dict[str, str]) -> Reading:
        what = view(params, ("estado", "app", "errores", "alertas"))
        env = params.get("ambiente")
        if env and env not in ENVIRONMENTS:
            raise BadQuery("«ambiente» puede ser dev, qa o prod.")
        env = ENVIRONMENTS.get(env or "")
        warnings: list[str] = []
        data = getattr(self, f"_{what}")(params, env, warnings)
        return Reading(source="Nienfos Observa (mide cada 5 minutos)", data=data, warnings=warnings,
                       expires_at=self.access().get("expiresAt"))

    def _estado(self, params: dict, env: str | None, warnings: list[str]) -> dict:
        got = {k: self._call(k) for k in ("estado_general", "inventario")}
        state, inventory = got["estado_general"], got["inventario"]
        where = {s["name"]: (s["app"], s["env"]) for s in inventory}
        last = state.get("ultimaRecoleccion") or {}
        at = parse_at(last.get("ts"))
        if at is None or self._now() - at > self.STALE or not last.get("ok"):
            warnings.append(f"Observa no junta datos nuevos desde {local(at) or 'nunca'}: esto puede estar viejo.")
        keep = lambda row: env is None or row["ambiente"] == env  # noqa: E731
        alerts = [r for r in (self._alert(a, where) for a in state["alertasAbiertas"]) if keep(r)]
        failing = [r for r in map(self._traffic, state["workersConErrores"]) if keep(r)]
        if len(state["workersConErrores"]) >= 20:
            warnings.append("Hay 20 o más servicios con errores: se muestran los primeros 20.")
        return {
            "medido_a": local(at), "ambiente": env or "todos",
            "servicios_vigilados": len([s for s in inventory if env is None or s["env"] == env]),
            "alertas_abiertas": alerts, "con_errores_ultima_hora": failing,
            "caidas": [r for r in map(self._down, state["sondasCaidas"]) if keep(r)],
            "total_ultima_hora": {"pedidos": state["totales"]["pedidos1h"], "errores": state["totales"]["errores1h"],
                                  "alcance": "todos los ambientes"},
        }

    def _app(self, params: dict, env: str | None, warnings: list[str]) -> dict:
        name = slug(params, "app")
        if not name:
            raise BadQuery("Falta «app» (nombre de la app o del servicio).")
        got = self._call("app", {"nombre": name})
        if not got.get("workers"):
            apps = sorted({s["app"] for s in self._call("inventario")})
            raise BadQuery(f"Observa no conoce «{name}». Conoce: {', '.join(apps)}.")
        where = {s["name"]: (s["app"], s["env"]) for s in got["workers"]}
        keep = lambda row: env is None or row["ambiente"] == env  # noqa: E731
        return {
            "app": name,
            "servicios": [r for r in ({"servicio": s["name"], "ambiente": s["env"], "publicado": local(s["modifiedOn"]),
                                       "guarda_mensajes_de_error": bool(s.get("logsEnabled"))} for s in got["workers"]) if keep(r)],
            "ultima_hora": [r for r in map(self._traffic, got["ultimaHora"]) if keep(r)],
            "ultimas_24_horas": [r for r in map(self._traffic, got["ultimas24h"]) if keep(r)],
            "chequeos": [r | {"anduvo": bool(p.get("ok"))} for p in got["sondas"] if keep(r := self._down(p))],
            "alertas_abiertas": [r for r in (self._alert(a, where) for a in got["alertas"]) if keep(r)],
        }

    def _errores(self, params: dict, env: str | None, warnings: list[str]) -> dict:
        worker = slug(params, "app")
        if not worker:
            raise BadQuery("Falta «app» con el nombre del servicio (sale en ver=estado como «servicio»).")
        hours = _int(params, "horas", 24, 1, 72)
        got = self._call("errores", {"worker": worker, "horas": hours})
        if not got.get("resumen") and worker not in {s["name"] for s in self._call("inventario")}:
            raise BadQuery(f"No hay un servicio que se llame «{worker}»: mirá ver=app.")
        if got["workersLogs"] == "disabled":
            warnings.append("Ese servicio no guarda los mensajes de error: sólo se sabe cuántos hubo y de qué tipo.")
        elif got["workersLogs"] != "enabled":
            warnings.append("No pude leer los mensajes de error; el conteo sí es real.")
        summary = got.get("resumen")
        return {"servicio": worker, "horas": hours, "resumen": self._traffic(summary) if summary else None,
                "sin_trafico": summary is None, "tipos": (summary or {}).get("statuses"),
                "mensajes": [{"hora": local(e.get("at")), "que": e.get("message"), "tipo": e.get("outcome")}
                             for e in got["eventos"][:30]]}

    def _alertas(self, params: dict, env: str | None, warnings: list[str]) -> dict:
        days = _int(params, "dias", 7, 1, 90)
        got = self._call("alertas", {"dias": days})
        where = {s["name"]: (s["app"], s["env"]) for s in self._call("inventario")}
        rows = {k: [r for r in (self._alert(a, where) for a in got[k]) if env is None or r["ambiente"] == env]
                for k in ("abiertas", "recientes")}
        if len(rows["recientes"]) > 60:
            warnings.append(f"Hubo {len(rows['recientes'])} alertas: se muestran las 60 más nuevas.")
        return {"dias": days, "abiertas": rows["abiertas"], "recientes": rows["recientes"][:60]}


# -- GitHub -----------------------------------------------------------------------------

def gh_token() -> str | None:
    try:
        done = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10,
                              stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() or None if done.returncode == 0 else None


class GitHubConnector(Keyed):
    id, name = "github", "GitHub (repos de Nienfos)"
    params = frozenset({"ver", "repo", "rama", "dias"})
    cache_seconds = 60.0
    usage = ("github: cambios, PR abiertos y fallas de los repos (dias=3), o ver=repo con repo=<nombre> y, si hace "
             "falta, rama=<rama>")
    API = "https://api.github.com"
    OWNER = "brunojaime"
    MAX_REPOS, RUNS = 20, 50
    # Sólo GET, y sólo estas formas.
    _PATHS = re.compile(
        r"/(user/repos|search/issues|repos/[\w.-]+/[\w.-]+(/(activity|pulls|commits|branches|actions/runs(/\d+/jobs)?))?)(\?.*)?")
    _KINDS = {"push": "cambios subidos", "force_push": "historia reescrita", "branch_creation": "rama nueva",
              "branch_deletion": "rama borrada", "pr_merge": "PR unido", "merge_queue_merge": "PR unido"}

    def __init__(self, config: dict, http=http_json, now=utcnow, borrowed: Callable[[], str | None] = gh_token) -> None:
        super().__init__(config, http, now)
        self._owner = config.get("cuenta") or self.OWNER
        self._gh = borrowed

    def _borrowed(self) -> str | None:
        return self._gh()

    def probe(self) -> dict[str, str]:
        return {"dias": "1"}

    def _get(self, token: str, path: str, **query: Any) -> Any:
        url = path + ("?" + urllib.parse.urlencode(query) if query else "")
        if not self._PATHS.fullmatch(url):
            raise ConnectorError("solo_lectura", "Este acceso sólo lee.")
        status, body = self._http("GET", self.API + url, token)
        if status == 404:
            raise BadQuery("GitHub no encuentra ese repo o esa rama.")
        if status == 409:
            return []  # Un repo vacío no tiene cambios.
        if status == 403 and isinstance(body, dict) and "rate limit" in str(body.get("message", "")).lower():
            raise rejected("GitHub", 429)
        if status != 200:
            raise rejected("GitHub", status)
        if body is None:
            raise ConnectorError("respuesta", "GitHub respondió algo que no entiendo.")
        return body

    @staticmethod
    def _pull(p: dict) -> dict:
        return {"numero": p["number"], "titulo": p["title"], "borrador": bool(p.get("draft")),
                "actualizado": local(p.get("updated_at")), "enlace": p.get("html_url")}

    @staticmethod
    def _run(r: dict) -> dict:
        return {"tarea": r["name"], "rama": r.get("head_branch"), "resultado": r.get("conclusion") or r.get("status"),
                "hora": local(r["created_at"]), "enlace": r.get("html_url")}

    def _failures(self, token: str, repo: str, since: datetime, main: str = "main") -> list[dict]:
        ask = {"per_page": self.RUNS, "created": f">={since.strftime('%Y-%m-%dT%H:%M:%SZ')}"}
        path = f"/repos/{self._owner}/{repo}/actions/runs"
        runs = self._get(token, path, **ask)["workflow_runs"]
        if len(runs) >= self.RUNS:
            # Un repo muy movido llena la página con otras ramas: la principal se pide aparte, para que una falla suya no quede tapada.
            seen = {r.get("html_url") for r in runs}
            runs = sorted([*runs, *(r for r in self._get(token, path, branch=main, **ask)["workflow_runs"] if r.get("html_url") not in seen)],
                          key=lambda r: r["created_at"], reverse=True)
        worked, failed = set(), []
        for r in runs:  # Vienen de la más nueva a la más vieja: lo que ya anduvo es posterior a la falla.
            key = (r["name"], r.get("head_branch"))
            if r.get("conclusion") == "success":
                worked.add(key)
            elif r.get("conclusion") in {"failure", "timed_out", "startup_failure"}:
                failed.append(self._run(r) | {"despues_anduvo": key in worked})
        shown = failed[:10] + [f for f in failed[10:] if f["rama"] == main and not f["despues_anduvo"]][:2]
        return [f | self._why(token, path, f) if f["rama"] == main and not f["despues_anduvo"] else f for f in shown]

    def _why(self, token: str, path: str, failure: dict) -> dict:
        """Qué paso la rompió. «no_arranco»: GitHub nunca le dio una máquina (por ejemplo, por la facturación) y no se probó nada."""
        run = re.search(r"/runs/(\d+)$", str(failure.get("enlace") or ""))
        if not run:
            return {}
        try:
            jobs = self._get(token, f"{path}/{run[1]}/jobs", per_page=100)["jobs"]
            broken = [j for j in jobs if j.get("conclusion") in {"failure", "timed_out"}]
            if broken and not any(j.get("steps") or j.get("runner_id") for j in broken):
                return {"no_arranco": True}
            step = next((s["name"] for j in broken for s in j.get("steps") or [] if s.get("conclusion") in {"failure", "timed_out"}), None)
        except (ConnectorError, BadQuery, KeyError, TypeError):
            return {}  # Sin el detalle, la falla se avisa igual.
        return {"paso": step} if step else {}

    def _changes(self, token: str, repo: str, since: datetime, warnings: list[str]) -> list[dict]:
        rows = self._get(token, f"/repos/{self._owner}/{repo}/activity", per_page=100,
                         time_period="day" if self._now() - since <= timedelta(days=1) else
                         "week" if self._now() - since <= timedelta(days=7) else "month")
        rows = [r for r in rows if (parse_at(r["timestamp"]) or since) >= since]
        if len(rows) == 100:
            warnings.append(f"{repo}: hubo más de 100 movimientos, se muestran los últimos.")
        branches: dict[str, dict] = {}
        for r in rows:
            name = str(r["ref"]).removeprefix("refs/heads/")
            entry = branches.setdefault(name, {"rama": name, "ultimo": local(r["timestamp"]),
                                               "que": self._KINDS.get(r["activity_type"], r["activity_type"]),
                                               "version": str(r.get("after") or "")[:7], "movimientos": 0})
            entry["movimientos"] += 1
        return list(branches.values())

    def read(self, params: dict[str, str]) -> Reading:
        what = view(params, ("resumen", "repo"))
        days = _int(params, "dias", 3, 1, 30)
        since = self._now() - timedelta(days=days)
        token, warnings = self._token(), []
        data = (self._repo if what == "repo" or params.get("repo") else self._resumen)(token, params, days, since, warnings)
        return Reading(source=f"GitHub (cuenta {self._owner})", data=data, warnings=warnings,
                       expires_at=self.access().get("expiresAt"))

    def _resumen(self, token: str, params: dict, days: int, since: datetime, warnings: list[str]) -> dict:
        repos = self._get(token, "/user/repos", affiliation="owner", sort="pushed", per_page=100)
        active = [r for r in repos if (parse_at(r.get("pushed_at")) or since) >= since and r.get("pushed_at")]
        if len(active) > self.MAX_REPOS:
            warnings.append(f"Hubo cambios en {len(active)} repos: se muestran los {self.MAX_REPOS} más recientes.")
            active = active[:self.MAX_REPOS]
        names = [r["name"] for r in active]
        jobs: dict[str, Callable[[], Any]] = {"PR abiertos": lambda: self._get(
            token, "/search/issues", q=f"user:{self._owner} is:pr is:open archived:false", sort="updated", per_page=50)}
        for n, main in ((r["name"], r.get("default_branch") or "main") for r in active):
            jobs[n] = lambda n=n: self._changes(token, n, since, warnings)
            jobs[f"fallas de {n}"] = lambda n=n, main=main: self._failures(token, n, since, main)
        got = together(jobs, warnings, "los datos")
        pulls = got.get("PR abiertos")
        if pulls and pulls["total_count"] > len(pulls["items"]):
            warnings.append(f"Hay {pulls['total_count']} PR abiertos: se muestran {len(pulls['items'])}.")
        return {
            "dias": days, "repos_con_cambios": len(names),
            "repos": [{"repo": n, "ramas": got.get(n), "fallas": got.get(f"fallas de {n}")} for n in names],
            "pr_abiertos": None if pulls is None else [
                self._pull(p) | {"repo": str(p.get("repository_url", "")).rsplit("/", 1)[-1]} for p in pulls["items"]],
        }

    def _repo(self, token: str, params: dict, days: int, since: datetime, warnings: list[str]) -> dict:
        repo = slug(params, "repo")
        if not repo:
            raise BadQuery("Falta «repo» (nombre del repo).")
        branch = params.get("rama")
        if branch and not re.fullmatch(r"[\w./@+-]{1,200}", branch):
            raise BadQuery("«rama» no es un nombre válido.")
        base = f"/repos/{self._owner}/{repo}"
        info = self._get(token, base)
        branch = branch or info["default_branch"]
        commits = self._get(token, f"{base}/commits", sha=branch, per_page=20)
        got = together({
            "las ramas": lambda: self._changes(token, repo, since, warnings),
            "los PR": lambda: self._get(token, f"{base}/pulls", state="open", per_page=50),
            "las fallas": lambda: self._failures(token, repo, since, info["default_branch"]),
        }, warnings, "parte")
        return {
            "repo": repo, "rama_principal": info["default_branch"], "privado": bool(info["private"]), "dias": days,
            "rama": branch, "ultimos_cambios": [{
                "version": c["sha"][:7], "que": c["commit"]["message"].splitlines()[0][:200],
                "hora": local(c["commit"]["committer"]["date"])} for c in commits],
            "ramas_con_movimiento": got.get("las ramas"),
            "pr_abiertos": [self._pull(p) for p in got["los PR"]] if "los PR" in got else None,
            "fallas": got.get("las fallas"),
        }


# -- Cloudflare ----------------------------------------------------------------------------

class CloudflareConnector(Keyed):
    id, name = "cloudflare", "Cloudflare (publicaciones, versiones y uso)"
    params = frozenset({"ver", "servicio", "dias", "horas"})
    cache_seconds = 60.0
    usage = ("cloudflare: publicaciones de los últimos días (dias=3), ver=servicio con servicio=<worker> para sus "
             "versiones, ver=uso con horas=24 para pedidos y errores")
    API = "https://api.cloudflare.com/client/v4"
    ACCOUNT = "c339fa224b83bcca6be83a051720fe70"
    MAX_SERVICES = 20
    _PATHS = re.compile(r"/workers/scripts(/[\w-]+/(deployments|versions))?")
    # Única consulta que se manda por POST: la analítica de Cloudflare no se puede leer con GET y no escribe.
    _USAGE = (
        "query($a:string!,$f:Time!,$t:Time!){viewer{accounts(filter:{accountTag:$a}){"
        "byScript:workersInvocationsAdaptive(limit:500,filter:{datetime_geq:$f,datetime_leq:$t},"
        "orderBy:[sum_requests_DESC]){sum{requests errors}quantiles{cpuTimeP99}dimensions{scriptName}}"
        "d1:d1AnalyticsAdaptiveGroups(limit:1,filter:{datetime_geq:$f,datetime_leq:$t}){sum{rowsRead rowsWritten}}}}}")

    def probe(self) -> dict[str, str]:
        return {"ver": "uso", "horas": "1"}

    def _get(self, path: str) -> Any:
        if not self._PATHS.fullmatch(path):
            raise ConnectorError("solo_lectura", "Este acceso sólo lee.")
        status, body = self._http("GET", f"{self.API}/accounts/{self.ACCOUNT}{path}", self._token())
        if status == 404:
            raise BadQuery("Cloudflare no encuentra ese servicio.")
        if status != 200 or not isinstance(body, dict) or body.get("success") is not True:
            raise rejected("Cloudflare", status if status != 200 else 502)
        return body["result"]

    @staticmethod
    def _deployment(d: dict) -> dict:
        notes = d.get("annotations") or {}
        cause = {"secret": "cambio de una clave", "deployment": "publicación", "rollback": "vuelta atrás"}
        return {"hora": local(d["created_on"]), "tipo": cause.get(notes.get("workers/triggered_by"), "publicación"),
                "detalle": notes.get("workers/message"),
                "versiones": [{"version": v["version_id"], "porcentaje": v["percentage"]} for v in d["versions"]]}

    def read(self, params: dict[str, str]) -> Reading:
        what = "servicio" if params.get("servicio") else view(params, ("publicaciones", "servicio", "uso"))
        warnings: list[str] = []
        data = getattr(self, f"_{what}")(params, warnings)
        return Reading(source="Cloudflare (cuenta de Nienfos)", data=data, warnings=warnings,
                       expires_at=self.access().get("expiresAt"))

    def _publicaciones(self, params: dict, warnings: list[str]) -> dict:
        days = _int(params, "dias", 3, 1, 30)
        since = self._now() - timedelta(days=days)
        scripts = self._get("/workers/scripts")
        recent = sorted((s for s in scripts if (parse_at(s["modified_on"]) or since) >= since),
                        key=lambda s: s["modified_on"], reverse=True)
        if len(recent) > self.MAX_SERVICES:
            warnings.append(f"Cambiaron {len(recent)} servicios: se muestran los {self.MAX_SERVICES} más recientes.")
            recent = recent[:self.MAX_SERVICES]
        got = together({s["id"]: lambda n=s["id"]: self._get(f"/workers/scripts/{n}/deployments")["deployments"]
                        for s in recent}, warnings, "las publicaciones") if recent else {}
        rows = []
        for name, deployments in got.items():
            inside = [self._deployment(d) for d in deployments if (parse_at(d["created_on"]) or since) >= since]
            if inside:
                rows.append({"servicio": name, "veces": len(inside) if len(inside) < 10 else "10 o más", "ultima": inside[0]})
        return {"dias": days, "servicios_en_total": len(scripts), "publicaron": rows}

    def _servicio(self, params: dict, warnings: list[str]) -> dict:
        name = slug(params, "servicio")
        if not name:
            raise BadQuery("Falta «servicio» (nombre del worker).")
        deployments = self._get(f"/workers/scripts/{name}/deployments")["deployments"]
        versions = self._get(f"/workers/scripts/{name}/versions")["items"]
        usage = [r for r in self._usage(_int(params, "horas", 24, 1, 72))[0] if r["servicio"] == name]
        return {
            "servicio": name, "activa": self._deployment(deployments[0]) if deployments else None,
            "publicaciones": [self._deployment(d) for d in deployments[:10]],
            "versiones": [{"version": v["id"], "numero": v["number"], "hora": local(v["metadata"]["created_on"]),
                           "detalle": (v.get("annotations") or {}).get("workers/message")} for v in versions[:10]],
            "uso": usage[0] if usage else {"servicio": name, "pedidos": 0, "errores": 0},
        }

    def _usage(self, hours: int) -> tuple[list[dict], dict]:
        now = self._now()
        stamp = lambda at: at.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        status, body = self._http("POST", f"{self.API}/graphql", self._token(), {
            "query": self._USAGE,
            "variables": {"a": self.ACCOUNT, "f": stamp(now - timedelta(hours=hours)), "t": stamp(now)}})
        if status != 200:
            raise rejected("Cloudflare", status)
        if not isinstance(body, dict) or body.get("errors"):
            raise ConnectorError("servicio", "Cloudflare no pudo dar el uso.")
        try:
            account = body["data"]["viewer"]["accounts"][0]
            rows = [{"servicio": r["dimensions"]["scriptName"], "pedidos": r["sum"]["requests"],
                     "errores": r["sum"]["errors"], "cpu_p99_ms": round(r["quantiles"]["cpuTimeP99"] / 1000, 1)}
                    for r in account["byScript"]]
            base = (account["d1"] or [{"sum": {"rowsRead": 0, "rowsWritten": 0}}])[0]["sum"]
        except (KeyError, IndexError, TypeError):
            raise ConnectorError("respuesta", "Cloudflare respondió algo que no entiendo.") from None
        return rows, {"filas_leidas": base["rowsRead"], "filas_escritas": base["rowsWritten"]}

    def _uso(self, params: dict, warnings: list[str]) -> dict:
        hours = _int(params, "horas", 24, 1, 72)
        rows, base = self._usage(hours)
        return {
            "horas": hours, "pedidos": sum(r["pedidos"] for r in rows), "errores": sum(r["errores"] for r in rows),
            "bases_de_datos": base, "servicios_con_uso": len(rows), "con_mas_uso": rows[:15],
            "con_errores": sorted((r for r in rows if r["errores"]), key=lambda r: -r["errores"])[:20],
        }


# -- servicios de las máquinas (Vigía) ----------------------------------------------------------

def run_quiet(argv: list[str], timeout: float = 30.0) -> tuple[int, str]:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""
    return done.returncode, done.stdout


class ServicesConnector:
    id, name = "servicios", "Servicios de las máquinas (Vigía)"
    params = frozenset({"ver"})
    cache_seconds = 30.0
    permission = READ_ONLY
    usage = ("servicios: qué anda y qué no en la Mac, la Lenovo y Batata, según el Vigía; ver=ronda trae la última "
             "ronda nocturna (discos, repos sin guardar)")
    STALE = timedelta(minutes=30)

    def __init__(self, config: dict, run: Callable[[list[str]], tuple[int, str]] = run_quiet,
                 now: Callable[[], datetime] = utcnow) -> None:
        path = lambda key, default: Path(config.get(key) or default).expanduser()  # noqa: E731
        self._state = path("estado", "~/.local/state/nienfos-vigia/estado.json")
        self._command = str(path("comando", "~/.local/bin/nienfos-servicios"))
        self._vigia = path("vigia", "~/.config/nienfos/vigia.json")
        self._round = path("ronda", "~/.local/share/nienfos-ronda/ultimo.txt")
        self._run = run
        self._now = now

    def probe(self) -> dict[str, str]:
        return {}

    def read(self, params: dict[str, str]) -> Reading:
        if view(params, ("estado", "ronda")) == "ronda":
            return self._ronda()
        warnings: list[str] = []
        fleet = self._fleet(warnings)
        try:
            config = json.loads(self._vigia.read_text(encoding="utf-8"))
            me = config["equipo"]
            hosts = [me] + [h["nombre"] for h in config.get("equipos", [])]
            ssh = {h["nombre"]: h.get("ssh") for h in config.get("equipos", [])}
        except (OSError, ValueError, KeyError, TypeError):
            raise ConnectorError("vigia", "No pude abrir la configuración del Vigía.") from None
        # Lo atiende un equipo por vez: el estado que vale es el de quien tiene el turno.
        holder = (fleet or {}).get("vigia") or me
        state = self._load(holder if holder != me else None, ssh.get(holder))
        at = datetime.fromtimestamp(state["lastRun"] / 1000, timezone.utc)
        if self._now() - at > self.STALE:
            warnings.append(f"El Vigía no revisa desde {local(at)}: esto puede estar viejo.")
        if state.get("lastError"):
            warnings.append("El Vigía no pudo avisar por el Bridge en su última pasada.")
        problems = [{
            "equipo": p["host"], "que": p["title"], "detalle": p.get("detail") or None, "tipo": p["kind"],
            "desde": local(datetime.fromtimestamp(p["since"] / 1000, timezone.utc)),
        } for p in state["open"].values()]
        down = {p["equipo"]: p["desde"] for p in problems if p["tipo"] == "equipo"}
        for host, since in down.items():
            warnings.append(f"{host}: apagada o sin conexión desde {since}. No se sabe cómo están sus servicios; "
                            "no es una falla de esta lectura.")
        rows = []
        for host in hosts:
            mine = [p for p in problems if p["equipo"] == host and p["tipo"] != "equipo"]
            rows.append({"equipo": host, "estado": "apagada o sin conexión" if host in down
                         else "con problemas" if mine else "bien", "problemas": len(mine)})
        return Reading(source="Vigía de Nienfos (revisa cada 10 minutos)", warnings=warnings, data={
            "revisado_a": local(at), "revisa_desde": holder, "equipos": rows,
            "problemas": [{k: v for k, v in p.items() if k != "tipo"} for p in problems if p["tipo"] != "equipo"],
            "servicios_que_atienden": None if fleet is None else fleet["attending"],
        })

    def _load(self, host: str | None, ssh: str | None) -> dict:
        if host is None:
            try:
                raw = self._state.read_text(encoding="utf-8")
            except OSError:
                raise ConnectorError("vigia", "El Vigía no dejó su estado en esta máquina.") from None
        else:
            if not ssh or not re.fullmatch(r"[\w.@-]+", ssh) or ssh.startswith("-"):
                raise ConnectorError("vigia", f"El Vigía corre en {host} y no sé cómo entrar.")
            code, raw = self._run(["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", ssh,
                                   "cat ~/.local/state/nienfos-vigia/estado.json"])
            if code != 0:
                raise ConnectorError("sin_conexion", f"El Vigía corre en {host} y no pude leerlo.")
        try:
            state = json.loads(raw)
            if not isinstance(state["open"], dict) or not isinstance(state["lastRun"], (int, float)):
                raise ValueError
            return state
        except (ValueError, KeyError, TypeError):
            raise ConnectorError("vigia", "El estado del Vigía está dañado.") from None

    def _fleet(self, warnings: list[str]) -> dict | None:
        """Quién atiende cada servicio con relevo. Si no se puede saber, se avisa y sigue lo demás."""
        code, out = self._run([self._command, "estado", "--json"])
        try:
            cloud = json.loads(out)["nube"] if code == 0 else None
            attending: dict[str, list[str]] = {}
            for beat in cloud["latidos"]:
                if beat["hace_ms"] < 180_000:
                    attending.setdefault(beat["servicio"], []).append(beat["equipo"])
            silent = {b["servicio"] for b in cloud["latidos"]} - set(attending)
            turns = {t["servicio"]: t["equipo"] for t in cloud["turnos"] if t.get("vigente")}
        except (ValueError, KeyError, TypeError):
            warnings.append("No pude saber qué equipo atiende WhatsApp y la web.")
            return None
        return {"vigia": turns.get("vigia"), "attending": [
            {"servicio": s, "atienden": sorted(e)} for s, e in sorted(attending.items())
        ] + [{"servicio": s, "atienden": []} for s in sorted(silent)]}

    def _ronda(self) -> Reading:
        try:
            text = self._round.read_text(encoding="utf-8")
            at = datetime.fromtimestamp(self._round.stat().st_mtime, timezone.utc)
        except OSError:
            raise ConnectorError("ronda", "No pude leer la última ronda nocturna.") from None
        old = self._now() - at > timedelta(hours=26)
        return Reading(source="Ronda nocturna", data={"hecha_a": local(at), "texto": text[:12000]},
                       warnings=[f"La ronda no corre desde {local(at)}."] if old else [])


# -- consumo de Claude ------------------------------------------------------------------------------

class ClaudeUsageConnector:
    id, name = "claude", "Consumo de Claude"
    params = frozenset({"dias"})
    cache_seconds = 0.0
    permission = READ_ONLY
    usage = "claude: cuánto se usó del plan, cuándo se reinicia y el consumo por día (dias=7)"
    STALE, DEAD = timedelta(minutes=30), timedelta(hours=24)

    def __init__(self, config: dict, now: Callable[[], datetime] = utcnow) -> None:
        self._path = Path(config.get("estado") or
                          "~/.local/share/nienfos-runtime/uso-claude/estado.json").expanduser()
        self._now = now

    def probe(self) -> dict[str, str]:
        return {}

    def read(self, params: dict[str, str]) -> Reading:
        days = _int(params, "dias", 7, 1, 60)
        try:
            state = json.loads(self._path.read_text(encoding="utf-8"))
            at, bars = parse_at(state["actualizado"]), state["barras"]
            if at is None or not isinstance(bars, list) or not bars:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            raise ConnectorError("monitor", "No pude leer el monitor de consumo de Claude.") from None
        age = self._now() - at
        if age > self.DEAD:
            raise ConnectorError("monitor", f"El monitor de consumo no actualiza desde {local(at)}.")
        warnings = ["Los tokens por día son sólo los de esta Mac; el porcentaje es de toda la cuenta."]
        if state.get("error") or age > self.STALE:
            warnings.append(f"El último dato bueno es de {local(at)}: las lecturas siguientes no salieron.")
        names = {b["clave"]: b["nombre"] for b in bars}
        return Reading(source="Pantalla de uso de Claude Code (monitor de la Mac)", warnings=warnings, data={
            "medido_a": local(at),
            "limites": [{"que": b["nombre"], "usado_porcentaje": b["porcentaje"],
                         "se_reinicia": local(b.get("reinicia"))} for b in bars],
            "por_dia": [{"fecha": d["fecha"],
                         "porcentaje_usado": {names.get(k, k): v for k, v in d["consumo"].items()} if d.get("consumo") else None,
                         "tokens_de_esta_mac": (d.get("tokens") or {}).get("total")}
                        for d in state.get("dias", [])[-days:]],
        })


# -- tiendas --------------------------------------------------------------------------------------------

def http_form(url: str, fields: dict[str, str], timeout: float = 25.0) -> tuple[int, Any]:
    request = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(), method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read(200_000))
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (OSError, ValueError):
        raise ConnectorError("sin_conexion", "No responde (red o servicio caído).") from None


def apple_token(key_file: Path, key_id: str, issuer: str, request: str, now: float) -> str:
    """Permiso de Apple para un solo pedido: ``scope`` lo limita a esa lectura, del lado de Apple."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    if not request.startswith("GET /v1/"):
        raise ConnectorError("solo_lectura", "Este acceso sólo lee.")
    enc = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=")  # noqa: E731
    head = enc(json.dumps({"alg": "ES256", "kid": key_id, "typ": "JWT"}).encode())
    body = enc(json.dumps({"iss": issuer, "iat": int(now), "exp": int(now) + 300, "aud": "appstoreconnect-v1",
                           "scope": [request]}).encode())
    key = serialization.load_pem_private_key(key_file.read_bytes(), password=None)
    r, s = decode_dss_signature(key.sign(head + b"." + body, ec.ECDSA(hashes.SHA256())))
    return (head + b"." + body + b"." + enc(r.to_bytes(32, "big") + s.to_bytes(32, "big"))).decode()


class StoresConnector:
    id, name = "tiendas", "Tiendas de Apple y Google"
    params = frozenset({"app", "tienda"})
    cache_seconds = 300.0
    permission = "Apple: sólo lectura; Google: lista cerrada de lecturas (la credencial también escribe)"
    usage = "tiendas: versiones, revisiones y rechazos en App Store y Google Play (app=<nombre>, tienda=apple|google)"
    APPLE = "https://api.appstoreconnect.apple.com"
    PLAY = "https://androidpublisher.googleapis.com/androidpublisher/v3"
    ACCOUNT = "nienfos-play-publisher@nienfos-dev-gestion.iam.gserviceaccount.com"
    PLAY_FRESH = timedelta(hours=1)
    TRACKS = {"production": "producción", "beta": "prueba abierta", "alpha": "prueba cerrada", "internal": "prueba interna"}
    _APPLE_STATES = {
        "REPLACED_WITH_NEW_INFO": "reemplazada", "PREPARE_FOR_SUBMISSION": "en preparación, sin enviar", "WAITING_FOR_REVIEW": "enviada, espera revisión",
        "IN_REVIEW": "en revisión", "PENDING_DEVELOPER_RELEASE": "aprobada, falta liberarla",
        "PENDING_APPLE_RELEASE": "aprobada, Apple la publica", "READY_FOR_DISTRIBUTION": "publicada",
        "READY_FOR_SALE": "publicada", "PROCESSING_FOR_DISTRIBUTION": "aprobada, publicándose",
        "REJECTED": "RECHAZADA", "METADATA_REJECTED": "RECHAZADA por la ficha", "INVALID_BINARY": "RECHAZADA: archivo inválido",
        "DEVELOPER_REJECTED": "retirada por Nienfos", "READY_FOR_REVIEW": "lista para enviar",
        "WAITING_FOR_EXPORT_COMPLIANCE": "espera una declaración nuestra", "REPLACED_WITH_NEW_VERSION": "reemplazada"}
    _PLAY_STATES = {
        "DRAFT": "borrador", "NOT_SENT_FOR_REVIEW": "sin enviar a revisión", "IN_REVIEW": "en revisión",
        "APPROVED_NOT_PUBLISHED": "aprobada, falta publicarla", "NOT_APPROVED": "RECHAZADA", "PUBLISHED": "publicada"}

    def __init__(self, config: dict, http=http_json, form=http_form, now: Callable[[], datetime] = utcnow) -> None:
        self._dir = Path(config.get("carpeta") or "~/.private/mobile-publishing").expanduser()
        self._packages = [p for p in config.get("google", []) if isinstance(p, str) and SLUG.fullmatch(p)]
        self._http, self._form, self._now = http, form, now
        self._play_seen: dict[str, tuple[datetime, dict[str, list[dict] | None]]] = {}

    def pause_key(self, params: dict[str, str]) -> str:
        return f"tiendas:{params.get('tienda') or 'ambas'}"

    def probe(self) -> dict[str, str]:
        return {"app": self._packages[0]} if self._packages else {}  # Una sola: el cupo de Google es chico.

    def read(self, params: dict[str, str]) -> Reading:
        store = params.get("tienda")
        if store and store not in {"apple", "google"}:
            raise BadQuery("«tienda» puede ser apple o google.")
        wanted = (params.get("app") or "").casefold()
        warnings: list[str] = []
        jobs = {"Apple": self._apple, "Google Play": lambda w: self._google(w, wanted)}
        if store:
            jobs = {k: v for k, v in jobs.items() if k.casefold().startswith(store)}
        got = together({k: lambda f=f: f(warnings) for k, f in jobs.items()}, warnings, "la tienda")
        rows = {k: [a for a in v if not wanted or wanted in f"{a['app']} {a['id']}".casefold()] for k, v in got.items()}
        if wanted and not any(rows.values()) and len(got) == len(jobs):
            raise BadQuery("No hay ninguna app así. Hay: " + ", ".join(
                sorted({a["app"] for v in got.values() for a in v})) + ".")
        if any("RECHAZADA" in json.dumps(v, ensure_ascii=False) for v in rows.values()):
            warnings.append("El motivo de un rechazo no viene por acá: buscalo en el conector correo.")
        if "Google Play" in got:
            warnings.append("En Google no se ven pruebas cerradas con nombre propio, ni los avisos de política: llegan por correo.")
        return Reading(source=" y ".join(got), warnings=warnings, data={
            "apple": rows.get("Apple"), "google": rows.get("Google Play")})

    # Apple
    def _apple_get(self, keys: tuple[Path, str, str], path: str, **query: Any) -> list[dict]:
        url = path + "?" + urllib.parse.urlencode(query, safe="[],")
        # Apple compara la consulta sin codificar.
        token = apple_token(*keys, f"GET {path}?{'&'.join(f'{k}={v}' for k, v in query.items())}", self._now().timestamp())
        status, body = self._http("GET", self.APPLE + url, token)
        if status != 200:
            raise rejected("Apple", status)
        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            raise ConnectorError("respuesta", "Apple respondió algo que no entiendo.")
        return body["data"]

    def _apple(self, warnings: list[str]) -> list[dict]:
        env = str(self._dir / "publishing.env")
        key_id, issuer = env_value(env, "APPLE_ASC_KEY_ID"), env_value(env, "APPLE_ASC_ISSUER_ID")
        files = sorted((self._dir / "apple").glob("AuthKey_*.p8"))
        if not key_id or not issuer or not files:
            raise ConnectorError("sin_acceso", "Falta la clave de App Store Connect en esta máquina.")
        keys = (files[0], key_id, issuer)
        apps = self._apple_get(keys, "/v1/apps", limit=50)

        def one(app: dict) -> dict:
            versions = self._apple_get(keys, f"/v1/apps/{app['id']}/appStoreVersions", limit=3)
            builds = self._apple_get(keys, "/v1/builds", **{"filter[app]": app["id"], "sort": "-uploadedDate", "limit": 1})
            reviews = self._apple_get(keys, "/v1/reviewSubmissions", **{"filter[app]": app["id"], "limit": 5})
            # Una versión ya reemplazada sigue «lista para distribuir» en el campo nuevo.
            state = lambda a: (a.get("appStoreState") if a.get("appStoreState") == "REPLACED_WITH_NEW_VERSION"  # noqa: E731
                               else a.get("appVersionState") or a.get("appStoreState"))
            sent = sorted((r["attributes"] for r in reviews if r["attributes"].get("submittedDate")),
                          key=lambda a: a["submittedDate"], reverse=True)
            build = builds[0]["attributes"] if builds else None
            return {
                "app": app["attributes"]["name"], "id": app["attributes"]["bundleId"],
                "versiones": [{"version": v["attributes"]["versionString"],
                               "estado": self._APPLE_STATES.get(state(v["attributes"]), state(v["attributes"]))} for v in versions],
                "ultimo_envio_a_revision": {
                    "hora": local(sent[0]["submittedDate"]),
                    "estado": {"UNRESOLVED_ISSUES": "RECHAZADA o con observaciones sin resolver", "COMPLETE": "terminada",
                               "WAITING_FOR_REVIEW": "espera revisión", "IN_REVIEW": "en revisión"}.get(sent[0]["state"], sent[0]["state"]),
                } if sent else None,
                "ultima_compilacion": {"numero": build["version"], "subida": local(build["uploadedDate"]),
                                       "vencida_en_testflight": bool(build["expired"])} if build else None,
            }

        got = together({a["id"]: lambda a=a: one(a) for a in apps}, warnings, "las apps de Apple") if apps else {}
        return list(got.values())

    # Google
    def _google(self, warnings: list[str], wanted: str = "") -> list[dict]:
        """Google da un cupo chico para esta lista: se pide sólo lo preguntado y cada app vale una hora."""
        if not self._packages:
            raise ConnectorError("configuracion", "Falta decir qué apps de Google Play mirar.")
        asked = [p for p in self._packages if wanted in p.casefold()] or self._packages
        now = self._now()
        stale = [p for p in asked if p not in self._play_seen or now - self._play_seen[p][0] > self.PLAY_FRESH]
        failed: dict[str, ConnectorError] = {}
        if stale:
            try:
                track = self._play_reader()
                for package in stale:
                    try:
                        self._play_seen[package] = (now, {name: track(package, name) for name in self.TRACKS})
                    except ConnectorError as exc:
                        failed[package] = exc
                        if exc.code == "rate_limited":
                            raise
            except ConnectorError as exc:
                failed = {p: failed.get(p, exc) for p in stale if p in failed or self._play_seen.get(p, (None,))[0] != now}
        if failed and not any(p in self._play_seen for p in asked):
            raise next(iter(failed.values()))
        for package, exc in failed.items():
            seen = self._play_seen.get(package)
            warnings.append(f"Google Play, {package}: no pude leerla ahora ({exc.reason}) " + (
                f"Va el dato de las {local(seen[0].isoformat())}." if seen else "No hay dato anterior."))
        rows = []
        for package in asked:
            if package not in self._play_seen:
                continue
            at, tracks = self._play_seen[package]
            releases = [r for t in tracks.values() for r in t or []]
            missing = all(t is None for t in tracks.values())
            rows.append({"app": package, "id": package, "leido_a": local(at.isoformat()),
                         "lanzamientos": None if missing else releases,
                         "nota": "Google Play no la tiene." if missing else
                         None if releases else "Creada, sin nada subido en estos canales."})
        return rows

    def _play_reader(self) -> Callable[[str, str], list[dict] | None]:
        try:
            adc = json.loads((self._dir / "play/operator_adc.json").read_text(encoding="utf-8"))
            fields = {"grant_type": "refresh_token", **{k: adc[k] for k in ("refresh_token", "client_id", "client_secret")}}
        except (OSError, ValueError, KeyError):
            raise ConnectorError("sin_acceso", "Falta el acceso a Google Play en esta máquina.") from None
        status, body = self._form("https://oauth2.googleapis.com/token", fields)
        if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
            raise ConnectorError("acceso_rechazado", "Google no acepta el acceso: venció o fue revocado.")
        status, body = self._http(
            "POST", f"https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/{self.ACCOUNT}:generateAccessToken",
            body["access_token"], {"scope": ["https://www.googleapis.com/auth/androidpublisher"], "lifetime": "600s"})
        if status != 200 or not isinstance(body, dict) or not body.get("accessToken"):
            raise ConnectorError("acceso_rechazado", "Google no dio el permiso para leer Play.")
        token = body["accessToken"]

        def track(package: str, name: str) -> list[dict] | None:
            # Sólo la lista de lanzamientos: no abre una edición, que ya sería escribir.
            status, body = self._http("GET", f"{self.PLAY}/applications/{package}/tracks/{name}/releases", token)
            if status == 404:
                return None
            if status == 204:
                return []
            if status != 200 or not isinstance(body, dict):
                # El cupo agotado llega como 403, igual que la falta de permiso.
                if status == 403 and "quota" in json.dumps(body).casefold():
                    status = 429
                raise rejected("Google Play", status if status != 200 else 502)
            state = lambda r: str(r.get("releaseLifecycleState", "")).removeprefix("RELEASE_LIFECYCLE_STATE_")  # noqa: E731
            return [{"canal": self.TRACKS.get(name, name), "version": r.get("releaseName"),
                     "numeros": [a.get("versionCode") for a in r.get("activeArtifacts", [])],
                     "estado": self._PLAY_STATES.get(state(r), state(r) or None)} for r in body.get("releases", [])]

        return track


# -- Meta ------------------------------------------------------------------------------------------------------

class MetaConnector:
    """Instagram de Nienfos (su clave vive en la Lenovo y no sale de ahí) y el estado del número de WhatsApp."""

    id, name = "meta", "Meta (Instagram y número de WhatsApp de Nienfos)"
    params = frozenset({"ver", "limite"})
    cache_seconds = 300.0
    permission = CLOSED_LIST
    usage = ("meta: publicaciones y respuesta del Instagram de Nienfos (limite=10), o ver=numero para la calidad del "
             "número de WhatsApp y sus plantillas; no trae mensajes")
    GRAPH = "https://graph.facebook.com/v23.0"
    # Corre en la Lenovo: usa la clave de ahí y sólo devuelve la respuesta.
    REMOTE = r'''
import json,sys,urllib.request,urllib.parse
env=sys.argv[1]; limit=str(int(sys.argv[2])); import os
tok=None
for line in open(os.path.expanduser(env),encoding="utf-8"):
    k,s,v=line.replace("export ","",1).partition("=")
    if s and k.strip()=="INSTAGRAM_NIENFOS_ACCESS_TOKEN": tok=v.strip().strip("'\"")
def get(path,**q):
    try:
        with urllib.request.urlopen(urllib.request.Request("https://graph.instagram.com/v23.0/"+path+"?"+urllib.parse.urlencode(q),headers={"Authorization":"Bearer "+tok}),timeout=20) as r: return json.load(r)
    except urllib.error.HTTPError as e:
        try: code=json.load(e)["error"]["code"]
        except Exception: code=None
        return {"failed":e.code,"code":code}
    except Exception: return {"failed":0,"code":None}
import urllib.error
if not tok: print(json.dumps({"missing":True})); sys.exit(0)
print(json.dumps({"me":get("me",fields="username,media_count,followers_count,follows_count"),
 "media":get("me/media",fields="caption,media_type,timestamp,like_count,comments_count,permalink",limit=limit)}))
'''

    def __init__(self, config: dict, http=http_json,
                 remote: Callable[[list[str], str], tuple[int, str]] | None = None) -> None:
        self._config, self._http = config, http
        self._remote = remote or self._ssh

    @staticmethod
    def _ssh(argv: list[str], script: str) -> tuple[int, str]:
        try:
            done = subprocess.run(argv, input=script, capture_output=True, text=True, timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return 255, ""
        return done.returncode, done.stdout

    def probe(self) -> dict[str, str]:
        return {"limite": "1"}

    def read(self, params: dict[str, str]) -> Reading:
        limit = _int(params, "limite", 10, 1, 50)
        return self._number() if view(params, ("instagram", "numero")) == "numero" else self._instagram(limit)

    def _instagram(self, limit: int) -> Reading:
        host = self._config.get("equipo") or "lenovo"
        env = self._config.get("env_remoto") or "~/Documents/Projects/nienfos-gestion-local/.env"
        if not re.fullmatch(r"[A-Za-z][\w.-]*", host) or not re.fullmatch(r"[\w~/.-]+", env):
            raise ConnectorError("configuracion", "La configuración de Instagram no es válida.")
        code, out = self._remote(["ssh", "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", host,
                                  f"python3 - '{env}' {limit}"], self.REMOTE)
        try:
            body = json.loads(out) if code == 0 else None
        except ValueError:
            body = None
        if body is None:
            raise ConnectorError("sin_conexion", f"La clave de Instagram está en la {host.capitalize()} y no contesta.")
        if body.get("missing"):
            raise ConnectorError("sin_acceso", "Falta la clave de Instagram en la Lenovo.")
        for part in ("me", "media"):
            if "failed" in body[part]:
                if body[part]["code"] == 190:
                    raise ConnectorError("acceso_rechazado", "Instagram no acepta la clave: Bruno tiene que volver a iniciar sesión.")
                raise rejected("Instagram", body[part]["failed"]) if body[part]["failed"] else ConnectorError(
                    "sin_conexion", "Instagram no responde.")
        me = body["me"]
        return Reading(source=f"Instagram de @{me['username']}", data={
            "cuenta": me["username"], "seguidores": me.get("followers_count"), "seguidos": me.get("follows_count"),
            "publicaciones": me.get("media_count"), "ultimas": [{
                "hora": local(m["timestamp"].replace("+0000", "+00:00")), "tipo": m["media_type"],
                "texto": (m.get("caption") or "")[:300], "me_gusta": m.get("like_count"),
                "comentarios": m.get("comments_count"), "enlace": m.get("permalink")} for m in body["media"]["data"]],
        }, warnings=["Sólo Instagram: la página de Facebook y los mensajes privados no están conectados."])

    def _number(self) -> Reading:
        account = str(self._config.get("cuenta_whatsapp") or "")
        token = env_value(self._config.get("env") or "", self._config.get("clave") or "") if self._config.get("env") else None
        if not token or not account.isdigit():
            raise ConnectorError("sin_acceso", "Falta el acceso a la cuenta de WhatsApp en esta máquina.")

        def get(path: str, fields: str) -> list[dict]:
            status, body = self._http("GET", f"{self.GRAPH}/{account}/{path}?" + urllib.parse.urlencode(
                {"fields": fields, "limit": 100}), token)
            if status != 200 or not isinstance(body, dict) or not isinstance(body.get("data"), list):
                error = (body or {}).get("error") if isinstance(body, dict) else None
                raise rejected("Meta", 401 if (error or {}).get("code") == 190 else status if status != 200 else 502)
            return body["data"]

        numbers = get("phone_numbers", "display_phone_number,verified_name,quality_rating,status,messaging_limit_tier")
        templates = get("message_templates", "name,status,category,rejected_reason")
        quality = {"GREEN": "buena", "YELLOW": "media", "RED": "mala", "UNKNOWN": "sin datos"}
        return Reading(source="Meta (cuenta de WhatsApp de Nienfos)", data={
            "numeros": [{"nombre": n.get("verified_name"), "numero": n.get("display_phone_number"),
                         "conectado": n.get("status") == "CONNECTED",
                         "calidad": quality.get(n.get("quality_rating"), n.get("quality_rating")),
                         "tope_diario": n.get("messaging_limit_tier")} for n in numbers],
            "plantillas": [{"nombre": t["name"], "estado": t["status"], "tipo": t.get("category"),
                            "motivo": None if t.get("rejected_reason") in (None, "NONE") else t["rejected_reason"]}
                           for t in templates]})


class DriveConnector:
    """La cuenta de Drive de Bruno. Google da el permiso `drive.readonly`: con este acceso no se puede escribir."""

    id, name = "drive", "Google Drive de Bruno"
    params = frozenset({"ver", "buscar", "dias", "limite", "id", "desde"})
    cache_seconds = 0.0  # Es personal: no queda ni en memoria.
    permission = READ_ONLY
    usage = ("drive: sólo si Bruno pide algo de su Drive. buscar=<palabras> (nombre o contenido; opcional dias= y limite=), "
             "y ver=archivo con id=<id> para leer uno (desde=<letra> sigue). Es su cuenta personal: contale sólo lo que "
             "preguntó y no copies su contenido a informes, archivos ni pedidos")
    SCOPE = "https://www.googleapis.com/auth/drive.readonly"
    API = "https://www.googleapis.com/drive/v3"
    FIELDS = "id,name,mimeType,modifiedTime,webViewLink"
    CHUNK = 8000
    _ID = re.compile(r"[A-Za-z0-9_-]{10,100}")
    _KINDS = {"document": "documento", "spreadsheet": "planilla", "presentation": "presentación", "folder": "carpeta",
              "form": "formulario", "shortcut": "acceso directo", "application/pdf": "PDF",
              "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word",
              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "Excel"}
    _READERS = {"application/pdf": pdf_text,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document": word_text}
    _EXPORT = {"document": "text/plain", "spreadsheet": "text/csv", "presentation": "text/plain"}

    def __init__(self, config: dict, http=http_json, form=http_form, text: Callable[[str, str], tuple[int, bytes]] = http_file,
                 now: Callable[[], datetime] = utcnow) -> None:
        self._file = config.get("acceso") or f"{ACCESS_DIR}/drive.json"
        self._http, self._form, self._text, self._now = http, form, text, now

    def access(self) -> dict[str, Any]:
        return read_access(self._file) if os.path.lexists(Path(self._file).expanduser()) else {}

    def probe(self) -> dict[str, str]:
        return {"ver": "cuenta"}  # Comprueba el acceso sin mirar ningún archivo.

    def _enter(self) -> tuple[str, str | None]:
        own = read_access(self._file)
        status, body = self._form("https://oauth2.googleapis.com/token", {
            "grant_type": "refresh_token", "refresh_token": own["token"],
            "client_id": str(own.get("client_id")), "client_secret": str(own.get("client_secret"))})
        if status in (400, 401):
            raise ConnectorError("acceso_rechazado", "Google no acepta el acceso a Drive: venció o fue revocado.")
        if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
            raise rejected("Google", status if status != 200 else 502)
        if set(str(body.get("scope", "")).split()) != {self.SCOPE}:
            raise ConnectorError("permiso_excesivo", "El acceso a Drive permite más que leer: no lo uso.")
        left = body.get("refresh_token_expires_in")
        return body["access_token"], (self._now() + timedelta(seconds=left)).isoformat() if left else None

    def _get(self, token: str, path: str, **query: Any) -> dict:
        status, body = self._http("GET", f"{self.API}{path}?{urllib.parse.urlencode(query)}", token)
        if status == 404:
            raise BadQuery("Ese archivo no está en el Drive de Bruno.")
        if status == 403 and "ratelimit" in json.dumps(body).casefold():
            status = 429
        if status != 200 or not isinstance(body, dict):
            raise rejected("Google Drive", status if status != 200 else 502)
        return body

    def _row(self, f: dict) -> dict:
        kind = f["mimeType"].removeprefix("application/vnd.google-apps.")
        return {"id": f["id"], "nombre": f["name"], "tipo": self._KINDS.get(kind, kind),
                "modificado": local(f.get("modifiedTime")), "enlace": f.get("webViewLink")}

    def read(self, params: dict[str, str]) -> Reading:
        what = view(params, ("buscar", "archivo", "cuenta"))
        warnings: list[str] = []
        words = (params.get("buscar") or "").strip()
        limit, days = _int(params, "limite", 10, 1, 30), _int(params, "dias", 0, 0, 3650)
        start = _int(params, "desde", 0, 0, 2_000_000)
        if what == "buscar" and not words:
            raise BadQuery("Falta «buscar» con lo que pidió Bruno.")
        if what == "archivo" and not self._ID.fullmatch(params.get("id") or ""):
            raise BadQuery("Falta «id» del archivo (sale en la búsqueda).")
        token, expires = self._enter()
        if what == "cuenta":
            self._get(token, "/about", fields="kind")
            data: dict[str, Any] = {"conectada": True}
        elif what == "buscar":
            quoted = words[:200].replace("\\", "\\\\").replace("'", "\\'")
            q = f"trashed=false and (name contains '{quoted}' or fullText contains '{quoted}')"
            if days:
                q += f" and modifiedTime > '{(self._now() - timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%S')}'"
            found = self._get(token, "/files", q=q, pageSize=limit, fields=f"nextPageToken,files({self.FIELDS})")
            if found.get("nextPageToken"):
                warnings.append(f"Hay más resultados: se muestran {limit}.")
            data = {"buscado": words, "cantidad": len(found["files"]), "archivos": [self._row(f) for f in found["files"]]}
        else:
            data = self._content(token, params["id"], start, warnings)
        return Reading(source="Google Drive de Bruno", data=data, warnings=warnings, expires_at=expires)

    # Para el detector de novedades; ningún rol llega a esto. Google filtra por nombre: lo personal ni se recibe.
    _WORK = ("Nienfos", "reunión", "relevamiento", "minuta", "transcripción", "presupuesto", "contrato")

    def news(self, params: dict[str, str]) -> Reading:
        """Nombre y fecha de lo último de reuniones y de Nienfos. No abre archivos."""
        since = self._now() - timedelta(days=_int(params, "dias", 2, 1, 30))
        token, expires = self._enter()
        found = self._get(token, "/files", pageSize=100, orderBy="modifiedTime desc", q=(
            "trashed=false and (" + " or ".join(f"name contains '{w}'" for w in self._WORK)
            + f") and modifiedTime > '{since.strftime('%Y-%m-%dT%H:%M:%S')}'"),
            fields="nextPageToken,files(id,name,mimeType,modifiedTime,createdTime)")
        rows = [self._row(f) | {"nuevo": (parse_at(f.get("createdTime")) or since) > since} for f in found["files"]]
        return Reading("Google Drive de Bruno", {"archivos": rows},
                       ["La lista vino cortada."] if found.get("nextPageToken") else [], expires)

    def _content(self, token: str, file_id: str, start: int, warnings: list[str]) -> dict:
        meta = self._get(token, f"/files/{file_id}", fields=self.FIELDS)
        kind = meta["mimeType"].removeprefix("application/vnd.google-apps.")
        path = f"{self.API}/files/{file_id}"
        if kind in self._EXPORT:
            url = f"{path}/export?" + urllib.parse.urlencode({"mimeType": self._EXPORT[kind]})
            if kind == "spreadsheet":
                warnings.append("De una planilla se lee sólo la primera hoja.")
        elif meta["mimeType"].startswith("text/") or meta["mimeType"] == "application/json" or meta["mimeType"] in self._READERS:
            url = f"{path}?alt=media"
        else:
            warnings.append("De este tipo de archivo no se puede leer el contenido por acá: sólo nombre, fecha y enlace.")
            return self._row(meta)
        status, raw = self._text(url, token)
        if status != 200:
            raise rejected("Google Drive", status)
        try:
            text = self._READERS.get(meta["mimeType"], lambda b: b.decode("utf-8-sig", "replace"))(raw)
        except (ValueError, KeyError, zipfile.BadZipFile):
            raise ConnectorError("respuesta", "Ese archivo no se pudo abrir: puede estar dañado o con clave.") from None
        if not text:
            warnings.append("No tiene texto para leer: puede ser un escaneo.")
        if start + self.CHUNK < len(text):
            warnings.append(f"El texto sigue: pedí desde={start + self.CHUNK}.")
        return self._row(meta) | {"letras": len(text), "desde": start, "texto": text[start:start + self.CHUNK]}


# -- WhatsApp de Nienfos ---------------------------------------------------------------------------------------------

class WhatsAppConnector(Keyed):
    id, name = "whatsapp", "WhatsApp de Nienfos (chats y grupos)"
    params = frozenset({"ver", "chat", "buscar", "dias", "limite"})
    cache_seconds = 30.0
    permission = READ_ONLY
    usage = ("whatsapp: chats del número de Nienfos con clientes (dias=7, buscar=<nombre>), ver=chat con chat=<id>, "
             "ver=grupos para los grupos y los avisos publicados")
    _REASONS = {
        "expired": ("acceso_vencido", "Venció el acceso de lectura a los chats: hay que renovarlo."),
        "unauthorized": ("acceso_rechazado", "El servicio no reconoce el acceso (revocado o reemplazado)."),
        "not_configured": ("acceso_revocado", "El servicio no tiene habilitada la lectura de los chats.")}

    def access(self) -> dict[str, Any]:
        return read_access(self._file)

    def probe(self) -> dict[str, str]:
        return {"ver": "grupos"}  # Prueba el acceso sin abrir conversaciones.

    def _get(self, access: dict, path: str, **query: Any) -> dict:
        status, body = self._http("GET", f"{str(access.get('origin', '')).rstrip('/')}/api/equipo/{path}?"
                                  + urllib.parse.urlencode({k: v for k, v in query.items() if v}), access["token"])
        if status != 200:
            error = body.get("error") if isinstance(body, dict) else None
            if error == "chat_not_found":
                raise BadQuery("No hay un chat con ese id.")
            raise ConnectorError(*self._REASONS.get(error, ("servicio", f"WhatsApp respondió con error ({status}).")))
        if not isinstance(body, dict):
            raise ConnectorError("respuesta", "WhatsApp respondió algo que no entiendo.")
        return body

    def read(self, params: dict[str, str]) -> Reading:
        what = "chat" if params.get("chat") else view(params, ("chats", "chat", "grupos"))
        access, warnings = self.access(), []
        when = lambda ms: local(datetime.fromtimestamp(ms / 1000, timezone.utc)) if ms else None  # noqa: E731
        who = {"bot": "asistente", "staff": "una persona de Nienfos", "app": "una persona de Nienfos"}
        if what == "chat":
            chat = slug(params, "chat")
            if not chat:
                raise BadQuery("Falta «chat» (el id que trae la lista).")
            body = self._get(access, "chat", id=chat, limit=_int(params, "limite", 50, 1, 200))
            data = {"chat": chat, "nombre": body.get("name"), "atiende": "el asistente" if body["mode"] == "bot" else "una persona",
                    "mensajes": [{"hora": when(m["at"]), "de": "el contacto" if m["direction"] == "in" else who.get(m.get("author"), "Nienfos"),
                                  "texto": m["text"]} for m in body["messages"]]}
            if body.get("more"):
                warnings.append("Hay mensajes anteriores que no se muestran.")
        elif what == "grupos":
            body = self._get(access, "grupos")
            seen = body.get("listener")
            if not seen or not seen["online"]:
                warnings.append("La cuenta que está en los grupos no está conectada"
                                + (f" (última señal {when(seen['at'])})" if seen else "") + ": la lista puede estar vieja.")
            warnings.append("De los grupos se ven el nombre y los avisos que publicó Nienfos, no lo que escribe cada uno.")
            data = {"grupos": [g["subject"] for g in body["groups"]], "avisos": [
                {"grupo": p["group"], "tipo": p["kind"], "estado": p["status"], "hora": when(p["at"]), "texto": p["text"]}
                for p in body["posts"]]}
        else:
            days, limit = _int(params, "dias", 7, 1, 90), _int(params, "limite", 30, 1, 100)
            body = self._get(access, "chats", days=days, limit=limit, q=(params.get("buscar") or "")[:80])
            data = {"dias": days, "cantidad": len(body["chats"]), "chats": [{
                "id": c["id"], "nombre": c.get("name"), "telefono_termina_en": c["ending"],
                "ultimo_mensaje": when(c["at"]), "lo_escribio": "el contacto" if c["direction"] == "in" else who.get(c.get("author"), "Nienfos"),
                "texto": c["text"], "atiende": "el asistente" if c["mode"] == "bot" else "una persona"} for c in body["chats"]]}
            if body.get("more"):
                warnings.append("Hay más chats: esta lista está cortada.")
        env = access.get("environment")
        return Reading(source="WhatsApp de Nienfos" + ("" if env == "production" else f" ({env}, no es el real)"),
                       data=data, warnings=warnings, expires_at=body.get("accessExpiresAt") or access.get("expiresAt"))


OPS_CONNECTORS = (AppsConnector, GitHubConnector, CloudflareConnector, ServicesConnector, ClaudeUsageConnector,
                  StoresConnector, MetaConnector, WhatsAppConnector, DriveConnector)


def build_ops(config: dict) -> list:
    """Sólo las que esta máquina configuró; las declaradas pendientes dicen qué les falta."""
    from backend.app.application.services.role_connectors_extra import EXTRA_CONNECTORS
    from backend.app.application.services.role_connectors_gcloud import GoogleCloudConnector
    from backend.app.application.services.role_expenses import ExpensesConnector

    built = [c(config[c.id]) for c in (*OPS_CONNECTORS, *EXTRA_CONNECTORS, GoogleCloudConnector, ExpensesConnector) if isinstance(config.get(c.id), dict)]
    ready = {c.id for c in built} | {"bridge", "correo", "calendario", "gestion"}
    waiting = config.get("pendientes") if isinstance(config.get("pendientes"), dict) else {}
    return built + [PendingConnector(id, str(p.get("nombre") or id), str(p.get("motivo") or "Falta conectarlo."))
                    for id, p in waiting.items() if isinstance(p, dict) and id not in ready and SLUG.fullmatch(id)]
