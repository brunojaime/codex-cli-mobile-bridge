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
- Los otros roles del modo voz (Vendedora, Tesorero, Ingeniera) delegan igual
  el trabajo largo sobre un proyecto; el tablero guarda el rol dueño y el aviso
  lo dice su voz. Vendedora y Tesorero nunca envían ni cobran sin el sí de Bruno.
- Un seguimiento sin proyecto con varios trabajos posibles se pregunta
  («¿Cuál, PATSA o Polo?») y la frase queda guardada hasta la respuesta.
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
CLEAR_FOCUS_WINDOW = timedelta(minutes=10)
DECISION_WINDOW = timedelta(minutes=15)
CLARIFY_WINDOW = timedelta(minutes=10)
FAILED_RECENT = timedelta(hours=24)
MAX_BOARD = 40
SPOKEN_LIMIT = 320

GENERIC_TOKENS = {
    "nienfos", "web", "app", "apps", "com", "prueba", "sync", "proyecto", "the",
    "de", "la", "el", "los", "las", "y", "mi", "dev", "qa", "prod",
}
PLATFORM_KEYWORDS = {"sdk", "plataforma", "paquete", "paquetes", "fabrica"}
# Nombres de proyecto que también son palabras comunes del castellano hablado:
# «o sea», «que sea», «ya sea» no nombran a SEA. Sólo cuentan con una palabra
# que lo ancle («a SEA», «en SEA», «el proyecto SEA»…) o escritos en mayúsculas.
COMMON_WORD_KEYS = {"sea"}
NAME_ANCHORS = {
    "a", "al", "en", "de", "del", "con", "para", "proyecto", "app", "chat",
    "pasale", "pasaselo", "pasalo", "mandale", "mandaselo", "mandalo", "decile",
}
_REDIRECT = re.compile(
    r"\bno (se lo |lo |la |se la |le )?(mandes|mandaras|pases|pasaras|des|era|es|va|iba)\b"
    r"|\bno era para\b|\bte equivocaste\b|\bentendiste mal\b"
)

DEFAULT_ROLE = "encargado"
ROLE_NAMES = {
    "encargado": "el Encargado",
    "vendedora": "la Vendedora",
    "tesorero": "el Tesorero",
    "ingeniera": "la Ingeniera",
}
ROLE_TO = {
    "encargado": "al Encargado",
    "vendedora": "a la Vendedora",
    "tesorero": "al Tesorero",
    "ingeniera": "a la Ingeniera",
}
ROLE_FROM = {
    "encargado": "del Encargado",
    "vendedora": "de la Vendedora",
    "tesorero": "del Tesorero",
    "ingeniera": "de la Ingeniera",
}
ROLE_TITLES = {"vendedora": "Vendedora · ", "tesorero": "Tesorero · ", "ingeniera": "Ingeniera · "}

