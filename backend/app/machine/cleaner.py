"""Limpieza segura de esta computadora: cachés, temporales, dependencias y copias de trabajo que ya no se usan.

Reúne las reglas probadas en las limpiezas a mano de diciembre de 2026. Nadie le pasa rutas: la lista la arma este
archivo y vuelve a comprobar cada cosa justo antes de borrarla. **Ante una duda o un error, no se borra.**

    python3 -m backend.app.machine.cleaner simular   # sólo mira: qué borraría y qué conserva, y por qué
    python3 -m backend.app.machine.cleaner limpiar
    python3 -m backend.app.machine.cleaner estado

Corre en un proceso aparte del Bridge, de a una por vez (candado), y anota todo en
~/.local/state/codex-bridge/limpieza/. Sólo biblioteca estándar.
"""
from __future__ import annotations

import calendar
import fcntl
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Any, Callable, Iterable, Iterator

GB = 1024 ** 3
MAC = platform.system() == "Darwin"
COPY_H = 24         # Una copia se borra entera cuando pasó este rato sin cambios ni chats.
DEPS_H = 3          # Para sacarle sólo lo que se vuelve a instalar alcanza con menos.
LIVE_H = 1          # Un chat que se movió en este rato sigue en marcha: se conserva todo lo que tocó en LIVE_BACK_H.
LIVE_BACK_H = 72
TEMP_H = 48         # Un temporal cualquiera sin cambios; los que arman las herramientas de prueba, DEPS_H.
BUILD_DAYS = 3      # Compilaciones de Xcode.
LIMIT_S = 20 * 60   # Una limpieza no dura más que esto.
FRESH_S = 20        # Lo que se sabe de los procesos vale este rato; después se vuelve a mirar.

NAME = re.compile(r"work-[A-Za-z0-9][A-Za-z0-9._-]*")
# Se vuelven a bajar o a armar solos.
DEPENDENCIES = {"node_modules", ".venv", "venv", "Pods", ".dart_tool", ".gradle", ".svelte-kit", ".next", ".turbo", ".parcel-cache",
                "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".kotlin", "build", "dist", "DerivedData"}
OUTPUTS = {"build", "dist", "DerivedData"}
# Si aparece algo así, no es basura aunque esté en un temporal o en una carpeta de compilación.
VALUE = re.compile(r"\.(env|pem|key|p8|p12|jks|keystore|mobileprovision|sql|sqlite3?|db|dump|bak|bundle|aab|ipa|tgz|tar|gz|zip|7z|csv|xlsx?|docx?|pdf|mp4|mov|mkv|"
                   r"wav|mp3|m4a)$|^\.env|^\.dev\.vars|^id_(rsa|ed25519)|respaldo|backup|rescate|secret|credential", re.IGNORECASE)
# Archivos sueltos que no valen nada.
HARMLESS = re.compile(r"(^|/)(\.DS_Store|\.flutter-plugins(-dependencies)?|GeneratedPluginRegistrant\.\w+|ephemeral|local\.properties|\.wrangler/tmp|"
                      r"[\w.-]+\.egg-info|[\w.-]+\.tsbuildinfo|\.eslintcache|\.coverage|next-env\.d\.ts)(/|$)|\.py[co]$|/android/app/src/main/java/")
# Temporales que arman las herramientas de prueba: adentro pueden tener bases, pero de juguete.
TOOL_TEMP = re.compile(r"^(miniflare-|pytest-of-|node-compile-cache|wrangler|playwright|\.?org\.chromium|puppeteer|npm-|yarn-|vite-|vitest|esbuild|metro-|haste-map|"
                       r"flutter_tools|dart_|pip-|uv-|tsx-|rollup|jest)")
KEEP_TEMP = re.compile(r"^(cc-|claude|com\.apple|systemd|\.X|\.ICE|\.font|tmux|ssh-|snap|TemporaryItems|launchd|dbus|pulse|gpg|codex|equipo|nienfos)", re.IGNORECASE)


class Doubt(Exception):
    """No se pudo comprobar algo: no se borra."""


@dataclass
class Places:
    home: Path
    roots: list[Path]               # Donde están las carpetas work-*.
    temp: list[Path]
    caches: list[tuple[Path, tuple[str, ...]]]  # (caché, programas que la usan)
    state: Path
    services: list[Path]            # Lo que puede nombrar una copia para usarla: servicios, comandos, instaladores.
    chats: list[Path]
    disk: Path
    keep: set[str] = field(default_factory=set)


def places(home: Path | None = None) -> Places:
    home = home or Path.home()
    cache, library = home / ".cache", home / "Library/Caches"
    caches: list[tuple[Path, tuple[str, ...]]] = [
        (cache / "uv", ("uv", "uvx")), (cache / "pip", ("pip", "pip3")), (cache / "node-gyp", ("node-gyp",)), (cache / "yarn", ("yarn",)),
        (cache / "Homebrew", ("brew",)), (cache / "go-build", ("go",)), (cache / "thumbnails", ()),
        (home / ".gradle/caches", ("java", "gradle", "gradlew")), (home / ".gradle/daemon", ("java", "gradle", "gradlew")),
    ]
    if MAC:  # En la Lenovo la caché de npm no se toca: su conexión tarda 15 minutos en volver a bajarla. En Linux, nunca.
        caches += [(home / ".npm/_cacache", ("npm", "npx")), (home / ".npm/_npx", ("npm", "npx"))]
        caches += [(library / "pip", ("pip", "pip3")), (library / "Homebrew", ("brew",)), (library / "node-gyp", ("node-gyp",)),
                   (library / "org.swift.swiftpm", ("swift-build", "xcodebuild")), (library / "ReactNative", ("node",))]
    temp = [Path("/private/tmp" if MAC else "/tmp")]
    if MAC:
        with suppress(OSError, subprocess.SubprocessError):
            own = subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True, timeout=5).stdout.strip()
            temp += [Path(os.path.realpath(own))] if own else []
    keep: set[str] = set()
    with suppress(OSError, ValueError, AttributeError):
        keep = set(json.loads((home / ".config/codex-bridge/limpieza.json").read_text(encoding="utf-8")).get("conservar") or [])
    return Places(
        home=home, roots=[home / "Projects", home / "Documents/Projects", home], temp=temp, caches=caches,
        state=home / ".local/state/codex-bridge/limpieza",
        services=[home / p for p in ("Library/LaunchAgents", ".config/systemd/user", ".config/autostart", ".local/bin", "bin", ".local/share", ".config/codex-bridge",
                                     ".config/nienfos", ".claude/skills", ".claude/settings.json", ".codex/config.toml", ".zshrc", ".zprofile", ".bashrc", ".profile")],
        chats=[home / ".claude/projects", home / ".codex/sessions"],
        disk=Path("/System/Volumes/Data") if MAC and Path("/System/Volumes/Data").exists() else home, keep=keep)


