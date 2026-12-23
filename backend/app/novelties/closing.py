"""Lo que ya está hecho deja de figurar como pendiente. Un control sin modelo: cruza cada compromiso abierto y cada decisión que
espera a Bruno con hechos que se pueden comprobar, y dice con qué prueba.

- «exacta»: la fuente dice eso mismo de esa misma cosa (el cobro de ese importe y esa cuota; esa app creada en la tienda; el correo
  auténtico de esa revisión; un cambio publicado que nombra al compromiso). Es la única que cierra sola.
- «parece»: hay un hecho que coincide, pero hay que interpretarlo (el título de un cambio, un grupo, un repo). Se propone.
- «sigue»: la fuente dice que todavía falta. Le gana a cualquier parecido y no se propone nada.

Una fuente que no se pudo leer no prueba nada: se informa. Sólo lee; git se mira sin tocar el repo. Guía: docs/asistente.md.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from backend.app.application.services.role_connectors import BadQuery, ConnectorError, parse_at
from backend.app.novelties.adapters import _APPROVED, _HALF, _REJECTED, _SENDERS, decision_title
from backend.app.novelties.dates import ART
from backend.app.novelties.memory import GENERIC, words
from backend.app.novelties.model import clean, iso, plain, uid

EXACT, SEEMS, STILL = "exacta", "parece", "sigue"
# Reglas que pueden cerrar solas. La bandeja rechaza una «exacta» de cualquier otra.
EXACT_RULES = frozenset(("cobro", "tienda", "correo", "marca"))
RULES = EXACT_RULES | {"cambios", "grupo", "repo"}
DEFAULTS = {"activo": False, "hora": 7}
MIN_SCORE, MIN_WORDS = 0.6, 2


@dataclass(slots=True)
class Target:
    """Un pendiente: un compromiso abierto o una decisión que espera a Bruno."""

    id: str
    text: str
    since: datetime
    kind: str = "compromiso"
    mine: bool = True
    person: str = ""
    origin: str = ""
    due: str | None = None
    title: str = ""
    projects: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Proof:
    rule: str
    level: str
    text: str
    mark: str  # Identifica la prueba: la misma no se propone dos veces.


# -- palabras ----------------------------------------------------------------------------------------------------------------
# El verbo dice qué hay que hacer, no de qué se trata: «agregar» está en la mitad de los cambios.
_VERBS = frozenset("agregar agregarlo revisar armar hacer enviar mandar pasar confirmar crear seguir compartir intentar habilitar aplicar corregir volver cargar "
                   "registrar averiguar cerrar poner dejar existe seccion cada caso como sobre desde hasta segun cuando donde".split())
_HAND_OVER = re.compile(r"^\W*(?:\w+ y )?(?:enviar|mandar|pasar|compartir|avisar|decir|presentar|mostrar|llamar|contestar|responder)")
_QUOTED = re.compile(r"[«“\"]([^»”\"]{2,60})[»”\"]")
_AND = re.compile(r"\b(?:y|e|o|u|ademas|tambien)\b|[;,+]")
_NEGATED = re.compile(r"\b(?:no|sin|nunca|tampoco|todavia)\b")


def akin(a: str, b: str) -> bool:
    """La misma palabra con otra terminación: «sumen» y «suman», «presupuesto» y «presupuestado»; no «hora» y «horario»."""
    if a == b:
        return True
    same = len(os.path.commonprefix((a, b)))
    short, long = sorted((len(a), len(b)))
    return (same >= 4 or (same == 3 and long <= 5)) and short - same <= 2 and long - same <= max(2, same * 0.6)


def matter(text: str, drop: frozenset[str] = frozenset()) -> frozenset[str]:
    return frozenset(w for w in words(text) - _VERBS - drop if not w.isdigit())


def score(target: frozenset[str], other: frozenset[str]) -> tuple[int, float]:
    hits = sum(1 for w in target if any(akin(w, o) for o in other))
    return hits, hits / len(target) if target else 0.0


def several(text: str) -> bool:
    """Pide más de una cosa, o da a elegir. Probar una no prueba las demás: nunca se cierra solo."""
    return sum(1 for part in _AND.split(plain(_QUOTED.sub(" cosa ", text))) if matter(part) or "cosa" in part) > 1


def asked(question: str) -> str:
    """De una decisión, sólo la pregunta: lo que sigue explica para qué."""
    found = re.search(r"¿(.+?)\?", question or "", re.S)
    return found[1] if found else question or ""


# -- plata -------------------------------------------------------------------------------------------------------------------
_PAY = re.compile(r"\b(?:pag\w+|abon\w+|deposit\w+|transferi\w+)\b")
_AMOUNT = re.compile(r"(?P<a>usd|u\$s|us\$|ars|\$)\s*(?P<n>\d[\d.]*(?:,\d{1,2})?)|(?P<n2>\d[\d.]*(?:,\d{1,2})?)\s*(?P<b>dolares|usd|pesos|ars)\b", re.I)
_DAY = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")


def amount(text: str) -> tuple[str, int] | None:
    """Moneda y centavos. ``None`` si no hay un importe, o hay más de uno."""
    found = {(("USD" if (m["a"] or m["b"]).lower() in ("usd", "u$s", "us$", "dolares") else "ARS"), _cents(m["n"] or m["n2"]))
             for m in _AMOUNT.finditer(plain(text))}
    return next(iter(found)) if len(found) == 1 else None


def _cents(number: str) -> int:
    whole, _, cents = number.rstrip(".").partition(",")
    return int(whole.replace(".", "")) * 100 + int((cents or "0").ljust(2, "0"))


def day_of(target: Target) -> date | None:
    """Para cuándo era: la fecha anotada o la que dice el texto."""
    if target.due:
        return date.fromisoformat(target.due)
    found = _DAY.search(target.text)
    if not found:
        return None
    base = target.since.astimezone(ART).date()
    try:
        if found[3]:
            return date(int(found[3]) + (2000 if len(found[3]) == 2 else 0), int(found[2]), int(found[1]))
        return min((date(y, int(found[2]), int(found[1])) for y in (base.year - 1, base.year, base.year + 1)), key=lambda d: abs((d - base).days))
    except ValueError:
        return None


def _client(target: Target, name: str) -> bool:
    ours = set(target.person.split()) - GENERIC
    return bool(ours) and bool(ours & (words(name) - GENERIC))


def by_payment(target: Target, facts: "Facts", rivals: list[Target]) -> Proof | None:
    if target.kind != "compromiso" or target.mine or not _PAY.search(plain(target.text)):
        return None
    money = amount(target.text)
    if money is None:
        return None
    day = day_of(target)
    schedule = facts.read("gestion", dias="120", atras="180")
    if schedule is None:
        return None
    rows = [r for r in [*schedule["vencidos"], *schedule["por_vencer"], *(schedule.get("previstos_pasados_sin_emitir") or [])]
            if _client(target, r["cliente"]) and amount(r["importe"]) == money]
    owed = [r for r in rows if day is None or abs((date.fromisoformat(r["vence"][:10]) - day).days) <= 7]
    if owed:
        r = owed[0]
        return Proof("cobro", STILL, f"Gestión lo tiene sin pagar: {r['importe']}, vence {_dm(r['vence'])}", f"debe:{r['vence']}")
    moves = facts.read("gestion", ver="movimientos", cliente=_name(target))
    if moves is None or not _client(target, moves["cliente"]):
        return None
    paid = [m for m in moves["movimientos"] if m["tipo"] == "cobro" and amount(m["importe"]) == money and (parse_at(m["hora"]) or target.since) >= target.since - timedelta(days=1)]
    if not paid:
        return None
    undone = any(m["tipo"] in ("devolución", "anulación") for m in moves["movimientos"])
    # Dos cuotas iguales: cada cobro paga una sola, la de fecha más cercana.
    mine = [m for m in paid if day and abs((_local(m["hora"]) - day).days) <= 15
            and not any(amount(r.text) == money and _client(r, moves["cliente"]) and (day_of(r) is None or abs((_local(m["hora"]) - day_of(r)).days) <= abs((_local(m["hora"]) - day).days))
                        for r in rivals if r.id != target.id)]
    sure = len(mine) == 1 and not undone and not several(target.text)
    best = (mine or paid)[0]
    return Proof("cobro", EXACT if sure else SEEMS, f"Gestión registra un cobro de {best['importe']} de {clean(moves['cliente'], 40)} {_dm(best['hora'])}"
                 + (" y ya no figura como deuda" if sure else ""), f"cobro:{best['hora']}:{best['importe']}")


def _name(target: Target) -> str:
    return " ".join(w for w in target.person.split() if w not in GENERIC)


def _local(at: str) -> date:
    return parse_at(at).astimezone(ART).date()


def _dm(at: str) -> str:
    day = date.fromisoformat(at[:10])
    return f"el {day.day}/{day.month}"


# -- tiendas y revisiones ------------------------------------------------------------------------------------------------------
_CREATE, _PUBLISH = re.compile(r"\b(?:crear|creo|creas|crees|crea|cree)\b"), re.compile(r"\b(?:public\w+|liber\w+|lanz\w+)\b")
_REVIEW, _SEND = re.compile(r"\brevision\b"), re.compile(r"\b(?:mand\w+|envi\w+|tramit\w+|ped\w+|pid\w+)\b")
_APPROVE = re.compile(r"\b(?:aprob\w+|aprueb\w+)\b")
_STORES = (("google", re.compile(r"\b(?:play|google)\b")), ("apple", re.compile(r"\b(?:apple|app store|testflight)\b")))
_SENT = re.compile(r"se envio correctamente|(?:esta )?pendiente de revision|submitted (?:successfully|for review)|waiting for review")
_VERSION = re.compile(r"\b\d+\.\d+(?:\.\d+)?\b")


def by_store(target: Target, facts: "Facts") -> Proof | None:
    text, names = plain(target.text), _QUOTED.findall(target.text)
    stores = [s for s, pattern in _STORES if pattern.search(text)]
    if len(names) != 1 or len(stores) != 1 or not (_CREATE.search(text) or _PUBLISH.search(text)) or _NEGATED.search(text):
        return None
    name, store = names[0], stores[0]
    want = words(name) - {"nienfos"}
    # Se pide esa sola: el cupo de Google es chico.
    data = facts.read("tiendas", tienda=store, app=max(want, key=len)) if want else None
    if data is None:
        # A una app que no existe, Google contesta «no encontrada»; a ésta contesta que falta permiso. Es un indicio, no una prueba.
        if store == "google" and _CREATE.search(text) and facts.denied(facts.key("tiendas", tienda=store, app=max(want, key=len))):
            return Proof("tienda", SEEMS, f"Google Play ya conoce «{clean(name, 40)}», pero nuestra cuenta de lectura no tiene permiso para verla", f"existe:{plain(name)}")
        return None
    for app in data.get(store) or []:
        # En Google la app se llama como su paquete: com.nienfos.<nombre>.
        if words(app["app"] if store == "apple" else app["id"].rsplit(".", 1)[-1]) - {"nienfos"} != want:
            continue
        label = f"{'Google Play' if store == 'google' else 'App Store'}: «{clean(name, 40)}»"
        if _CREATE.search(text) and not _PUBLISH.search(text):
            if store == "google" and app.get("lanzamientos") is None:
                return Proof("tienda", STILL, f"{label} todavía no existe", "sin-crear")
            return Proof("tienda", SEEMS if several(target.text) else EXACT, f"{label} ya está creada", f"creada:{app['id']}")
        version = _VERSION.search(text)
        live = [v for v in (app.get("versiones") if store == "apple" else app.get("lanzamientos")) or []
                if v["estado"] == "publicada" and (store == "apple" or v["canal"] == "producción") and (not version or version[0] == str(v["version"]))]
        if not live:
            return Proof("tienda", STILL, f"{label} no tiene esa versión publicada", "sin-publicar")
        # Sin número de versión no se sabe si es la que se prometió.
        return Proof("tienda", EXACT if version and not several(target.text) else SEEMS, f"{label} {live[0]['version']} está publicada", f"publicada:{app['id']}:{live[0]['version']}")
    return None


def by_mail(target: Target, facts: "Facts") -> Proof | None:
    """«Mandar X a revisión» o «que aprueben X»: lo dice un correo auténtico de quien revisa, que nombra a X."""
    text, names = plain(target.text), _QUOTED.findall(target.text)
    if len(names) != 1 or not (_REVIEW.search(text) or _APPROVE.search(text)) or _NEGATED.search(text):
        return None
    provider = [n for word, n in (("meta", "Meta"), ("facebook", "Meta"), ("apple", "Apple"), ("app store", "Apple"), ("google", "Google"), ("play", "Google"),
                                  ("mercado libre", "Mercado Pago o Mercado Libre")) if re.search(rf"\b{word}\b", text)]
    data = facts.read("correo", buscar=names[0], desde=target.since.astimezone(ART).date().isoformat()) if len(set(provider)) == 1 else None
    want_ok = bool(_APPROVE.search(text)) or not _SEND.search(text)
    for m in sorted((data or {}).get("correos") or [], key=lambda m: m["hora"], reverse=True):
        body = f"{plain(m.get('asunto') or '')} {plain(m.get('resumen') or '')}"
        domain = (re.search(r"@([\w.-]+)", m.get("de") or "") or ["", ""])[1].casefold()
        who = next((n for pattern, n, _ in _SENDERS if re.search(pattern, domain)), None)
        if who != provider[0] or not re.search(rf"\b{re.escape(plain(names[0]))}\b", body) or (parse_at(m["hora"]) or target.since) < target.since:
            continue
        said = "rechazó" if _REJECTED.search(body) else "aprobó" if _APPROVED.search(body) and not _SENT.search(body) else "recibió para revisar" if _SENT.search(body) else None
        if said is None or not facts.authentic(m["id"]):
            continue
        proof = f"{clean(who, 30)} {said} «{clean(names[0], 40)}» {_dm(m['hora'])} (correo auténtico)"
        if want_ok and said != "aprobó":
            return Proof("correo", STILL, proof, f"correo:{m['id']}")
        return Proof("correo", SEEMS if several(target.text) else EXACT, proof, f"correo:{m['id']}")
    return None


# -- git ---------------------------------------------------------------------------------------------------------------------
_TRAILER = re.compile(r"(?mi)^Cumple:\s*(c[0-9a-f]{9})\s*$")
_NOISE = re.compile(r"^(?:wip|merge|respaldo|rescate|back ?up|revert)\b", re.I)


@dataclass(slots=True)
class Commit:
    sha: str
    at: datetime
    subject: str
    cites: frozenset[str]
    repo: Path


class Git:
    """Los clones de esta máquina, sólo para leer: no trae nada de internet ni escribe en ningún .git (están sincronizados)."""

    def __init__(self, root: Path, run: Callable[[list[str]], tuple[int, str]] | None = None) -> None:
        self._root, self._run = root, run or self._git
        self._repos: dict[str, list[Path]] | None = None
        self._logs: dict[tuple[str, str], list[Commit]] = {}
        self._shipped: dict[tuple[str, str], list[tuple[str, str]]] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _git(argv: list[str]) -> tuple[int, str]:
        try:
            done = subprocess.run(["git", *argv], capture_output=True, text=True, errors="replace", timeout=20, check=False,
                                  env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"})
        except (OSError, subprocess.TimeoutExpired):
            return 127, ""
        return done.returncode, done.stdout

    def repos(self) -> dict[str, list[Path]]:
        """Nombre del repo (el de su origen) → sus clones. Los de trabajo (work-*) pueden tener lo más nuevo."""
        if self._repos is None:
            self._repos = {}
            for git in sorted({*self._root.glob("*/.git"), *self._root.glob("work-*/*/.git")}):
                self._repos.setdefault(self._name(git.parent), []).append(git.parent)
        return self._repos

    def _name(self, path: Path, depth: int = 3) -> str:
        """El nombre en GitHub. Un clon de otro clon de esta máquina se llama como aquel; sin origen, como su carpeta."""
        code, url = self._run(["-C", str(path), "config", "--get", "remote.origin.url"])
        url = re.sub(r"\.git$", "", url.strip().rstrip("/")) if code == 0 else ""
        if depth and url.startswith(("/", ".")) and (path / url / ".git").exists() and (path / url).resolve() != path.resolve():
            return self._name((path / url).resolve(), depth - 1)
        own = path if path.parent == self._root else path.parent
        name = url.rsplit("/", 1)[-1] if url and not url.startswith(".") else own.name
        return name.removeprefix("work-")

    def log(self, repo: str, since: datetime) -> list[Commit]:
        key = (repo, iso(since))
        with self._lock:
            return self._read_log(key, repo, since)

    def _read_log(self, key: tuple[str, str], repo: str, since: datetime) -> list[Commit]:
        if key not in self._logs:
            found: dict[str, Commit] = {}
            for path in self.repos().get(repo, []):
                code, out = self._run(["-C", str(path), "log", "--all", "--no-merges", f"--since={iso(since)}", "--max-count=2000", "--format=%H%x1f%cI%x1f%s%x1f%b%x1e"])
                for row in out.split("\x1e") if code == 0 else []:
                    parts = row.strip("\n").split("\x1f")
                    if len(parts) == 4 and not _NOISE.match(parts[2]) and datetime.fromisoformat(parts[1]) >= since:
                        found.setdefault(parts[0], Commit(parts[0], datetime.fromisoformat(parts[1]), parts[2], frozenset(_TRAILER.findall(parts[3])), path))
            self._logs[key] = sorted(found.values(), key=lambda c: c.at)
        return self._logs[key]

    def published(self, repo: str, commit: Commit, *, now: bool = False) -> tuple[str, str] | None:
        """En qué ambiente se publicó ese cambio (el más alto), según los registros de la plataforma. ``now``: sólo si lo último que
        se publicó ahí lo tiene; una versión que no está en esta máquina no se puede comprobar y no cuenta."""
        with self._lock:
            for env in ("prod", "qa", "dev"):
                for at, sha in self._releases(repo, env)[:1 if now else 12]:
                    if any(self._run(["-C", str(p), "merge-base", "--is-ancestor", commit.sha, sha])[0] == 0 for p in self.repos().get(repo, [])):
                        return env, at
        return None

    def _releases(self, repo: str, env: str) -> list[tuple[str, str]]:
        if (repo, env) not in self._shipped:
            found = set()
            for base in self.repos().get("nienfos-platform", []):
                for folder in (base / "docs/releases").glob(f"*/{env}"):
                    if folder.parent.name != repo and not repo.startswith(folder.parent.name + "-"):
                        continue
                    for file in sorted(folder.glob("*.json"), reverse=True)[:12]:
                        try:
                            r = json.loads(file.read_text(encoding="utf-8"))
                        except (OSError, ValueError):
                            continue
                        if isinstance(r, dict) and r.get("ok") is True and r.get("finishedAt") and re.fullmatch(r"[0-9a-f]{40}", str(r.get("sha"))):
                            found.add((str(r["finishedAt"]), r["sha"]))
            self._shipped[(repo, env)] = sorted(found, reverse=True)
        return self._shipped[(repo, env)]


def projects_of(target: Target, repos: list[str]) -> list[str]:
    """De qué repo habla: el proyecto de la reunión (entre paréntesis) o el que nombra el título. La plataforma, sólo si no hay otro."""
    folder = re.search(r"\(([\w.-]+)\)\s*$", target.origin)
    if folder and folder[1] in repos and folder[1] != "nienfos-platform":
        return [folder[1]]
    said = words(target.origin)
    named = [r for r in repos if (own := words(r.replace("-", " ").replace(".", " ")) - GENERIC) and own <= said and r != "nienfos-platform"]
    return named or ([folder[1]] if folder and folder[1] in repos else [])


def _told(repo: str, commit: Commit, facts: "Facts") -> str:
    where = facts.git.published(repo, commit)
    return f"En {repo}, {_dm(iso(commit.at.astimezone(ART)))}: «{clean(commit.subject, 90)}»" + (
        f", se publicó en {where[0]} {_dm(iso(parse_at(where[1]).astimezone(ART)))}" if where else "")


def by_named_change(target: Target, facts: "Facts") -> Proof | None:
    """Una decisión sobre algo con nombre («crear «X»»): un cambio posterior que nombra a X y dice que se hizo eso."""
    names, text = _QUOTED.findall(target.text), plain(target.text)
    done = [m[0] for p in (_CREATE, _PUBLISH) if (m := p.search(text))]
    if target.kind != "decision" or len(names) != 1 or not done or _NEGATED.search(text):
        return None
    for repo in target.projects:
        for commit in facts.git.log(repo, target.since):
            subject = plain(commit.subject)
            if re.search(rf"\b{re.escape(plain(names[0]))}\b", subject) and not _NEGATED.search(subject) and any(akin(done[0], w) for w in words(subject)):
                return Proof("cambios", SEEMS, _told(repo, commit, facts), f"cambio:{commit.sha[:12]}")
    return None


def by_changes(target: Target, facts: "Facts") -> Proof | None:
    if not target.mine or target.kind != "compromiso" or _GROUP.search(plain(target.text)):
        return None  # Un grupo de WhatsApp no se arma en un repo.
    drop = frozenset(target.person.split())
    want = matter(target.text, drop)
    hand_over = bool(_HAND_OVER.match(plain(target.text)))
    best: tuple[tuple, str, Commit] | None = None
    for repo in target.projects:
        for commit in facts.git.log(repo, target.since):
            if target.id in commit.cites:
                where = facts.git.published(repo, commit, now=True)
                return Proof("marca", EXACT if where else SEEMS, f"El cambio {commit.sha[:7]} de {repo} dice que lo cumple" + (
                    f" y está publicado en {where[0]}" if where else ", pero no puedo comprobar que esté publicado"), f"marca:{commit.sha[:12]}")
            hits, share = score(want, matter(commit.subject))
            # Un repo muestra que algo se hizo, nunca que se mandó.
            if hits >= MIN_WORDS and share >= MIN_SCORE and not hand_over and (best is None or (share, hits) > best[0]):
                best = ((share, hits), repo, commit)
    if best is None:
        return None
    _, repo, commit = best
    return Proof("cambios", SEEMS, _told(repo, commit, facts), f"cambio:{commit.sha[:12]}")


_GROUP = re.compile(r"\bgrupo\b.*\bwhatsapp\b|\bwhatsapp\b.*\bgrupo\b")


def by_group(target: Target, facts: "Facts") -> Proof | None:
    if not _GROUP.search(plain(target.text)) or not re.search(r"\b(?:crear|armar|abrir|hacer)\b", plain(target.text)):
        return None
    data = facts.read("grupos", horas="336", limite="300")
    who = (words(target.origin) | set(target.person.split())) - GENERIC - frozenset("relevamiento platform cliente".split())
    for m in (data or {}).get("mensajes") or []:
        if str(m.get("grupo_id") or "").endswith("@g.us") and who & (words(m["grupo"]) - GENERIC) and (parse_at(m["hora"]) or target.since) >= target.since:
            return Proof("grupo", SEEMS, f"Hay un grupo «{clean(m['grupo'], 40)}» con mensajes desde la reunión", f"grupo:{m['grupo_id']}")
    return None


def by_repo(target: Target, facts: "Facts") -> Proof | None:
    if target.kind != "compromiso" or not re.search(r"\b(?:crear|armar|abrir)\b.*\brepo(?:sitorio)?\b", plain(target.text)):
        return None
    found = [r for r in target.projects if r != "nienfos-platform"]
    return Proof("repo", SEEMS, f"El repo {found[0]} existe", f"repo:{found[0]}") if len(found) == 1 else None


# -- el control ----------------------------------------------------------------------------------------------------------------
class Facts:
    """Lee cada fuente una vez y sólo si algún pendiente la necesita. ``None`` es «no pude leer», nunca «no hay»."""

    def __init__(self, connectors: list, git: Git, authentic: Callable[[str], bool]) -> None:
        self._by = {c.id: c for c in connectors}
        self.git, self.authentic = git, authentic
        self._seen: dict[str, dict[str, Any] | None] = {}
        self.unread: dict[str, str] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._gate = threading.Lock()
        self._denied: set[str] = set()

    @staticmethod
    def key(id: str, **params: str) -> str:
        return json.dumps([id, params], sort_keys=True)

    def denied(self, key: str) -> bool:
        return key in self._denied

    def read(self, id: str, **params: str) -> dict[str, Any] | None:
        key = self.key(id, **params)
        with self._gate:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:  # Varios pendientes miran a la vez: la misma pregunta se hace una sola vez.
            if key not in self._seen:
                self._seen[key] = self._ask(id, params)
            return self._seen[key]

    def _ask(self, id: str, params: dict[str, str]) -> dict[str, Any] | None:
        if id not in self._by:
            self.unread[id] = "no está configurada"
            return None
        try:
            reading = self._by[id].read(params)
        except BadQuery:
            return None  # No tiene ese cliente o esa app: no prueba nada, y no es una falla.
        except ConnectorError as exc:
            self.unread[id] = exc.reason
            if exc.code == "sin_permiso":
                self._denied.add(self.key(id, **params))
            return None
        half = [w for w in reading.warnings if _HALF.search(plain(w))]
        if half:
            self.unread[id] = f"a medias: {half[0]}"
        return reading.data


def judge(target: Target, facts: Facts, rivals: list[Target]) -> Proof | None:
    proofs = []
    for rule in (lambda: by_payment(target, facts, rivals), lambda: by_store(target, facts), lambda: by_mail(target, facts),
                 lambda: by_changes(target, facts), lambda: by_named_change(target, facts),
                 lambda: by_group(target, facts), lambda: by_repo(target, facts)):
        try:
            proofs.append(rule())
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            facts.unread[f"regla:{target.id}"] = type(exc).__name__  # Una respuesta con otra forma no frena a los demás ni prueba nada.
    found = {level: next((p for p in proofs if p and p.level == level), None) for level in (STILL, EXACT, SEEMS)}
    if found[STILL] or found[EXACT]:
        return found[STILL] or found[EXACT]
    hints = [p for p in proofs if p and p.level == SEEMS][:2]  # Dos indicios juntos siguen siendo indicios.
    return Proof(hints[0].rule, SEEMS, ". ".join(p.text for p in hints), "|".join(p.mark for p in hints)) if hints else None


_MEETING = re.compile(r"/(\d{8})-(\d{6})")


def targets(commitments: list[dict], decisions: list[dict], meetings: list[dict], repos: list[str]) -> list[Target]:
    # El compromiso guarda de qué novedad salió. La reunión pudo ser días antes de anotarlo: lo hecho en el medio también cuenta.
    began = {uid("relevamientos", m["id"], "1"): datetime.strptime("".join(found.groups()), "%Y%m%d%H%M%S").replace(tzinfo=ART)
             for m in meetings if (found := _MEETING.search(m["id"]))}
    out = [Target(c["id"], c["what"], began.get(c["ref"]) or datetime.fromisoformat(c["created"]), mine=bool(c["mine"]), person=c["person"],
                  origin=c["origin"], due=c["due"]) for c in commitments]
    # La hora de una decisión es la de la pregunta; lo que la responde pudo pasar un rato antes.
    out += [Target(d["id"], asked(d["pregunta"]), parse_at(d["hora"]) - timedelta(days=2), kind="decision",
                   origin=f"({plain(d['proyecto']).replace(' ', '-')})", title=decision_title(d["proyecto"], d["pregunta"]))
            for d in decisions if d.get("pregunta") and d.get("rol")]
    for t in out:
        t.projects = projects_of(t, repos)
    return out


class Closer:
    """Una pasada por día, antes del resumen de la mañana. Sin modelo."""

    def __init__(self, *, commitments: Callable[[], list[dict]], connectors: list, deliver: Callable[[dict], dict], authentic: Callable[[str], bool],
                 state: Path, config: Callable[[], dict], now: Callable[[], datetime], root: Path | None = None) -> None:
        self._commitments, self._connectors, self._deliver, self._authentic = commitments, connectors, deliver, authentic
        self._state, self._config, self._now, self._root = state, config, now, root or Path("~/Projects").expanduser()

    def _rule(self) -> dict:
        own = self._config().get("cierres")
        return DEFAULTS | (own if isinstance(own, dict) else {})

    def due(self) -> bool:
        rule, here = self._rule(), self._now().astimezone(ART)
        if not self._config().get("activo") or not self._config().get("compromisos", True) or rule["activo"] is not True or not int(rule["hora"]) <= here.hour < 21:
            return False
        try:
            return json.loads(self._state.read_text(encoding="utf-8")).get("dia") != here.date().isoformat()
        except (OSError, ValueError, AttributeError):
            return True

    def look(self) -> dict:
        """Mira y no entrega nada."""
        facts = Facts(self._connectors, Git(self._root), self._authentic)
        board = (facts.read("bridge") or {}).get("esperan_decision") or []
        meetings = (facts.read("relevamientos", dias="120", limite="30") or {}).get("reuniones") or []
        all_ = targets(self._commitments(), board, meetings, list(facts.git.repos()))
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(zip(all_, pool.map(lambda t: judge(t, facts, all_), all_)))
        return {"mirados": len(rows), "sin_leer": facts.unread, "cierres": [
            {"tipo": t.kind, "id": t.id, "que": clean(t.text, 180), "titulo": t.title, "nivel": p.level if p else None, "regla": p.rule if p else None,
             "prueba": clean(p.text, 220) if p else None, "marca": p.mark if p else None} for t, p in rows]}

    def run(self) -> dict:
        self._state.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self._state, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"dia": self._now().astimezone(ART).date().isoformat()}, stream)
        seen = self.look()
        found = [c for c in seen["cierres"] if c["nivel"] in (EXACT, SEEMS)]
        return {"mirados": seen["mirados"], "sin_leer": seen["sin_leer"], **(self._deliver({"cierres": found}) if found else {"cerrados": 0, "propuestos": 0})}
