"""El Encargado delega: un chat por proyecto, un tablero liviano y avisos de a uno.

Bruno le habla sólo al Encargado. Cuando pide algo sobre un proyecto, el
Encargado no hace el trabajo: abre (o reutiliza) un chat del Bridge en ese
proyecto con el pedido completo y queda en espera sin gastar turnos. El tablero
vive en un archivo del backend (no en el contexto del modelo), así sobrevive a
la rotación de sesiones del modo voz y a reinicios.

- Al terminar el chat hijo el aviso al teléfono es el push existente del Bridge
  (el título del chat empieza con «Encargo · » y el push lo dice como «Terminó
  lo de PATSA»); al volver al modo voz el Encargado cuenta el resultado.
- «Pasalo a QA» va al MISMO chat hijo; las decisiones que pide el hijo llegan
  como aviso y la respuesta de Bruno vuelve al hijo.
- «¿Cómo va PATSA?» se contesta desde el tablero y el último texto del hijo,
  sin despertarlo.
- Pedidos de plataforma/SDK van a un chat de la Ingeniera y, al terminar, se
  ofrece pasarlos a los clientes que nombró.
"""
from __future__ import annotations

import difflib
import json
import re
import threading
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable
from uuid import uuid4

CHILD_TITLE_PREFIX = "Encargo · "
DECISION_MARKER = "DECISIÓN:"
SPOKEN_MARKER = "PARA BRUNO:"
CLIENTS_MARKER = "CLIENTES:"

WORKING = "trabajando"
WAITING = "esperando_decision"
FINISHED = "terminado"
FAILED = "fallo"
ACTIVE_STATES = {WORKING, WAITING}
STATUS_SPOKEN = {
    WORKING: "trabajando",
    WAITING: "esperando tu decisión",
    FINISHED: "terminado",
    FAILED: "falló",
}

REUSE_WINDOW = timedelta(hours=24)
FOCUS_WINDOW = timedelta(hours=2)
DECISION_WINDOW = timedelta(minutes=15)
MAX_BOARD = 40
SPOKEN_LIMIT = 320

GENERIC_TOKENS = {
    "nienfos", "web", "app", "apps", "com", "prueba", "sync", "proyecto", "the",
    "de", "la", "el", "los", "las", "y", "mi", "dev", "qa", "prod",
}
PLATFORM_KEYWORDS = {"sdk", "plataforma", "paquete", "paquetes", "fabrica"}

CHILD_BRIEF = (
    "Encargo de Bruno, dictado por voz al Encargado de Nienfos, que te lo "
    "delega a este chat del proyecto {project}. Hacé el trabajo completo acá, "
    "siguiendo AGENTS.md, CLAUDE.md y las reglas habituales del proyecto.\n"
    "Reglas del encargo:\n"
    "- Podés publicar y probar en dev. QA de clientes y producción sólo con el "
    "OK explícito de Bruno en este chat; si hace falta, pedilo como decisión.\n"
    "- Si necesitás que Bruno decida algo, terminá tu respuesta con una línea "
    "«" + DECISION_MARKER + " <pregunta corta, de sí o no o con dos opciones>» "
    "y esperá su respuesta.\n"
    "- Al terminar, cerrá tu respuesta con una línea «" + SPOKEN_MARKER + " <una "
    "o dos frases para decirle en voz alta qué quedó hecho y qué falta>», sin "
    "rutas, código ni URLs.\n"
    "{extra}"
    "Pedido de Bruno: {request}"
)

PLATFORM_EXTRA = (
    "- Es un cambio de plataforma (SDK, paquetes o fábrica): lo hace la "
    "Ingeniera. Si después hay que actualizar apps de clientes, agregá una línea "
    "«" + CLIENTS_MARKER + " <carpetas de los proyectos separadas por coma>».\n"
)

FOLLOW_UP_BRIEF = (
    "Bruno responde por voz, a través del Encargado, en este mismo encargo. "
    "Mismas reglas: producción y QA de clientes sólo con su OK explícito; "
    "«" + DECISION_MARKER + "» si necesitás otra decisión y «" + SPOKEN_MARKER
    + "» al terminar.\nBruno dice: {message}"
)