# ------------------------------------------------------------------ qué está en uso
def run(args: list[str], cwd: Path | None = None, timeout: int = 60) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_SSH_COMMAND": "ssh -oBatchMode=yes", "LC_ALL": "C"}
    env = {k: v for k, v in env.items() if k not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"}}
    env["PATH"] = os.pathsep.join([env.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"])
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout, env=env)


def open_now() -> str:
    """Todo lo que los procesos tienen abierto o nombran: carpeta actual, archivos, argumentos y entorno. No se guarda ni se muestra."""
    parts: list[str] = []
    if MAC:
        files = run(["/usr/sbin/lsof", "-nPw", "-F", "n"], timeout=90).stdout
        words = run(["ps", "-axwwE", "-o", "command="]).stdout
        parts = [files, words]
    else:
        mine = os.getuid()
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            with suppress(OSError):
                if entry.stat().st_uid != mine:
                    continue
                for link in ("cwd", "exe"):
                    parts.append(os.readlink(entry / link))
                parts += [(entry / f).read_bytes().replace(b"\0", b"\n").decode(errors="replace") for f in ("cmdline", "environ", "maps")]
                for handle in (entry / "fd").iterdir():
                    with suppress(OSError):
                        parts.append(os.readlink(handle))
    text = "\n".join(parts)
    if os.getcwd() not in text:  # Este mismo proceso tiene que verse: si no, la consulta no sirvió.
        raise Doubt("no pude ver qué está en uso")
    return text.replace("/private/tmp", "/tmp").replace("/private/var", "/var")


def programs() -> set[str]:
    return {os.path.basename(line.split(None, 1)[0]) for line in run(["ps", "-axo" if MAC else "-eo", "comm="]).stdout.splitlines() if line.strip()} | {
        os.path.basename(word) for line in run(["ps", "-axwwo" if MAC else "-ewwo", "args="]).stdout.splitlines() for word in line.split()[:2]}


PROGRAMS = {".sh", ".py", ".mjs", ".js", ".cjs", ".ts", ".plist", ".service", ".timer", ".toml", ".conf", ".ini", ".yaml", ".yml", ".desktop", ".env", ""}
# Informes y registros que nombran copias sin usarlas.
RECORDS = {"historial", "ciclos", "informes", "registros", "logs", "respaldos", "Trash", "docs", "docker", "applications", "icons"}


def read_services(paths: Iterable[Path]) -> str:
    """El texto de servicios, comandos e instaladores. Un nombre que aparece ahí se conserva."""
    out: list[str] = []

    def add(file: Path) -> None:
        with suppress(OSError):
            known = file.suffix.lower() in PROGRAMS or (file.suffix.lower() == ".json" and re.search(r"config|setting|ajustes|flota|novedades|servicio", file.name))
            if known and file.stat().st_size <= 400_000:
                raw = file.read_bytes()
                if b"\0" not in raw[:1000] or raw.startswith(b"bplist"):
                    out.append(raw.decode(errors="replace"))

    for path in paths:
        if path.is_file():
            add(path)
            continue
        top = str(path).count(os.sep)
        for folder, dirs, files in os.walk(path):
            if folder.count(os.sep) - top >= 4:
                dirs[:] = []
            dirs[:] = [d for d in dirs if d not in DEPENDENCIES and d not in RECORDS | {".git", "site-packages"}]
            for name in files:
                add(Path(folder, name))
            for name in [*files, *dirs]:
                with suppress(OSError):
                    if os.path.islink(link := os.path.join(folder, name)):
                        out.append(os.path.realpath(link))
    with suppress(OSError, subprocess.SubprocessError):
        out.append(run(["crontab", "-l"], timeout=5).stdout)
    return "\n".join(out)


def used_by(row: dict[str, Any]) -> set[str]:
    """Las copias en las que trabajó este renglón de un chat: su carpeta, los archivos que tocó y sus comandos.

    Un comando que nombra muchas copias es un listado o una revisión, no uso. Lo que sólo se leyó en una respuesta tampoco."""
    texts = [str(row.get("cwd") or "")]
    message, payload = row.get("message"), row.get("payload")
    content = message.get("content") if isinstance(message, dict) else None
    for block in content if isinstance(content, list) else ():
        if isinstance(block, dict) and block.get("type") == "tool_use" and isinstance(block.get("input"), dict):
            texts += [str(block["input"].get(k) or "") for k in ("command", "file_path", "path", "notebook_path", "cwd")]
    if isinstance(payload, dict):
        texts += [json.dumps(payload[k], ensure_ascii=False) for k in ("arguments", "action", "input", "cwd") if payload.get(k)]
    return set().union(*(names for t in texts if len(names := names_in(t)) <= MANY))


MANY = 4


def read_chats(folders: Iterable[Path], now: float) -> dict[str, float]:
    """{copia: última vez que la usó un chat}. Un chat en marcha cuenta como uso de ahora para todo lo que tocó."""
    last: dict[str, float] = {}
    oldest = now - LIVE_BACK_H * 3600
    for folder in folders:
        for file in folder.rglob("*.jsonl") if folder.is_dir() else ():
            try:
                moved = file.stat().st_mtime
                if moved < now - COPY_H * 3600:
                    continue
                live = moved > now - LIVE_H * 3600
                with file.open("rb") as lines:
                    for line in lines:
                        if b"work-" not in line or not (b'"cwd"' in line or b"tool_use" in line or b'"payload"' in line):
                            continue
                        try:
                            row = json.loads(line)
                            when = calendar.timegm(time.strptime(row["timestamp"][:19], "%Y-%m-%dT%H:%M:%S")) if row.get("timestamp") else moved
                            names = used_by(row) if when >= oldest else set()
                        except (ValueError, TypeError, AttributeError, KeyError):
                            continue  # Un renglón a medio escribir.
                        for name in names:
                            last[name] = max(last.get(name, 0), now if live else when)
            except OSError as error:
                raise Doubt("no pude leer los chats") from error
    return last


def names_in(text: str) -> set[str]:
    return {m.rstrip(".") for m in NAME.findall(text)}


def walk(top: Path, prune: set[str]) -> Iterator[tuple[str, list[os.DirEntry]]]:
    """Recorre sin seguir enlaces. Un error de lectura es una duda."""
    pending = [str(top)]
    while pending:
        folder = pending.pop()
        try:
            with os.scandir(folder) as found:
                entries = list(found)
        except OSError as error:
            raise Doubt(f"no pude leer {os.path.basename(folder)}") from error
        yield folder, entries
        pending += [e.path for e in entries if e.is_dir(follow_symlinks=False) and e.name not in prune]


def links_out(top: Path) -> dict[str, str]:
    """Enlaces de una carpeta hacia otra: {enlace: destino real}. Incluye paquetes enlazados en node_modules y .venv."""
    out: dict[str, str] = {}

    def look(entries: Iterable[os.DirEntry]) -> None:
        for entry in entries:
            if entry.is_symlink():
                out[entry.path] = os.path.realpath(entry.path)

    for folder, entries in walk(top, DEPENDENCIES | {".git"}):
        look(entries)
        for entry in entries:
            if entry.name == "node_modules" and entry.is_dir(follow_symlinks=False):
                with suppress(OSError):
                    first = list(os.scandir(entry.path))
                    look(first)
                    for scope in (e for e in first if e.name.startswith("@") and e.is_dir(follow_symlinks=False)):
                        look(os.scandir(scope.path))
            elif entry.name in {".venv", "venv"} and entry.is_dir(follow_symlinks=False):
                for pth in Path(entry.path).glob("lib/python*/site-packages/*.pth"):
                    with suppress(OSError):
                        for line in pth.read_text(errors="replace").splitlines():
                            if line.startswith("/"):
                                out[str(pth)] = os.path.realpath(line.strip())
    return out


def newest(top: Path, prune: set[str]) -> float:
    """Última vez que cambió un archivo. En .git sólo cuenta lo que hace una persona o un agente, no una lectura."""
    last = 0.0
    for folder, entries in walk(top, prune):
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                continue
            with suppress(FileNotFoundError):
                last = max(last, entry.stat(follow_symlinks=False).st_mtime)
        for name in ("HEAD", "logs/HEAD", "COMMIT_EDITMSG", "logs/refs/stash"):
            with suppress(OSError):
                last = max(last, os.stat(os.path.join(folder, ".git", name)).st_mtime)
    return last


# ------------------------------------------------------------------ git
def git(repo: Path, *args: str, timeout: int = 60) -> str:
    try:
        done = run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args], repo, timeout)
    except (OSError, subprocess.SubprocessError) as error:
        raise Doubt(f"git no respondió en {repo.name}") from error
    if done.returncode:
        raise Doubt(f"git falló en {repo.name}")
    return done.stdout