CHILD_BRIEF = (
    "Encargo de Bruno, dictado por voz {role_to} de Nienfos, que te lo "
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

NO_THIRD_PARTIES = (
    "Nunca envíes nada a terceros (clientes, prospectos, WhatsApp, Instagram, "
    "correo ni redes){money} sin el sí explícito de Bruno: dejalo preparado "
    "como borrador y pedilo con una línea «" + DECISION_MARKER + " ...»."
)

ROLE_EXTRA = {
    "vendedora": (
        "- Es un encargo de la Vendedora (ventas y clientes, sin tocar código "
        "salvo que el pedido lo diga). " + NO_THIRD_PARTIES.format(money="") + "\n"
    ),
    "tesorero": (
        "- Es un encargo del Tesorero (la plata). " + NO_THIRD_PARTIES.format(
            money=", ni cobres, factures con CAE en producción o muevas plata real"
        ) + "\n"
    ),
}

FOLLOW_UP_BRIEF = (
    "Bruno responde por voz, a través {role_from}, en este mismo encargo. "
    "Mismas reglas: producción y QA de clientes sólo con su OK explícito; "
    "«" + DECISION_MARKER + "» si necesitás otra decisión y «" + SPOKEN_MARKER
    + "» al terminar.\n{extra}Bruno dice: {message}"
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
SUMMARY_TIMEOUT_SECONDS = 45.0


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

    @staticmethod
    def _named(text: str, tokens: list[str], key: tuple[str, ...], i: int) -> bool:
        """«o sea» is not SEA: common words need an anchor or capitals."""
        if len(key) != 1 or key[0] not in COMMON_WORD_KEYS:
            return True
        if re.search(rf"\b{re.escape(key[0].upper())}\b", text or ""):
            return True
        return i > 0 and tokens[i - 1] in NAME_ANCHORS

    def _hits(self, text: str) -> list[tuple[int, Project]]:
        tokens = words(text)
        hits: list[tuple[int, Project]] = []
        for key, project in self._keys:
            size = len(key)
            for i in range(len(tokens) - size + 1):
                if tuple(tokens[i:i + size]) == key and self._named(text, tokens, key, i):
                    hits.append((i, project))
        return hits

    def match_all(self, text: str) -> list[Project]:
        """Every project named, in the order they were said."""
        out: list[Project] = []
        for _, project in sorted(self._hits(text), key=lambda h: h[0]):
            if project not in out:
                out.append(project)
        return out

    def match(self, text: str) -> Project | None:
        tokens = words(text)
        if not tokens:
            return None
        hits = self._hits(text)
        if hits:
            return hits[0][1]  # keys are sorted longest first
        # Whisper variants: «Patza», «Pehuén»… only for long single words.
        singles = {
            key[0]: project for key, project in self._keys
            if len(key) == 1 and len(key[0]) >= 5 and key[0] not in COMMON_WORD_KEYS
        }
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
_NEW_CHAT = re.compile(
    r"\b(en un chat nuevo|un chat nuevo|chat nuevo|nuevo chat|en otro chat|otro chat|"
    r"de cero|desde cero|por separado|aparte(?! de\b)|empeza de nuevo|arranca de nuevo)\b"
)
_OVERVIEW = re.compile(
    r"\b(que (quedo|queda|hay|tenemos|tenes) (pendiente|pendientes|abierto|en curso)|"
    r"que (quedo|queda) por (hacer|decidir)|que (hay|quedo|queda) pendientes|"
    r"como (van|vienen|andan) (las cosas|los trabajos|los encargos|todos)|"
    r"como (va|viene|anda) todo|como venimos|que novedades hay|"
    r"en que (andan|estan) (todos|los chats|los trabajos))\b"
)
_OVERVIEW_EXACT = {"que hay", "que hay de nuevo", "que hay che", "novedades", "que novedades"}
_QUESTION_START = re.compile(
    r"^(que|cuanto|cuantos|cuantas|cual|cuales|como|quien|quienes|donde|cuando|"
    r"por que|hay|tenemos|tenes|sabes|me decis|decime si)\b"
)
_ORDINALS = {
    "primero": 0, "primera": 0, "uno": 0, "segundo": 1, "segunda": 1, "dos": 1,
    "tercero": 2, "tercera": 2, "tres": 2,
}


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


def wants_new_chat(text: str) -> bool:
    """«en un chat nuevo», «aparte», «de cero»: never reuse the open chat."""
    return bool(_NEW_CHAT.search(" ".join(words(text))))


def is_overview_question(text: str) -> bool:
    """«¿Qué quedó pendiente?», «¿qué hay?», «¿cómo van las cosas?»."""
    n = " ".join(words(text))
    n = re.sub(r"^(che|bueno|y|ey|hola|a ver)\s+", "", n)
    return n in _OVERVIEW_EXACT or bool(_OVERVIEW.search(n))


def is_question(text: str) -> bool:
    """A short question for a role's own chat, not work to delegate."""
    if "?" in (text or "") or "¿" in (text or ""):
        return True
    return bool(_QUESTION_START.search(" ".join(words(text))))


def spoken_list(names: list[str], joiner: str = "o") -> str:
    names = [n for n in names if n]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + f" {joiner} " + names[-1]


def delegation_meta_for_session(state_path: str | None, session_id: str | None) -> dict | None:
    """Role and kind of the delegated job behind a child chat (for the push)."""
    if not state_path or not session_id:
        return None
    try:
        data = json.loads(Path(state_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for record in reversed(data.get("delegations") or []):
        if record.get("session_id") == session_id:
            return {
                "delegation_id": record.get("id"),
                "role_id": record.get("role") or DEFAULT_ROLE,
                "project_name": record.get("project_name"),
            }
    return None


@dataclass(slots=True)
class LocalReply:
    """An answer the Encargado gives without running an agent."""

    action: str  # delegated | forwarded | status | overview | clarify | fanout | ask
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


_COUNT_WORDS = {2: "dos", 3: "tres", 4: "cuatro", 5: "cinco"}


def _grouped(records: list[dict]) -> list[str]:
    """«PATSA y PATSA» → «dos en PATSA»."""
    counts: dict[str, int] = {}
    for d in records:
        counts[d["project_name"]] = counts.get(d["project_name"], 0) + 1
    return [
        name if n == 1 else f"{_COUNT_WORDS.get(n, str(n))} en {name}"
        for name, n in counts.items()
    ]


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
        # Resúmenes del modelo (Sonnet) por id de mensaje: se calculan fuera
        # del candado para no frenar los turnos de voz mientras el modelo piensa.
        self._summary_cache: dict[str, str] = {}
        self._summary_requests: list[tuple[str, dict, str]] | None = None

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
            "role": d.get("role") or DEFAULT_ROLE,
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
    def delegate(
        self,
        project_name: str,
        request: str,
        *,
        kind: str | None = None,
        role: str | None = None,
        fresh: bool | None = None,
    ) -> LocalReply:
        directory = self.directory()
        project = directory.by_name(project_name)
        if project is None:
            raise ValueError(f"No encuentro el proyecto «{project_name}».")
        with self._lock:
            data = self._synced()
            reply = self._delegate_locked(
                data, directory, project, request, kind=kind, role=role,
                fresh=wants_new_chat(request) if fresh is None else fresh,
            )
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
        role: str | None = None,
        fresh: bool = False,
    ) -> LocalReply:
        kind = kind or ("platform" if directory.is_platform(project) else "project")
        role = role or ("ingeniera" if kind == "platform" else DEFAULT_ROLE)
        existing = None if fresh else self._reusable(data, project.path, role)
        if existing is not None:
            return self._forward_locked(
                data, existing, request, new_request=True
            )
        title_role = "ingeniera" if kind == "platform" else role
        session = self._messages.create_session(
            title=CHILD_TITLE_PREFIX
            + ROLE_TITLES.get(title_role, "")
            + short_request(request),
            workspace_path=project.path,
        )
        extra = (PLATFORM_EXTRA if kind == "platform" else "") + ROLE_EXTRA.get(role, "")
        execution = CHILD_BRIEF.format(
            role_to=ROLE_TO.get(role, ROLE_TO[DEFAULT_ROLE]),
            project=project.display,
            request=request,
            extra=extra,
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
            "role": role,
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
            gist = short_request(" ".join(request.split()), 70).rstrip(".…")
            speech = (
                f"Listo, abrí un chat nuevo en {project.display} con esto: {gist}. Te aviso cuando termine."
                if fresh
                else f"Listo, se lo pasé al chat de {project.display} con esto: {gist}. Te aviso cuando termine."
            )
        return LocalReply("delegated", speech, session.id, record["id"])

    def _reusable(self, data: dict, workspace_path: str, role: str = DEFAULT_ROLE) -> dict | None:
        """The open chat of the same role in this project (each role keeps its rules)."""
        now = self._now()
        for record in reversed(data["delegations"]):
            if record["workspace_path"] != workspace_path:
                continue
            if (record.get("role") or DEFAULT_ROLE) != role:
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
        role = record.get("role") or DEFAULT_ROLE
        execution = FOLLOW_UP_BRIEF.format(
            role_from=ROLE_FROM.get(role, ROLE_FROM[DEFAULT_ROLE]),
            extra=ROLE_EXTRA.get(role, ""),
            message=message,
        )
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
        data.pop("clarify", None)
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
        """Poll child chats; returns the notices created now.

        The spoken summary of a finished job comes from the summary model,
        which can take several seconds: it runs between two short locked
        passes so voice turns and notices never wait for it.
        """
        if self._quick_model is not None:
            with self._lock:
                self._summary_requests = []
                try:
                    self._refresh(json.loads(json.dumps(self._load())))
                finally:
                    requests, self._summary_requests = self._summary_requests, None
            for message_id, record, content in requests:
                if message_id not in self._summary_cache:
                    self._summary_cache[message_id] = self._model_summary(record, content)
        with self._lock:
            data = self._load()
            created = self._refresh(data)
            if created or data.get("_dirty"):
                self._save(data)
            if len(self._summary_cache) > 50:
                self._summary_cache.clear()
            return created

    def _needs_model_summary(self, content: str, status: str) -> bool:
        return (
            self._quick_model is not None
            and status == "completed"
            and bool(content.strip())
            and not marker_line(content, DECISION_MARKER)
            and not marker_line(content, SPOKEN_MARKER)
        )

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
            content = str(getattr(message, "content", "") or "")
            if (
                self._needs_model_summary(content, status)
                and message.id not in self._summary_cache
            ):
                # Settled by refresh() once the summary is ready (≤ 10 s).
                if self._summary_requests is not None:
                    self._summary_requests.append((message.id, dict(record), content))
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
            record["summary"] = self._spoken_summary(record, content, message.id)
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
            "role_id": record.get("role") or DEFAULT_ROLE,
            "kind": kind,
            "speech": speech,
            "created_at": now,
            "delivered_at": None,
        }
        data["notices"].append(notice)
        return notice

    def _spoken_summary(self, record: dict, content: str, message_id: str | None = None) -> str:
        marked = marker_line(content, SPOKEN_MARKER)
        if marked:
            return spoken_excerpt(marked)
        cached = self._summary_cache.get(message_id) if message_id else None
        if cached:
            return cached
        return spoken_excerpt(content) or "Quedó listo."

    def _model_summary(self, record: dict, content: str) -> str:
        try:
            text = self._quick_model(
                SUMMARY_SYSTEM.format(project=record["project_name"]),
                content[-6000:],
                SUMMARY_TIMEOUT_SECONDS,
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

    # -- despacho de un turno del Encargado ----------------------------------------
    def _focus(self, data: dict, window: timedelta = FOCUS_WINDOW) -> dict | None:
        focus = data.get("focus") or {}
        at = _parse(focus.get("at"))
        if not at or self._now() - at > window:
            return None
        return next((d for d in data["delegations"] if d["id"] == focus.get("id")), None)

    def _latest_for(
        self, data: dict, project: Project, mine: Callable[[dict], bool] = lambda d: True
    ) -> dict | None:
        return next(
            (
                d for d in reversed(data["delegations"])
                if d["workspace_path"] == project.path and mine(d)
            ),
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

    def handle_turn(self, text: str, *, role: str | None = None) -> LocalReply | None:
        """Answer from the board, delegate or forward; None → normal agent turn."""
        role = role or DEFAULT_ROLE
        directory = self.directory()
        project = directory.match(text)
        with self._lock:
            data = self._synced()
            reply = self._dispatch(data, directory, project, text, role)
            if reply is not None or data.get("_dirty"):
                self._save(data)
            return reply

    def focus_role(self, window: timedelta = CLEAR_FOCUS_WINDOW) -> tuple[str, datetime] | None:
        """Role owning the job Bruno just heard about, to keep talking with it."""
        with self._lock:
            data = self._load()
            focus = data.get("focus") or {}
            at = _parse(focus.get("at"))
            if not at or self._now() - at > window:
                return None
            record = next(
                (d for d in data["delegations"] if d["id"] == focus.get("id")), None
            )
            if record is None:
                return None
            return record.get("role") or DEFAULT_ROLE, at

    def _dispatch(
        self,
        data: dict,
        directory: ProjectDirectory,
        project: Project | None,
        text: str,
        role: str = DEFAULT_ROLE,
    ) -> LocalReply | None:
        board = data["delegations"]
        is_encargado = role == DEFAULT_ROLE
        mine = (lambda d: True) if is_encargado else (
            lambda d: (d.get("role") or DEFAULT_ROLE) == role
        )
        platform = directory.is_platform(project) or (project is None and mentions_platform(text))
        # «¿Cómo va PATSA?» mira cualquier trabajo; los pedidos de un rol, sólo los suyos.
        any_record = self._latest_for(data, project) if project is not None else None
        record = self._latest_for(data, project, mine) if project is not None else None
        if platform and record is None:
            record = next((d for d in reversed(board) if d.get("kind") == "platform"), None)
            if record is not None and project is None and not is_status_question(text):
                record = None  # a new platform request, not news about the last one

        # 0. Respuesta a «¿Cuál, A o B?»: la frase guardada va al elegido.
        pending = self._pending_clarify(data)
        if pending is not None:
            chosen = self._choose(data, directory, pending, text, project)
            if chosen is not None:
                data.pop("clarify", None)
                return self._follow_up(data, directory, chosen, pending["text"])
            data.pop("clarify", None)
            data["_dirty"] = True

        # 0b. «No se lo mandes a SEA, mandáselo a LEIF»: el pedido completo va al bueno.
        if is_encargado:
            redirected = self._redirect(data, directory, text)
            if redirected is not None:
                return redirected

        # 1. «¿Qué quedó pendiente?» — resumen de todos los trabajos, sin despertar chats.
        if project is None and not platform and is_overview_question(text):
            return LocalReply("overview", self._overview(data))

        # 1b. «¿Cómo va PATSA?» / «¿cómo van los trabajos?» — sin despertar al hijo.
        if is_status_question(text):
            asked = record or any_record
            if asked is not None:
                data["focus"] = {"id": asked["id"], "at": _iso(self._now())}
                self._drop_notices(data, asked["id"])
                return LocalReply("status", self._status_speech(asked), asked["session_id"], asked["id"])
            if project is None and board:
                return LocalReply("overview", self._overview(data))
            return None

        fresh = wants_new_chat(text)
        # Chat nuevo pedido explícitamente: no se reutiliza ni se toma como seguimiento.
        if fresh and project is not None and len(words(text)) >= 3:
            if platform:
                target_project = self._platform_project(directory) or project
                return self._delegate_locked(
                    data, directory, target_project, text, kind="platform",
                    role=role if role == "ingeniera" else None, fresh=True,
                )
            return self._delegate_locked(
                data, directory, project, text,
                role=None if is_encargado else role, fresh=True,
            )

        # 2. Respuesta a la pregunta que acaba de escuchar («el azul»).
        focus = self._focus(data, DECISION_WINDOW)
        if (
            focus is not None
            and focus["status"] == WAITING
            and mine(focus)
            and (project is None or record is focus)
            and not platform
        ):
            if project is None:
                ambiguous = self._ambiguous(data, mine, text, decision=True)
                if ambiguous is not None:
                    return ambiguous
            return self._forward_locked(data, focus, text)

        # 3. Seguimiento: al MISMO chat hijo.
        if is_follow_up(text) and not (project is not None and record is None):
            if record is not None:
                return self._follow_up(data, directory, record, text)
            ambiguous = self._ambiguous(data, mine, text)
            if ambiguous is not None:
                return ambiguous
            target = self._decision_target(data, mine) or self._focus(data)
            if target is not None and not mine(target):
                target = None
            if target is None:
                owned = [d for d in board if mine(d)]
                if owned:
                    latest = max(owned, key=lambda d: d["updated_at"])
                    if self._now() - (_parse(latest["updated_at"]) or self._now()) <= FOCUS_WINDOW:
                        target = latest
            if target is not None:
                return self._follow_up(data, directory, target, text)

        # 4. Pedido nuevo en un proyecto: delegar (o reutilizar el chat abierto).
        if not is_encargado:
            # Los otros roles delegan sólo trabajo sobre un proyecto; las
            # preguntas y la charla siguen en su propio chat.
            if is_question(text) or len(words(text)) < 4:
                return None
            if platform:
                if role != "ingeniera":
                    return None
                target_project = self._platform_project(directory)
                if target_project is None:
                    return None
                return self._delegate_locked(
                    data, directory, target_project, text, kind="platform", role=role
                )
            if project is not None:
                return self._delegate_locked(data, directory, project, text, role=role)
            return None
        if platform:
            target_project = self._platform_project(directory)
            if target_project is not None and len(words(text)) >= 3:
                return self._delegate_locked(data, directory, target_project, text, kind="platform")
            return None
        if project is not None and len(words(text)) >= 3:
            return self._delegate_locked(data, directory, project, text)
        return None

    def _redirect(
        self, data: dict, directory: ProjectDirectory, text: str
    ) -> LocalReply | None:
        """Bruno corrige a dónde fue el último pedido: lo reenvía entero."""
        if not _REDIRECT.search(" ".join(words(text))):
            return None
        named = directory.match_all(text)
        if len(named) < 2:
            return None
        now = self._now()
        recent = [
            d for d in data["delegations"]
            if (d.get("role") or DEFAULT_ROLE) == DEFAULT_ROLE
            and now - (_parse(d.get("created_at") or d["updated_at"]) or now) <= FOCUS_WINDOW
        ]
        if not recent:
            return None
        wrong = recent[-1]
        if wrong["workspace_path"] not in {p.path for p in named}:
            return None
        target = next((p for p in named if p.path != wrong["workspace_path"]), None)
        if target is None or directory.is_platform(target):
            return None
        if wrong["status"] == WORKING and wrong.get("last_job_id"):
            job = self._messages.get_job(wrong["last_job_id"])
            if job is not None and _status(job.status) in {"pending", "running"}:
                try:
                    self._messages.steer_job(
                        wrong["last_job_id"],
                        f"Bruno aclara: este pedido no era para este proyecto sino para "
                        f"{target.display}. No cambies nada acá; si ya tocaste algo, "
                        "dejalo como estaba y cerrá.",
                    )
                except Exception:
                    pass
        request = f"{wrong['request']}\n\n(Aclaración de Bruno: «{text.strip()}»)"
        reply = self._delegate_locked(data, directory, target, request)
        return LocalReply(
            "delegated",
            f"Perdón, lo había mandado a {wrong['project_name']}. "
            f"Le pasé el pedido completo a {target.display}. Te aviso cuando termine.",
            reply.session_id,
            reply.delegation_id,
        )

    def _follow_up(
        self, data: dict, directory: ProjectDirectory, target: dict, text: str
    ) -> LocalReply:
        if target.get("kind") == "platform" and target.get("clients") and (
            _CLIENTS.search(normalize(text)) or _AFFIRMATIVE_START.search(" ".join(words(text)))
        ) and not _ENVIRONMENT.search(" ".join(words(text))):
            return self._fan_out(data, directory, target)
        return self._forward_locked(data, target, text)

    # -- ambigüedad -------------------------------------------------------------
    def _candidates(self, data: dict, mine: Callable[[dict], bool]) -> list[dict]:
        now = self._now()
        recent = [
            d for d in data["delegations"]
            if mine(d)
            and (
                d["status"] in ACTIVE_STATES
                or now - (_parse(d["updated_at"]) or now) <= FOCUS_WINDOW
            )
        ]
        # One entry per project (the latest), most recent first.
        seen: set[str] = set()
        out: list[dict] = []
        for d in sorted(recent, key=lambda d: d["updated_at"], reverse=True):
            if d["workspace_path"] in seen:
                continue
            seen.add(d["workspace_path"])
            out.append(d)
        return out

    def _ambiguous(
        self, data: dict, mine: Callable[[dict], bool], text: str, *, decision: bool = False
    ) -> LocalReply | None:
        """«Pasalo a QA» with several possible jobs and no clear focus: ask which."""
        candidates = self._candidates(data, mine)
        waiting = [d for d in candidates if d["status"] == WAITING]
        if len(waiting) >= 2:
            options = waiting
        elif decision:
            return None
        elif len(candidates) >= 2 and self._focus(data, CLEAR_FOCUS_WINDOW) is None:
            options = candidates
        else:
            return None
        options = options[:3]
        data["clarify"] = {
            "text": text,
            "options": [d["id"] for d in options],
            "at": _iso(self._now()),
        }
        names = spoken_list([d["project_name"] for d in options])
        return LocalReply("ask", f"¿Cuál, {names}?")

    def _pending_clarify(self, data: dict) -> dict | None:
        pending = data.get("clarify")
        if not pending:
            return None
        at = _parse(pending.get("at"))
        if not at or self._now() - at > CLARIFY_WINDOW:
            data.pop("clarify", None)
            data["_dirty"] = True
            return None
        return pending

    def _choose(
        self,
        data: dict,
        directory: ProjectDirectory,
        pending: dict,
        text: str,
        project: Project | None,
    ) -> dict | None:
        by_id = {d["id"]: d for d in data["delegations"]}
        options = [by_id[i] for i in pending.get("options", []) if i in by_id]
        if not options:
            return None
        if project is not None:
            for d in options:
                if d["workspace_path"] == project.path:
                    return d
        tokens = words(text)
        if len(tokens) > 6:
            return None  # a new sentence, not the answer to «¿cuál?»
        token_set = set(tokens)
        for d in options:
            spoken = {t for t in words(d["project_name"]) if t not in GENERIC_TOKENS}
            if spoken and spoken <= token_set:
                return d
        for token in tokens:
            if token in _ORDINALS and _ORDINALS[token] < len(options):
                return options[_ORDINALS[token]]
        if token_set & {"ultimo", "ultima"}:
            return options[-1]
        return None

    def _decision_target(
        self, data: dict, mine: Callable[[dict], bool] = lambda d: True
    ) -> dict | None:
        waiting = [d for d in data["delegations"] if d["status"] == WAITING and mine(d)]
        focus = self._focus(data)
        if focus is not None and focus["status"] == WAITING and mine(focus):
            return focus
        return waiting[-1] if len(waiting) == 1 else None

    def _drop_notices(self, data: dict, delegation_id: str) -> None:
        now = _iso(self._now())
        for notice in data["notices"]:
            if notice.get("delegation_id") == delegation_id and not notice.get("delivered_at"):
                notice["delivered_at"] = now

    def _overview(self, data: dict) -> str:
        """Short spoken list of every job of every role: decisions first."""
        board = data["delegations"]
        now = self._now()
        unheard = {
            n["delegation_id"]: n
            for n in data["notices"]
            if not n.get("delivered_at")
        }
        latest = list(reversed(board))
        waiting = [d for d in latest if d["status"] == WAITING]
        finished = [d for d in latest if d["status"] == FINISHED and d["id"] in unheard]
        working = [d for d in latest if d["status"] == WORKING]
        failed = [
            d for d in latest
            if d["status"] == FAILED
            and (d["id"] in unheard or now - (_parse(d["updated_at"]) or now) <= FAILED_RECENT)
        ]
        parts: list[str] = []
        if waiting:
            if len(waiting) == 1:
                d = waiting[0]
                parts.append(f"{d['project_name']} espera tu decisión: {short_request(d.get('question') or '', 120).rstrip('.…')}")
            else:
                parts.append(
                    "Esperan tu decisión: "
                    + "; ".join(
                        f"{d['project_name']}, {short_request(d.get('question') or '', 80).rstrip('.…')}"
                        for d in waiting[:4]
                    )
                    + "."
                )
        if finished:
            parts.append(
                "Terminaron y no lo escuchaste: "
                + "; ".join(
                    f"{d['project_name']}, {short_request(d.get('summary') or 'quedó listo', 90).rstrip('.…')}"
                    for d in finished[:4]
                )
                + "."
            )
        if working:
            parts.append("En curso: " + spoken_list(_grouped(working)[:5], "y") + ".")
        if failed:
            parts.append("Fallaron: " + spoken_list(_grouped(failed)[:3], "y") + ".")
        # Lo dicho en el resumen ya no se repite como aviso.
        stamp = _iso(now)
        told = {d["id"] for d in waiting + finished + failed}
        for notice in data["notices"]:
            if notice.get("delegation_id") in told and not notice.get("delivered_at"):
                notice["delivered_at"] = stamp
        if not parts:
            if board:
                recent = board[-1]
                return (
                    "No hay nada pendiente. Lo último fue "
                    f"{recent['project_name']}: {STATUS_SPOKEN.get(recent['status'], recent['status'])}."
                )
            return "No hay nada pendiente ni en curso."
        return " ".join(p.strip() for p in parts)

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