CLIENT_UPGRADE_REQUEST = (
    "Actualizá este proyecto al cambio de plataforma que terminó la Ingeniera "
    "(«{request}»). Lo que contó: {summary}"
)

SUMMARY_SYSTEM = (
    "Resumís para Bruno, que escucha manejando, el resultado de un trabajo en "
    "el proyecto {project}. Una o dos frases en castellano rioplatense: qué "
    "quedó hecho y qué falta. Sin rutas, código, URLs ni markdown. No inventes."
)

QuickModel = Callable[[str, str, float], str | None]


# -- texto -------------------------------------------------------------------

def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


_WORD = re.compile(r"[a-z0-9ñ]+")


def words(text: str) -> list[str]:
    return _WORD.findall(normalize(text))


def project_display_name(name: str) -> str:
    """«patsa» → «PATSA», «polo-barber» → «Polo Barber»."""
    base = (name or "").strip()
    if not base:
        return "el proyecto"
    if re.fullmatch(r"[a-z0-9]{2,5}", base):
        return base.upper()
    parts = [p for p in re.split(r"[-_.\s]+", base) if p]
    return " ".join(p.upper() if len(p) <= 3 and p.isalpha() and p not in {"com"} else p.capitalize() for p in parts)


def _strip_markdown(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[`*_#>|]", "", text)
    return " ".join(text.split())


def marker_line(content: str, marker: str) -> str | None:
    """Last «MARKER: texto» line, tolerating markdown and missing accents."""
    wanted = normalize(marker).rstrip(":")
    found = None
    for raw in (content or "").splitlines():
        line = raw.strip().lstrip("-*>_ ").replace("**", "").replace("__", "").strip()
        head, sep, rest = line.partition(":")
        if sep and normalize(head).strip() == wanted and rest.strip():
            found = rest.strip().strip("«»\"' ")
    return found


def spoken_excerpt(text: str, limit: int = SPOKEN_LIMIT) -> str:
    clean = _strip_markdown(text)
    if len(clean) <= limit:
        return clean
    sentences = re.split(r"(?<=[.!?])\s+", clean)
    out = ""
    for sentence in sentences:
        if len(out) + len(sentence) + 1 > limit:
            break
        out = f"{out} {sentence}".strip()
    return out or clean[: limit - 1].rstrip() + "…"


def short_request(text: str, limit: int = 48) -> str:
    clean = " ".join((text or "").split())
    return clean if len(clean) <= limit else clean[: limit - 1].rstrip() + "…"


def delegated_push_text(
    session_title: str | None, workspace_name: str, content: str | None, status: str
) -> tuple[str, str, str] | None:
    """Push wording for a chat the Encargado opened: «Terminó lo de PATSA»."""
    if not (session_title or "").startswith(CHILD_TITLE_PREFIX):
        return None
    name = project_display_name(workspace_name)
    question = marker_line(content or "", DECISION_MARKER)
    if status == "failed":
        return (
            f"Lo de {name} necesita atención",
            spoken_excerpt(content or "", 160) or "El trabajo no pudo terminar.",
            "Necesita atención",
        )
    if question:
        return (f"{name} necesita tu decisión", spoken_excerpt(question, 160), "Necesita tu decisión")
    spoken = marker_line(content or "", SPOKEN_MARKER)
    return (
        f"Terminó lo de {name}",
        spoken_excerpt(spoken or content or "", 160) or "Tocá para escuchar el resumen.",
        "Trabajo finalizado",
    )


# -- proyectos -----------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Project:
    name: str
    path: str

    @property
    def display(self) -> str:
        return project_display_name(self.name)


class ProjectDirectory:
    """Finds the Bridge workspace a spoken sentence talks about."""

    def __init__(
        self,
        projects: Iterable[Project],
        *,
        aliases: dict[str, str] | None = None,
        platform_name: str = "nienfos-platform",
    ) -> None:
        self.projects = [
            p for p in projects
            if not p.name.startswith(("work-", ".")) and p.name
        ]
        self.platform_name = platform_name
        self._keys: list[tuple[tuple[str, ...], Project]] = []
        by_name = {p.name: p for p in self.projects}
        for project in self.projects:
            for key in self._project_keys(project.name):
                self._keys.append((key, project))
        for alias, target in (aliases or {}).items():
            project = by_name.get(target) or next(
                (p for p in self.projects if p.path == target), None
            )
            if project is not None:
                self._keys.append((tuple(words(alias)), project))
        # Longest keys first: «polo barber» before «polo».
        self._keys.sort(key=lambda item: -len(" ".join(item[0])))

    @staticmethod
    def _project_keys(name: str) -> list[tuple[str, ...]]:
        tokens = words(name.replace("-", " ").replace("_", " ").replace(".", " "))
        if not tokens:
            return []
        keys = [tuple(tokens)]
        if len(tokens) > 1:
            keys.append(("".join(tokens),))
        distinctive = [t for t in tokens if t not in GENERIC_TOKENS]
        if distinctive and (len(distinctive[0]) >= 3 or len(tokens) > 1):
            keys.append((distinctive[0],))
        return keys

    def by_name(self, name: str | None) -> Project | None:
        if not name:
            return None
        target = normalize(name).strip()
        for project in self.projects:
            if normalize(project.name) == target or project.path == name:
                return project
        return self.match(name)

    def match(self, text: str) -> Project | None:
        tokens = words(text)
        if not tokens:
            return None
        for key, project in self._keys:
            size = len(key)
            for i in range(len(tokens) - size + 1):
                if tuple(tokens[i:i + size]) == key:
                    return project
        # Whisper variants: «Patza», «Pehuén»… only for long single words.
        singles = {key[0]: project for key, project in self._keys if len(key) == 1 and len(key[0]) >= 5}
        for token in tokens:
            if len(token) < 5:
                continue
            close = difflib.get_close_matches(token, list(singles), n=1, cutoff=0.8)
            if close:
                return singles[close[0]]
        return None

    def is_platform(self, project: Project | None) -> bool:
        return project is not None and project.name == self.platform_name


# -- intención ---------------------------------------------------------------

_STATUS = re.compile(
    r"\b(como (va|van|viene|vienen|anda|andan|esta|estan|sigue|quedo)|"
    r"en que (anda|andan|esta|estan|quedo)|que (paso|onda|hay|novedades) con|"
    r"novedades|ya termino|termino|terminaron|que hay abierto|que tenes abierto)\b"
)
_AFFIRMATIVE_START = re.compile(
    r"^(si|no|dale|perfecto|ok|okay|listo|bueno|genial|joya|buenisimo|"
    r"barbaro|de una|claro|avanza|segui|hacelo|hacela|mandale|metele)\b"
)
_CLITIC_IMPERATIVE = re.compile(r"\b\w{2,}[aei]l[oae]s?\b")
_ENVIRONMENT = re.compile(r"\b(qa|prod|produccion|dev|desarrollo|testflight|play)\b")
_CLIENTS = re.compile(r"\b(clientes|todas las apps|a todos)\b")


def is_status_question(text: str) -> bool:
    return bool(_STATUS.search(normalize(text)))


def is_follow_up(text: str) -> bool:
    n = " ".join(words(text))
    if not n:
        return False
    return bool(
        _AFFIRMATIVE_START.search(n)
        or _CLITIC_IMPERATIVE.search(n)
        or _ENVIRONMENT.search(n)
    )


def mentions_platform(text: str) -> bool:
    return bool(set(words(text)) & PLATFORM_KEYWORDS)


@dataclass(slots=True)
class LocalReply:
    """An answer the Encargado gives without running an agent."""

    action: str  # delegated | forwarded | status | overview | clarify | fanout
    speech: str
    session_id: str | None = None
    delegation_id: str | None = None


# -- servicio ------------------------------------------------------------------

def _iso(value: datetime) -> str:
    return value.isoformat()


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _status(value) -> str:
    return str(getattr(value, "value", value) or "")


class DelegationService:
    def __init__(
        self,
        *,
        message_service,
        state_path: str,
        list_projects: Callable[[], Iterable[Project]] | None = None,
        project_aliases: dict[str, str] | None = None,
        platform_workspace: str | None = None,
        now: Callable[[], datetime] | None = None,
        quick_model: QuickModel | None = None,
    ) -> None:
        self._messages = message_service
        self._path = Path(state_path)
        self._list_projects = list_projects or self._default_projects
        self._aliases = dict(project_aliases or {})
        self._platform_workspace = platform_workspace
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._quick_model = quick_model
        self._lock = threading.RLock()

    # -- estado durable ----------------------------------------------------------
    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            data = {}
        data.setdefault("delegations", [])
        data.setdefault("notices", [])
        return data

    def _save(self, data: dict) -> None:
        data.pop("_dirty", None)
        data["delegations"] = data["delegations"][-MAX_BOARD:]
        data["notices"] = [
            n for n in data["notices"] if not n.get("delivered_at")
        ][-MAX_BOARD:] + [
            n for n in data["notices"] if n.get("delivered_at")
        ][-10:]
        data["notices"].sort(key=lambda n: n.get("created_at", ""))
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._path)

    def _synced(self) -> dict:
        """Load the board, fold in what the child chats did, persist changes."""
        data = self._load()
        if self._refresh(data) or data.get("_dirty"):
            self._save(data)
        return data

    def _default_projects(self) -> list[Project]:
        try:
            workspaces = self._messages.list_workspaces()
        except Exception:
            return []
        return [Project(name=w.name, path=w.path) for w in workspaces]

    def directory(self) -> ProjectDirectory:
        platform_name = Path(self._platform_workspace).name if self._platform_workspace else "nienfos-platform"
        return ProjectDirectory(
            self._list_projects(), aliases=self._aliases, platform_name=platform_name
        )

    # -- consultas ---------------------------------------------------------------
    def board(self) -> list[dict]:
        with self._lock:
            data = self._synced()
            return [self._public(d) for d in reversed(data["delegations"])]

    @staticmethod
    def _public(d: dict) -> dict:
        return {
            "id": d["id"],
            "project": d["project"],
            "project_name": d["project_name"],
            "kind": d.get("kind", "project"),
            "request": d["request"],
            "session_id": d["session_id"],
            "status": d["status"],
            "status_text": STATUS_SPOKEN.get(d["status"], d["status"]),
            "summary": d.get("summary"),
            "question": d.get("question"),
            "clients": d.get("clients") or [],
            "created_at": d["created_at"],
            "updated_at": d["updated_at"],
        }

    def board_context(self) -> str:
        """Short board text for the Encargado's agent turns."""
        items = self.board()[:8]
        if not items:
            return "No hay trabajos delegados abiertos."
        lines = []
        for d in items:
            extra = d.get("question") or d.get("summary") or ""
            lines.append(
                f"- {d['project_name']} ({d['status_text']}): {short_request(d['request'], 80)}"
                + (f" — {short_request(extra, 120)}" if extra else "")
            )
        return "Trabajos delegados (tablero):\n" + "\n".join(lines)

    def is_project_sentence(self, text: str) -> bool:
        directory = self.directory()
        project = directory.match(text)
        return project is not None and not directory.is_platform(project)

    # -- delegar / reenviar -----------------------------------------------------
    def delegate(self, project_name: str, request: str, *, kind: str | None = None) -> LocalReply:
        directory = self.directory()
        project = directory.by_name(project_name)
        if project is None:
            raise ValueError(f"No encuentro el proyecto «{project_name}».")
        with self._lock:
            data = self._synced()
            reply = self._delegate_locked(data, directory, project, request, kind=kind)
            self._save(data)
            return reply

    def _platform_project(self, directory: ProjectDirectory) -> Project | None:
        if self._platform_workspace:
            return Project(name=Path(self._platform_workspace).name, path=self._platform_workspace)
        return next((p for p in directory.projects if directory.is_platform(p)), None)

    def _delegate_locked(
        self,
        data: dict,
        directory: ProjectDirectory,
        project: Project,
        request: str,
        *,
        kind: str | None = None,
    ) -> LocalReply:
        kind = kind or ("platform" if directory.is_platform(project) else "project")
        existing = self._reusable(data, project.path)
        if existing is not None:
            return self._forward_locked(
                data, existing, request, new_request=True
            )
        session = self._messages.create_session(
            title=CHILD_TITLE_PREFIX
            + ("Ingeniera · " if kind == "platform" else "")
            + short_request(request),
            workspace_path=project.path,
        )
        execution = CHILD_BRIEF.format(
            project=project.display,
            request=request,
            extra=PLATFORM_EXTRA if kind == "platform" else "",
        )
        job = self._messages.submit_message(
            request, session_id=session.id, execution_message=execution
        )
        now = _iso(self._now())
        record = {
            "id": uuid4().hex[:12],
            "project": project.name,
            "project_name": project.display if kind != "platform" else "la Ingeniera",
            "workspace_path": project.path,
            "kind": kind,
            "request": request,
            "session_id": session.id,
            "status": WORKING,
            "last_job_id": getattr(job, "id", None),
            "summary": None,
            "question": None,
            "clients": [],
            "seen_message_id": None,
            "created_at": now,
            "updated_at": now,
        }
        data["delegations"].append(record)
        data["focus"] = {"id": record["id"], "at": now}
        if kind == "platform":
            speech = (
                "Es de plataforma: se lo pasé a la Ingeniera. Cuando termine te "
                "aviso y vemos a qué clientes pasarlo."
            )
        else:
            speech = f"Listo, se lo pasé al chat de {project.display}. Te aviso cuando termine."
        return LocalReply("delegated", speech, session.id, record["id"])

    def _reusable(self, data: dict, workspace_path: str) -> dict | None:
        now = self._now()
        for record in reversed(data["delegations"]):
            if record["workspace_path"] != workspace_path:
                continue
            session = self._messages.get_session(record["session_id"])
            if session is None or getattr(session, "archived_at", None):
                continue
            updated = _parse(record["updated_at"]) or now
            if record["status"] in ACTIVE_STATES or now - updated <= REUSE_WINDOW:
                return record
            return None
        return None

    def forward(self, delegation_id: str, message: str) -> LocalReply:
        with self._lock:
            data = self._synced()
            record = next((d for d in data["delegations"] if d["id"] == delegation_id), None)
            if record is None:
                raise ValueError("Ese trabajo ya no está en el tablero.")
            reply = self._forward_locked(data, record, message)
            self._save(data)
            return reply

    def _forward_locked(
        self, data: dict, record: dict, message: str, *, new_request: bool = False
    ) -> LocalReply:
        execution = FOLLOW_UP_BRIEF.format(message=message)
        steered = None
        if record["status"] == WORKING and record.get("last_job_id"):
            job = self._messages.get_job(record["last_job_id"])
            if job is not None and _status(job.status) in {"pending", "running"}:
                try:
                    steered = self._messages.steer_job(record["last_job_id"], message)
                except Exception:
                    steered = None
        if steered is None:
            job = self._messages.submit_message(
                message, session_id=record["session_id"], execution_message=execution
            )
            record["last_job_id"] = getattr(job, "id", None)
        now = _iso(self._now())
        record["status"] = WORKING
        record["question"] = None
        record["updated_at"] = now
        if new_request:
            record["request"] = message
        # Older unspoken notices of this job are stale now.
        data["notices"] = [
            n for n in data["notices"]
            if n.get("delivered_at") or n.get("delegation_id") != record["id"]
        ]
        data["focus"] = {"id": record["id"], "at": now}
        name = record["project_name"]
        speech = (
            f"Se lo sumé al chat de {name} que ya está en eso."
            if new_request
            else f"Se lo dije al chat de {name}. Te aviso cuando termine."
        )
        return LocalReply("forwarded", speech, record["session_id"], record["id"])

    # -- seguimiento del hijo ------------------------------------------------------
    def refresh(self) -> list[dict]:
        """Poll child chats; returns the notices created now."""
        with self._lock:
            data = self._load()
            created = self._refresh(data)
            if created or data.get("_dirty"):
                self._save(data)
            return created

    def _child_busy(self, record: dict) -> bool:
        session = self._messages.get_session(record["session_id"])
        if session is None:
            return False
        if getattr(session, "active_agent_run_id", None):
            return True
        try:
            jobs = self._messages.list_stored_jobs_for_session(record["session_id"])
        except Exception:
            jobs = []
        return any(_status(j.status) in {"pending", "running"} for j in jobs)

    def _last_assistant(self, session_id: str):
        try:
            messages = self._messages.list_messages(session_id)
        except Exception:
            return None
        for message in reversed(messages):
            if _status(getattr(message, "role", "")) == "assistant":
                return message
        return None

    def _refresh(self, data: dict) -> list[dict]:
        created: list[dict] = []
        finished: list[tuple[dict, object, str]] = []
        now = self._now()
        for record in data["delegations"]:
            if record["status"] in {WAITING, FINISHED}:
                # Bruno also writes in the child chat from the app: follow it.
                updated = _parse(record["updated_at"]) or now
                if now - updated <= REUSE_WINDOW and self._child_busy(record):
                    record["status"] = WORKING
                    record["updated_at"] = _iso(now)
                    data["_dirty"] = True
                continue
            if record["status"] != WORKING:
                continue
            if self._messages.get_session(record["session_id"]) is None:
                record["status"] = FAILED
                record["summary"] = "El chat del proyecto ya no existe."
                record["updated_at"] = _iso(self._now())
                data["_dirty"] = True
                continue
            if self._child_busy(record):
                continue
            message = self._last_assistant(record["session_id"])
            if message is None:
                continue
            status = _status(getattr(message, "status", ""))
            if status not in {"completed", "failed", "cancelled"}:
                continue
            if message.id == record.get("seen_message_id"):
                continue
            finished.append((record, message, status))
        # Several chats ending between two polls: announce in the order they ended.
        finished.sort(key=lambda item: str(getattr(item[1], "updated_at", "") or ""))
        for record, message, status in finished:
            record["seen_message_id"] = message.id
            created.append(self._settle(data, record, message, status))
        return created

    def _settle(self, data: dict, record: dict, message, status: str) -> dict:
        content = str(getattr(message, "content", "") or "")
        now = _iso(self._now())
        name = record["project_name"]
        question = marker_line(content, DECISION_MARKER)
        if status != "completed":
            record["status"] = FAILED
            record["summary"] = spoken_excerpt(content, 200) or "El trabajo no pudo terminar."
            speech = f"Lo de {name} falló: {record['summary']}"
            kind = "failed"
        elif question:
            record["status"] = WAITING
            record["question"] = question
            speech = f"{name} necesita que decidas: {question}"
            kind = "decision"
        else:
            record["status"] = FINISHED
            record["summary"] = self._spoken_summary(record, content)
            clients = marker_line(content, CLIENTS_MARKER)
            if record.get("kind") == "platform" and clients:
                record["clients"] = [
                    c.strip(" .") for c in re.split(r",|\by\b", clients) if c.strip(" .")
                ]
            speech = f"Terminó lo de {name}. {record['summary']}".strip()
            if record.get("clients"):
                names = ", ".join(project_display_name(c) for c in record["clients"])
                speech += f" ¿Lo paso a {names}?"
            kind = "finished"
        record["updated_at"] = now
        notice = {
            "id": uuid4().hex[:12],
            "delegation_id": record["id"],
            "session_id": record["session_id"],
            "project_name": name,
            "kind": kind,
            "speech": speech,
            "created_at": now,
            "delivered_at": None,
        }
        data["notices"].append(notice)
        return notice

    def _spoken_summary(self, record: dict, content: str) -> str:
        marked = marker_line(content, SPOKEN_MARKER)
        if marked:
            return spoken_excerpt(marked)
        if self._quick_model is not None and content.strip():
            try:
                text = self._quick_model(
                    SUMMARY_SYSTEM.format(project=record["project_name"]),
                    content[-6000:],
                    30.0,
                )
            except Exception:
                text = None
            if text and text.strip():
                return spoken_excerpt(text.strip())
        return spoken_excerpt(content) or "Quedó listo."

    # -- avisos hablados --------------------------------------------------------
    def next_notice(self) -> dict | None:
        with self._lock:
            data = self._synced()
            pending = [n for n in data["notices"] if not n.get("delivered_at")]
            return dict(pending[0]) | {"pending": len(pending)} if pending else None

    def ack_notice(self, notice_id: str) -> bool:
        with self._lock:
            data = self._load()
            for notice in data["notices"]:
                if notice["id"] == notice_id and not notice.get("delivered_at"):
                    now = _iso(self._now())
                    notice["delivered_at"] = now
                    data["focus"] = {"id": notice["delegation_id"], "at": now}
                    self._save(data)
                    return True
            return False

    def _take_notices(self, data: dict) -> list[str]:
        """Deliver pending notices inside a spoken reply (older app versions)."""
        now = _iso(self._now())
        spoken = []
        for notice in data["notices"]:
            if not notice.get("delivered_at"):
                notice["delivered_at"] = now
                spoken.append(notice["speech"])
                data["focus"] = {"id": notice["delegation_id"], "at": now}
        return spoken

    # -- despacho de un turno del Encargado ----------------------------------------
    def _focus(self, data: dict, window: timedelta = FOCUS_WINDOW) -> dict | None:
        focus = data.get("focus") or {}
        at = _parse(focus.get("at"))
        if not at or self._now() - at > window:
            return None
        return next((d for d in data["delegations"] if d["id"] == focus.get("id")), None)

    def _latest_for(self, data: dict, project: Project) -> dict | None:
        return next(
            (d for d in reversed(data["delegations"]) if d["workspace_path"] == project.path),
            None,
        )

    def _status_speech(self, record: dict) -> str:
        name = record["project_name"]
        if record["status"] == WAITING:
            return f"{name} espera tu decisión: {record.get('question')}"
        if record["status"] == FINISHED:
            return f"Lo de {name} terminó. {record.get('summary') or ''}".strip()
        if record["status"] == FAILED:
            return f"Lo de {name} falló. {record.get('summary') or ''}".strip()
        latest = self._latest_child_text(record)
        base = f"{name} sigue trabajando en tu pedido."
        return f"{base} Lo último que dijo: {latest}" if latest else base

    def _latest_child_text(self, record: dict) -> str | None:
        job_id = record.get("last_job_id")
        job = self._messages.get_job(job_id) if job_id else None
        if job is not None:
            commentary = [
                str(a.get("title") or "")
                for a in (getattr(job, "activities", None) or [])
                if a.get("kind") == "commentary" and not a.get("parent_id")
                and str(a.get("title") or "").strip()
            ]
            if commentary:
                return spoken_excerpt(commentary[-1], 200)
        return None

    def handle_turn(self, text: str) -> LocalReply | None:
        """Answer from the board, delegate or forward; None → normal agent turn."""
        directory = self.directory()
        project = directory.match(text)
        with self._lock:
            data = self._synced()
            reply = self._dispatch(data, directory, project, text)
            if reply is not None:
                self._save(data)
            return reply

    def _dispatch(
        self, data: dict, directory: ProjectDirectory, project: Project | None, text: str
    ) -> LocalReply | None:
        board = data["delegations"]
        platform = directory.is_platform(project) or (project is None and mentions_platform(text))
        record = self._latest_for(data, project) if project is not None else None
        if platform and record is None:
            record = next((d for d in reversed(board) if d.get("kind") == "platform"), None)
            if record is not None and project is None and not is_status_question(text):
                record = None  # a new platform request, not news about the last one

        # 1. «¿Cómo va PATSA?» / «¿cómo van los trabajos?» — sin despertar al hijo.
        if is_status_question(text):
            if record is not None:
                data["focus"] = {"id": record["id"], "at": _iso(self._now())}
                self._drop_notices(data, record["id"])
                return LocalReply("status", self._status_speech(record), record["session_id"], record["id"])
            if project is None and board:
                pending = self._take_notices(data)
                return LocalReply("overview", self._overview(data, pending))
            return None

        # 2. Respuesta a la pregunta que acaba de escuchar («el azul»).
        focus = self._focus(data, DECISION_WINDOW)
        if (
            focus is not None
            and focus["status"] == WAITING
            and (project is None or record is focus)
            and not platform
        ):
            return self._forward_locked(data, focus, text)

        # 3. Seguimiento: al MISMO chat hijo.
        if is_follow_up(text) and not (project is not None and record is None):
            target = record or self._decision_target(data) or self._focus(data)
            if target is None and board:
                latest = max(board, key=lambda d: d["updated_at"])
                if self._now() - (_parse(latest["updated_at"]) or self._now()) <= FOCUS_WINDOW:
                    target = latest
            if target is not None:
                if target.get("kind") == "platform" and target.get("clients") and (
                    _CLIENTS.search(normalize(text)) or _AFFIRMATIVE_START.search(" ".join(words(text)))
                ) and not _ENVIRONMENT.search(" ".join(words(text))):
                    return self._fan_out(data, directory, target)
                return self._forward_locked(data, target, text)

        # 3. Pedido nuevo en un proyecto: delegar (o reutilizar el chat abierto).
        if platform:
            target_project = self._platform_project(directory)
            if target_project is not None and len(words(text)) >= 3:
                return self._delegate_locked(data, directory, target_project, text, kind="platform")
            return None
        if project is not None and len(words(text)) >= 3:
            return self._delegate_locked(data, directory, project, text)
        return None

    def _decision_target(self, data: dict) -> dict | None:
        waiting = [d for d in data["delegations"] if d["status"] == WAITING]
        focus = self._focus(data)
        if focus is not None and focus["status"] == WAITING:
            return focus
        return waiting[-1] if len(waiting) == 1 else None

    def _drop_notices(self, data: dict, delegation_id: str) -> None:
        now = _iso(self._now())
        for notice in data["notices"]:
            if notice.get("delegation_id") == delegation_id and not notice.get("delivered_at"):
                notice["delivered_at"] = now

    def _overview(self, data: dict, pending: list[str]) -> str:
        active = [d for d in data["delegations"] if d["status"] in ACTIVE_STATES]
        parts = list(pending)
        if active:
            names = {
                WORKING: [d["project_name"] for d in active if d["status"] == WORKING],
                WAITING: [d["project_name"] for d in active if d["status"] == WAITING],
            }
            if names[WORKING]:
                parts.append("Trabajando: " + ", ".join(names[WORKING]) + ".")
            if names[WAITING]:
                parts.append("Esperan tu decisión: " + ", ".join(names[WAITING]) + ".")
        elif not parts:
            recent = data["delegations"][-1]
            parts.append(
                f"No hay nada en marcha. Lo último fue {recent['project_name']}: "
                f"{STATUS_SPOKEN.get(recent['status'], recent['status'])}."
            )
        return " ".join(parts)

    def _fan_out(self, data: dict, directory: ProjectDirectory, platform_record: dict) -> LocalReply:
        started = []
        for client in platform_record.get("clients") or []:
            project = directory.by_name(client)
            if project is None or directory.is_platform(project):
                continue
            request = CLIENT_UPGRADE_REQUEST.format(
                request=short_request(platform_record["request"], 120),
                summary=platform_record.get("summary") or "",
            )
            self._delegate_locked(data, directory, project, request)
            started.append(project.display)
        platform_record["clients"] = []
        platform_record["updated_at"] = _iso(self._now())
        if not started:
            return LocalReply("clarify", "No encontré esos proyectos en el Bridge. Decime cuáles.")
        return LocalReply(
            "fanout",
            "Listo, se lo pasé a " + ", ".join(started) + ". Te aviso de a uno.",
        )