GITHUB = re.compile(r"^(https://([^/@]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)")


def repositories(top: Path) -> list[Path]:
    found = []
    for folder, entries in walk(top, {"node_modules", ".venv", "venv", "Pods", ".dart_tool", ".git"}):
        for entry in entries:
            if entry.name == ".git":
                if not entry.is_dir(follow_symlinks=False):
                    raise Doubt("está enlazada a otra copia (worktree)")
                found.append(Path(folder))
    return found


class GitHub:
    """Qué hay en GitHub, sin bajar nada a las copias que se revisan.

    Primero alcanza con preguntar las puntas de las ramas. Sólo si la copia quedó atrás se baja la lista de commits, sin archivos (unos MB, no
    cientos), a una carpeta propia que se borra al terminar aunque la bajada se corte. Las copias de un mismo repositorio comparten esa lista."""

    def __init__(self, state: Path, trusted: Callable[[str], bool]) -> None:
        self.state, self.trusted = state, trusted
        self._guard, self._turns = Lock(), dict[str, Lock]()
        self._commits: dict[str, tuple[set[str], set[str]]] = {}  # {dirección: (puntas, commits que contienen)}

    def addresses(self, repo: Path) -> list[str]:
        """Una copia clonada de otra carpeta de este equipo se compara contra el GitHub de esa carpeta, sin tocarla."""
        found = []
        for remote in git(repo, "remote").split():
            url = git(repo, "config", "--get", f"remote.{remote}.url").strip()
            source = Path(url.removeprefix("file://"))
            if not self.trusted(url) and source.is_absolute() and source.is_dir():
                try:
                    url = git(source, "config", "--get", "remote.origin.url").strip()
                except Doubt:
                    continue
            if self.trusted(url) and url not in found:
                found.append(url)
        if not found:
            raise Doubt("no está en GitHub")
        return found

    def published(self, repo: Path) -> set[str]:
        """Commits de esta copia que hoy están en alguna rama de GitHub: lo que cuelga de ellos está subido."""
        local, refs = local_commits(repo), commits_of_refs(repo)
        proven: set[str] = set()
        for url in self.addresses(repo):
            tips = {line.split()[0] for line in git(repo, "ls-remote", "--heads", url).splitlines()}
            proven |= tips & (refs | local)
            if missing(repo, local, proven) and not tips <= refs | local:
                proven |= local & self.commits(url, tips)
        return proven

    def commits(self, url: str, tips: set[str]) -> set[str]:
        with self._guard:
            turn = self._turns.setdefault(url, Lock())
        with turn:
            if url not in self._commits or self._commits[url][0] != tips:
                self._commits[url] = (tips, self.download(url))
            return self._commits[url][1]

    def download(self, url: str) -> set[str]:
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        for old in self.state.glob(f"{ASKING}*"):  # De un proceso que murió en el medio.
            with suppress(OSError):
                if time.time() - old.stat().st_mtime > 3600:
                    shutil.rmtree(old, ignore_errors=True)
        if shutil.disk_usage(self.state).free < ASK_FREE_GB * GB:
            raise Doubt("no hay espacio para consultar GitHub")
        with tempfile.TemporaryDirectory(prefix=ASKING, dir=self.state, ignore_cleanup_errors=True) as folder:
            box = Path(folder)
            git(box, "init", "-q", "--bare")
            git(box, "-c", f"remote.origin.url={url}", "fetch", "-q", "--no-tags", "--filter=tree:0", "origin", "+refs/heads/*:refs/heads/*", timeout=150)
            return set(git(box, "rev-list", "--all").split())


ASKING = "consulta-"
ASK_FREE_GB = .5


def commits_of_refs(repo: Path, *skip: str) -> set[str]:
    """El commit de cada rama y etiqueta (de una etiqueta anotada, el commit al que apunta)."""
    rows = [r.split("\t") for r in git(repo, "for-each-ref", "--format=%(refname)%09%(objectname)%09%(*objectname)").splitlines()]
    return {peeled or sha for name, sha, peeled in rows if not name.startswith(skip)}


def local_commits(repo: Path) -> set[str]:
    """Lo que hay para perder: todo menos lo que se trajo de un remoto."""
    return commits_of_refs(repo, "refs/remotes/") | {git(repo, "rev-parse", "HEAD").strip()}


def missing(repo: Path, local: set[str], proven: set[str]) -> bool:
    return bool(git(repo, "rev-list", "--max-count=1", *sorted(local), "--not", *sorted(proven)).strip())


def unsaved(repo: Path) -> str | None:
    """Lo que se sabe sin preguntarle a GitHub. Si ya no se puede borrar, no hace falta consultar."""
    if git(repo, "stash", "list").strip():
        return "tiene cambios guardados aparte (stash)"
    if git(repo, "status", "--porcelain", "--untracked-files=no").strip():
        return "tiene cambios sin guardar"
    if any((repo / ".git" / name).exists() for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "BISECT_LOG", "index.lock")):
        return "tiene una operación de git a medias"
    if any(line[:1].islower() or line[:1] == "S" for line in git(repo, "ls-files", "-v").splitlines()):
        return "tiene cambios ocultos para git"
    if git(repo, "worktree", "list", "--porcelain").count("worktree ") > 1:
        return "tiene otras copias enlazadas (worktree)"
    return None


def all_uploaded(repo: Path, proven: set[str]) -> str | None:
    """Por qué no se puede borrar este repositorio, o None. No consulta la red."""
    return unsaved(repo) or ("tiene commits sin subir" if missing(repo, local_commits(repo), proven) else None)


def loose(top: Path, repos: list[Path]) -> str | None:
    """El primer archivo suelto que no está en git ni se vuelve a generar solo."""
    for repo in repos:
        rows = git(repo, "ls-files", "-z", "-o", "--exclude-standard", "--directory") + git(repo, "ls-files", "-z", "-o", "-i", "--exclude-standard", "--directory")
        for row in rows.split("\0"):
            path = Path(row.rstrip("/"))
            if not row or HARMLESS.search(f"/{path}"):
                continue
            if any(part in DEPENDENCIES for part in path.parts):
                if path.name in OUTPUTS and valuable(repo / path):
                    return str(path)
                continue
            full = repo / path
            if any(other != repo and (other == full or full in other.parents) for other in repos):
                continue  # Otro repositorio adentro: se revisa por su lado.
            if full.is_dir() and not full.is_symlink() and not any(e for _, entries in walk(full, DEPENDENCIES) for e in entries
                                                                   if not e.is_dir(follow_symlinks=False) and not HARMLESS.search(f"/{e.name}")):
                continue
            return str(path)
    if top not in repos:
        for folder, entries in walk(top, DEPENDENCIES | {r.name for r in repos if r.parent == top} | {".git"}):
            if any(r == Path(folder) or r in Path(folder).parents for r in repos):
                continue
            for entry in entries:
                if not entry.is_dir(follow_symlinks=False) and not HARMLESS.search(f"/{entry.name}"):
                    return entry.name
    return None


def valuable(top: Path) -> bool:
    """¿Hay claves, bases, entregas o documentos adentro?"""
    return any(VALUE.search(entry.name) for _, entries in walk(top, set()) for entry in entries)


# ------------------------------------------------------------------ la limpieza
KINDS = {"caches": "Cachés", "temp": "Temporales", "deps": "Dependencias y compilaciones", "copies": "Copias de trabajo ya subidas"}


class Cleaner:
    def __init__(self, where: Places | None = None, *, dry: bool = False, trusted: Callable[[str], bool] = lambda url: bool(GITHUB.match(url)),
                 look: Callable[[], str] = open_now, running: Callable[[], set[str]] = programs, now: Callable[[], float] = time.time,
                 ident: str | None = None, settle: float = 1.5) -> None:
        self.where, self.dry, self.now, self.settle = where or places(), dry, now, settle
        self.github = GitHub(self.where.state, trusted)
        self._look, self._running = look, running
        self._seen: tuple[float, str, set[str]] | None = None
        self.quarantine = self.where.state / "cuarentena"
        self.began = now()
        self.services, self.service_names, self.chats = "", set[str](), dict[str, float]()
        self.links: dict[str, str] = {}
        self.sizes: dict[str, float] = {}
        self.kinds: dict[str, dict[str, Any]] = {}
        self.kept: dict[str, list[str]] = {}
        self.report: dict[str, Any] = {"id": ident or uuid.uuid4().hex[:12], "state": "running", "dry_run": dry, "started_at": self.began, "finished_at": None,
                                       "phase": "Mirando qué está en uso", "done": 0, "total": 0, "free_before_gb": self.free(), "free_gb": self.free(),
                                       "removed": [], "kept": [], "message": ""}

    # -- estado -----------------------------------------------------------------
    def free(self) -> float:
        return round(shutil.disk_usage(self.where.disk).free / GB, 1)

    def save(self, **changes: Any) -> None:
        self.report.update(changes)
        self.report["free_gb"] = self.free()
        self.report["removed"] = [{"kind": k, "label": KINDS[k], "count": len(v["names"]), "gb": round(max(0, v["gb"]), 1), "names": v["names"][:60]}
                                  for k, v in self.kinds.items() if v["names"]]
        self.report["kept"] = [{"reason": reason, "count": len(names), "names": sorted(names)[:60]}
                               for reason, names in sorted(self.kept.items(), key=lambda i: -len(i[1]))]
        if not self.dry:
            write(self.where.state / "estado.json", self.report)

    def note(self, **entry: Any) -> None:
        if not self.dry:
            with (self.where.state / "registro.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "id": self.report["id"], **entry}, ensure_ascii=False) + "\n")

    def keep(self, name: str, reason: str) -> None:
        self.kept.setdefault(reason, []).append(name)

    def usage(self, fresh: bool = False) -> tuple[str, set[str]]:
        if fresh or self._seen is None or self.now() - self._seen[0] > FRESH_S:
            text = self._look()
            self._seen = (self.now(), text, names_in(text))
        return self._seen[1], self._seen[2]

    def busy(self, path: Path) -> bool:
        """¿Un proceso la tiene abierta o la nombra?"""
        text = str(path).replace("/private/tmp", "/tmp").replace("/private/var", "/var")
        return re.search(re.escape(text) + r"(?![\w.-])", self.usage()[0]) is not None

    @property
    def late(self) -> bool:
        return self.now() - self.began > LIMIT_S

    # -- borrar -----------------------------------------------------------------
    def remove(self, path: Path, kind: str, name: str, again: Callable[[Path], str | None] = lambda _p: None, **details: Any) -> bool:
        """Aparta, vuelve a mirar y recién ahí borra. Si algo cambió, la devuelve a su lugar."""
        row = self.kinds.setdefault(kind, {"names": [], "gb": 0.0})
        if self.dry:
            size = tree_size(path)
            row["names"] += [name] if name not in row["names"] else []
            row["gb"] += size
            self.sizes[f"{kind}:{name}"] = round(self.sizes.get(f"{kind}:{name}", 0) + size, 2)
            return True
        before = shutil.disk_usage(self.where.disk).free
        self.quarantine.mkdir(parents=True, exist_ok=True)
        box = self.quarantine / uuid.uuid4().hex
        box.mkdir()
        moved = box / path.name
        try:
            write(box / "origen.json", {"path": str(path), "checked": False})
            os.rename(path, moved)  # Mismo disco: es instantáneo y nadie puede empezar a usarla a medias.
        except OSError:
            shutil.rmtree(box, ignore_errors=True)
            self.keep(name, "no se pudo apartar")
            return False
        try:
            reason = again(moved)
        except (Doubt, OSError, subprocess.SubprocessError):
            reason = "cambió mientras la revisaba"
        if reason:
            os.rename(moved, path)
            shutil.rmtree(box, ignore_errors=True)
            self.keep(name, reason)
            return False
        write(box / "origen.json", {"path": str(path), "checked": True})
        wipe(box)
        freed = (shutil.disk_usage(self.where.disk).free - before) / GB
        row["names"] += [name] if name not in row["names"] else []
        row["gb"] += freed
        self.note(kind=kind, name=name, path=str(path), freed_gb=round(freed, 2), **details)
        return True

    def recover(self) -> None:
        """Lo que quedó apartado si se cortó la vez anterior: lo comprobado se termina de borrar, lo demás vuelve a su lugar."""
        for box in self.quarantine.iterdir() if self.quarantine.is_dir() else ():
            try:
                origin = json.loads((box / "origen.json").read_text(encoding="utf-8"))
                path = Path(origin["path"])
            except (OSError, ValueError, KeyError):
                continue
            moved = box / path.name
            if origin.get("checked"):
                wipe(box)
            elif moved.exists() and not path.exists():
                os.rename(moved, path)
                shutil.rmtree(box, ignore_errors=True)
            elif not moved.exists():
                shutil.rmtree(box, ignore_errors=True)

    # -- cachés y temporales ------------------------------------------------------
    def clean_caches(self) -> None:
        active = self._running()
        for path, users in self.where.caches:
            if not path.is_dir() or path.is_symlink() or not any(path.iterdir()):
                continue
            name = f"{path.parent.name.lstrip('.')}/{path.name}" if path.name.startswith("_") or path.parent.name == ".gradle" else path.name
            if active & set(users) or self.busy(path):
                self.keep(f"caché {name}", "en uso ahora")
            else:
                self.remove(path, "caches", name)
        derived = self.where.home / "Library/Developer/Xcode/DerivedData"
        if derived.is_dir() and "xcodebuild" not in active and "Xcode" not in active:
            for item in sorted(derived.iterdir()):
                if item.is_dir() and not item.is_symlink() and item.name != "ModuleCache.noindex" and self.now() - item.stat().st_mtime > BUILD_DAYS * 86400 and not self.busy(item):
                    self.remove(item, "caches", f"Xcode {item.name.rsplit('-', 1)[0]}")

    def temp_reason(self, path: Path) -> str | None:
        info = path.lstat()
        if info.st_uid != os.getuid() or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            return "no es un temporal común"
        entries = [e for _, rows in walk(path, set()) for e in rows] if path.is_dir() else []
        if any(not (e.is_symlink() or e.is_dir(follow_symlinks=False) or e.is_file(follow_symlinks=False)) for e in entries):
            return "no es un temporal común"  # Un zócalo o una tubería: algo lo está esperando.
        tool = bool(TOOL_TEMP.match(path.name) or path.parent.name.startswith("pytest-of-"))
        times = [info.st_mtime] + [e.stat(follow_symlinks=False).st_mtime for e in entries if not e.is_dir(follow_symlinks=False)]
        if self.now() - max(times) < (DEPS_H if tool else TEMP_H) * 3600:
            return "temporal reciente"
        if any(e.name == ".git" for e in entries):
            return "temporal con un repositorio adentro"
        if not tool and (VALUE.search(path.name) or any(VALUE.search(e.name) for e in entries)):
            return "temporal con archivos que pueden valer"
        if self.busy(path):
            return "en uso ahora"
        return None

    def clean_temp(self) -> None:
        for root in self.where.temp:
            found = sorted(root.iterdir()) if root.is_dir() else []
            for path in [q for p in found for q in (sorted(p.iterdir()) if p.name.startswith("pytest-of-") and p.is_dir() and not p.is_symlink() else [p])]:
                if KEEP_TEMP.match(path.name) or path.is_symlink() or self.late or (path.name.startswith(".") and not TOOL_TEMP.match(path.name)):
                    continue
                try:
                    if self.now() - path.lstat().st_mtime < DEPS_H * 3600:
                        continue
                    if len(path.name) > 5 and path.name in self.services:
                        continue
                    if self.temp_reason(path) is None:
                        self.remove(path, "temp", path.name)
                except (Doubt, OSError):
                    continue

    # -- copias de trabajo ----------------------------------------------------------
    def copies(self) -> list[Path]:
        found: dict[str, Path] = {}
        for root in self.where.roots:
            for path in sorted(root.glob("work-*")) if root.is_dir() else ():
                if path.is_dir() and not path.is_symlink() and path.lstat().st_uid == os.getuid():
                    found.setdefault(os.path.realpath(path), path)
        return list(found.values())

    def idle_reason(self, copy: Path) -> str | None:
        """Por qué esta copia no se toca en absoluto, ni sus dependencias."""
        name = copy.name
        if not NAME.fullmatch(name) or name in self.where.keep:
            return "marcada para conservar"
        if any((folder / ".stfolder").exists() for folder in (copy, *copy.parents)):
            return "se sincroniza con otro equipo"
        if name in self.usage()[1]:
            return "en uso ahora"
        if name in self.service_names:
            return "la usa un servicio o un instalador"
        if self.now() - self.chats.get(name, 0) < DEPS_H * 3600:
            return "la usó un chat hace poco"
        real = os.path.realpath(copy) + os.sep
        if any((target + os.sep).startswith(real) and not link.startswith(real) for link, target in self.links.items()):
            return "otra carpeta la enlaza"
        if self.now() - newest(copy, DEPENDENCIES | {".git"}) < DEPS_H * 3600:
            return "cambió hace poco"
        return None

    def copy_reason(self, copy: Path) -> tuple[str | None, list[tuple[Path, set[str]]]]:
        """Por qué no se puede borrar entera, y los repositorios comprobados contra GitHub."""
        checked = []
        if self.now() - max(self.chats.get(copy.name, 0), newest(copy, DEPENDENCIES | {".git"})) < COPY_H * 3600:
            return "se usó en las últimas 24 horas", []
        repos = repositories(copy)
        if not repos:
            return "no tiene repositorio", []
        for repo in repos:
            if reason := unsaved(repo):
                return reason, []
            proven = self.github.published(repo)
            if reason := all_uploaded(repo, proven):
                return reason, []
            checked.append((repo, proven))
        return ("tiene archivos sueltos que no están en GitHub" if loose(copy, repos) else None), checked

    def dependencies(self, copy: Path) -> list[Path]:
        """Carpetas que git ignora, sin nada versionado ni valioso, y que nadie enlaza."""
        out = []
        for folder, entries in walk(copy, DEPENDENCIES | {".git", ".private", "respaldos", "backups", "entrega"}):
            for entry in entries:
                if entry.name not in DEPENDENCIES or not entry.is_dir(follow_symlinks=False):
                    continue
                path = Path(entry.path)
                try:
                    if run(["git", "check-ignore", "-q", entry.name], Path(folder)).returncode or git(Path(folder), "ls-files", "--", entry.name).strip():
                        continue
                    if entry.name in OUTPUTS and valuable(path):
                        continue
                except (Doubt, OSError, subprocess.SubprocessError):
                    continue
                real = os.path.realpath(path) + os.sep
                if not any((target + os.sep).startswith(real) and not link.startswith(str(path) + os.sep) for link, target in self.links.items()):
                    out.append(path)
        return out

    def inspect(self, copy: Path) -> dict[str, Any]:
        """La consulta lenta (GitHub). Lo rápido se repite al borrar."""
        try:
            if reason := self.idle_reason(copy):
                return {"copy": copy, "idle": reason}
        except (Doubt, OSError, subprocess.SubprocessError) as error:
            return {"copy": copy, "idle": str(error) if isinstance(error, Doubt) else "no pude revisarla"}
        try:
            reason, repos = self.copy_reason(copy)
        except (Doubt, OSError, subprocess.SubprocessError) as error:
            reason, repos = (str(error) if re.search("GitHub|worktree", str(error)) else "no pude comprobar que esté todo subido"), []
        return {"copy": copy, "idle": None, "reason": reason, "repos": repos, "at": self.now()}

    def clean_copies(self) -> None:
        self.save(phase="Revisando las copias de trabajo")
        copies = self.copies()
        for copy in copies:
            with suppress(Doubt, OSError):
                self.links.update(links_out(copy))
        for extra in ("Publicador", "BridgeProd", ".local/share"):
            top = self.where.home / extra
            with suppress(OSError):
                for entry in os.scandir(top) if top.is_dir() else ():
                    if entry.is_symlink():
                        self.links[entry.path] = os.path.realpath(entry.path)
        self.save(total=len(copies), done=0)
        with ThreadPoolExecutor(6) as pool:
            for index, found in enumerate(pool.map(self.inspect, copies), 1):
                copy = found["copy"]
                self.save(done=index)
                if found["idle"]:
                    self.keep(copy.name, found["idle"])
                    continue
                if self.late:
                    self.keep(copy.name, "no alcanzó el tiempo")
                    continue
                try:
                    self.usage(fresh=self.now() - (self._seen or (0,))[0] > FRESH_S)
                    if copy.name in self.usage()[1]:
                        self.keep(copy.name, "en uso ahora")
                        continue
                    if found["reason"] is None:
                        self._remove_copy(copy, found["repos"])
                        continue
                    gone = [str(d.relative_to(copy)) for d in self.dependencies(copy) if self.remove(d, "deps", copy.name)]
                    self.keep(copy.name, found["reason"] + (" (borré sólo sus dependencias)" if gone else ""))
                except (Doubt, OSError, subprocess.SubprocessError):
                    self.keep(copy.name, "no pude revisarla")

    def _remove_copy(self, copy: Path, checked: list[tuple[Path, set[str]]]) -> None:
        recipe = [{"repo": str(r.relative_to(copy)), "branch": git(r, "branch", "--show-current").strip(), "commit": git(r, "rev-parse", "HEAD").strip(),
                   "remote": re.sub(r"//[^/@]+@", "//", git(r, "config", "--get-regexp", r"^remote\..*\.url$").split()[1])} for r, _ in checked]

        def again(moved: Path) -> str | None:
            """Ya apartada: lo mismo de antes, con lo que haya en este instante."""
            repos = [moved / r.relative_to(copy) for r, _ in checked]
            if sorted(repositories(moved)) != sorted(repos):
                return "cambió mientras la revisaba"
            for repo, (_, proven) in zip(repos, checked):
                if reason := all_uploaded(repo, proven):
                    return reason
            if loose(moved, repos):
                return "tiene archivos sueltos que no están en GitHub"
            if self.now() - newest(moved, DEPENDENCIES | {".git"}) < COPY_H * 3600:
                return "cambió en las últimas 24 horas"
            text, _ = self.usage(fresh=True)
            return "en uso ahora" if str(moved) in text or copy.name in names_in(text.replace(str(moved), "")) else None

        self.remove(copy, "copies", copy.name, again, repos=recipe)

    # -- todo --------------------------------------------------------------------
    def go(self) -> dict[str, Any]:
        self.save()
        self.note(event="inicio", free_gb=self.report["free_before_gb"])
        try:
            if not self.dry:
                self.recover()
            self.services = read_services(self.where.services)
            self.service_names = names_in(self.services)
            self.usage()
            self.save(phase="Revisando qué usan los chats")
            self.chats = read_chats(self.where.chats, self.now())
            self.save(phase="Borrando cachés")
            self.clean_caches()
            self.save(phase="Borrando temporales")
            self.clean_temp()
            self.clean_copies()
        except Doubt as error:
            return self.finish("failed", f"No seguí: {error}. Lo que no se comprobó, no se borró.")
        except Exception as error:  # Se cuenta qué falló sin volcar rutas ni contenidos.
            self.note(event="error", error=f"{type(error).__name__}: {error}"[:300])
            return self.finish("failed", "Algo falló y paré. Lo que no se comprobó, no se borró.")
        return self.finish("done", "" if any(v["names"] for v in self.kinds.values()) else "No encontré nada seguro para borrar.")

    def finish(self, state: str, message: str) -> dict[str, Any]:
        if not self.dry:
            last = -1.0
            for _ in range(6):  # macOS termina de devolver el espacio un momento después.
                if abs((free := shutil.disk_usage(self.where.disk).free / GB) - last) < .05:
                    break
                last = free
                time.sleep(self.settle)
        self.save(state=state, message=message, phase="", finished_at=self.now())
        self.note(event="fin", state=state, free_before_gb=self.report["free_before_gb"], free_gb=self.report["free_gb"], message=message, kept=self.report["kept"])
        return self.report


# ------------------------------------------------------------------ archivos y candado
def write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(f".{path.name}.{os.getpid()}")
    fresh.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    fresh.replace(path)


def wipe(path: Path) -> None:
    """Borra una carpeta propia aunque tenga subcarpetas de sólo lectura. No sigue enlaces."""
    def unlock(function, target, _error):
        with suppress(OSError):
            os.chmod(os.path.dirname(target), 0o700)
            os.chmod(target, 0o700, follow_symlinks=False) if MAC else None
            function(target)

    shutil.rmtree(path, onerror=unlock) if sys.version_info < (3, 12) else shutil.rmtree(path, onexc=unlock)


def tree_size(path: Path) -> float:
    if path.is_file():
        return path.stat().st_size / GB
    total = 0
    with suppress(Doubt):
        for _, entries in walk(path, set()):
            for entry in entries:
                with suppress(OSError):
                    total += entry.stat(follow_symlinks=False).st_blocks * 512
    return total / GB


class Busy(Exception):
    """Ya hay una limpieza en marcha."""


def lock(state: Path):
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = open(state / "candado", "a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise Busy from None
    return handle


def status(state: Path | None = None) -> dict[str, Any] | None:
    """La limpieza en curso o la última. Si el proceso murió, lo dice: nunca queda «limpiando» para siempre."""
    state = state or places().state
    try:
        data = json.loads((state / "estado.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if data.get("state") == "running" and time.time() - max(data.get("started_at") or 0, data.get("launched_at") or 0) > 15:
        try:
            lock(state).close()
        except Busy:
            return data
        data |= {"state": "failed", "phase": "", "message": "Se cortó antes de terminar. Lo que no se comprobó, no se borró."}
    return data


def main(argv: list[str]) -> int:
    action = argv[0] if argv else ""
    if action == "estado":
        print(json.dumps(status(), ensure_ascii=False, indent=1))
        return 0
    if action not in {"simular", "limpiar"}:
        print(__doc__)
        return 2
    os.nice(10)
    if action == "simular":
        cleaner = Cleaner(dry=True)
        print(json.dumps({**cleaner.go(), "sizes_gb": dict(sorted(cleaner.sizes.items(), key=lambda i: -i[1]))}, ensure_ascii=False, indent=1))
        return 0
    try:
        held = lock(places().state)
    except Busy:
        print("Ya hay una limpieza en marcha.")
        return 3
    with held:
        report = Cleaner(ident=argv[1] if len(argv) > 1 else None).go()
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["state"] == "done" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
