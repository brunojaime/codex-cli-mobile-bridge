"""De quién es cada tema del Equipo: lo decide el proyecto, no quién lo pidió ni de qué fuente vino.

Clientes y enlatados son del Encargado. Cómo trabajamos (SDK, fábrica, Bridge, lo automático, el uso de Claude, las computadoras y lo que toca a
todas las apps) es de la Ingeniera. Ventas y plata no cambian: lo que pide la Vendedora o el Tesorero sigue siendo suyo. Si no está claro se queda
con quien lo pidió: acá no se adivina.

Es la única regla. La usan los lanzamientos, lo automático, las correcciones, la búsqueda, los avisos y los pendientes (docs/duenos.md).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Callable, Iterable

MANAGER, ENGINEER = "encargado", "ingeniera"
SHARED = (MANAGER, ENGINEER)  # Los únicos entre los que se reparte por proyecto.
PLATFORM_FOLDER = "nienfos-platform"

# De la plataforma, con o sin configuración. Se comparan palabras enteras, sin acentos.
PLATFORM = (
    "nienfos platform", "sdk", "bridge", "fabrica de apps", "fabrica de enlatados", "codex cli mobile bridge", "radar tecnologico", "busqueda propia", "regulador de cupo", "lo automatico",
    "lo proactivo", "cola automatica", "uso de claude", "cupo de claude", "las computadoras", "la mac", "la lenovo", "nienfos observa", "nienfos vigia", "todas las apps", "todas las aplicaciones",
    "cada proyecto", "todos los proyectos", "cualquier enlatado", "todos los enlatados", "@nienfos",
)
# Valen cuando se nombran aparte («app»: «plataforma»), no sueltas en una frase: un cliente también tiene una fábrica o arma una plataforma.
PLATFORM_NAMES = ("plataforma", "fabrica", "publicador", "conectores", "radar", "busqueda", "regulador", "computadoras", "mac", "lenovo", "batata", "observa", "vigia", "claude", "equipo")
# Nombres que también son palabras comunes: en una frase cuentan sólo escritos como nombre propio.
_COMMON_UPPER, _COMMON_TITLE = {"sea"}, {"orilla", "polo", "marea", "hebrava"}
_WORD = re.compile(r"@?[^\W_]+")
_ORDER = re.compile(r"^(?:\s|[.:])*(?:pedido(?: explicito)?(?: de bruno)?|orden(?: explicita)?(?: de bruno)?|objetivo)\b\s*:?\s*", re.I)
# «Para Sureste ahora y para todas las futuras»: ya no es de un solo cliente.
_AND_ALL = re.compile(r"\by (?:para|en|de|a) (?:todas|todos|cualquier|cada|las demas|los demas)\b", re.I)
HEAD = 240


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))


def _tokens(text: str) -> list[tuple[str, str, int, str]]:
    """(palabra sin acentos ni mayúsculas, como estaba escrita, dónde termina, qué signo le sigue)."""
    folded = _fold(text)
    return [(m.group().lower(), m.group(), m.end(), folded[m.end():].lstrip()[:1]) for m in _WORD.finditer(folded)]


def head(text: str) -> str:
    """De qué trata un pedido: su primera frase, sin «OBJETIVO (orden explícita de Bruno…):». Lo que nombra más abajo es contexto."""
    out = _fold(text)[:4000]
    for _ in range(3):  # Paréntesis dentro de paréntesis.
        out = re.sub(r"\([^()]*\)", " ", out)
    at = re.search(r"\bOBJETIVO\b", out[:600])
    out = out[at.start():] if at else out
    while (cut := _ORDER.sub("", out, count=1)) != out:
        out = cut
    return re.split(r"(?<=[.;?!])\s|\n", re.sub(r"^[\s.:;,)]+", "", out), maxsplit=1)[0][:HEAD]


class Owners:
    """``config``: {"clientes": {nombre: [otros nombres]}, "enlatados": {…}, "plataforma": [nombres]}. ``folders``: las carpetas de los proyectos."""

    def __init__(self, config: Callable[[], dict] = dict, folders: Callable[[], Iterable[str]] = tuple, platform: str = PLATFORM_FOLDER) -> None:
        self._config, self._folders, self._platform = config, folders, platform

    def use_folders(self, folders: Callable[[], Iterable[str]]) -> None:
        self._folders = folders

    # -- la lista -------------------------------------------------------------------
    def _listed(self) -> tuple[list[tuple[str, ...]], list[tuple[str, ...]]]:
        """(nombres de clientes y enlatados, nombres de la plataforma)."""
        config = self._config()
        config = config if isinstance(config, dict) else {}
        theirs, ours = [], list(PLATFORM)
        for kind in ("clientes", "enlatados"):
            section = config.get(kind)
            for name, others in (section.items() if isinstance(section, dict) else ()):
                theirs += [name, *(others if isinstance(others, list) else [])]
        extra = config.get("plataforma")
        ours += [n for n in extra if isinstance(n, str)] if isinstance(extra, list) else []
        theirs += [f for f in self._folders() if self._own_folder(f)]
        keys = lambda names: sorted({tuple(t[0] for t in _tokens(str(n))) for n in names} - {()})  # noqa: E731
        mine = keys(ours)
        return [k for k in keys(theirs) if k not in mine], mine

    def _own_folder(self, name: str) -> bool:
        """La carpeta propia de un cliente o enlatado. Las internas (nienfos-…) no dicen nada por sí solas."""
        return bool(name) and name != self._platform and not re.match(r"nienfos\b|work-|\.|entregas-|sync-", name.lower())

    @staticmethod
    def _hits(tokens: list[tuple[str, str, int, str]], keys: list[tuple[str, ...]], *, prose: bool) -> list[tuple[int, int]]:
        found = []
        for key in keys:
            for i in range(len(tokens) - len(key) + 1):
                if tuple(t[0] for t in tokens[i:i + len(key)]) != key:
                    continue
                written = tokens[i][1]
                named = tokens[i][3] in (":", "(", "-")  # «sea: 3 errores», «sea (dev)», «sea-dev».
                if prose and not named and len(key) == 1 and (key[0] in _COMMON_UPPER and not written.isupper() or key[0] in _COMMON_TITLE and written.islower()):
                    continue
                found.append((i, i + len(key)))
        return sorted(found)

    def names(self, text: str) -> str:
        """El primer cliente o enlatado que nombra un texto; vacío si no nombra a ninguno. Mira el texto entero: decide si puede salir de esta máquina."""
        tokens = _tokens(text or "")
        hits = self._hits(tokens, self._listed()[0], prose=True)
        return " ".join(t[1] for t in tokens[slice(*hits[0])]) if hits else ""

    # -- decidir --------------------------------------------------------------------
    def of_name(self, name: str | None) -> str | None:
        """El dueño de una app o un cliente nombrado aparte («peluquerias-dev», «sureste.nienfos.com»)."""
        tokens = _tokens(name or "")
        if not tokens:
            return None
        theirs, ours = self._listed()
        if self._hits(tokens, theirs, prose=False) or tokens[0][0] == "enlatado" and len(tokens) > 1:
            return MANAGER
        return ENGINEER if self._hits(tokens, [*ours, *((n,) for n in PLATFORM_NAMES)], prose=False) else None

    def of_folder(self, folder: str | None) -> str | None:
        if not folder or not self._own_folder(folder) or folder not in set(self._folders()):
            return None
        return MANAGER if self.of_name(folder) != ENGINEER else ENGINEER

    def of_text(self, text: str | None) -> str | None:
        """El dueño según de qué trata el pedido. Si nombra a un cliente y a la plataforma, gana el que encabeza («en Sureste, …»)."""
        about = head(text or "")
        tokens = _tokens(about)
        theirs, ours = self._listed()
        client, platform = self._hits(tokens, theirs, prose=True), self._hits(tokens, ours, prose=True)
        if client and platform:
            start, end = client[0]
            opens = start <= 2 and start < platform[0][0] and re.match(r"\s*[,:]", _fold(about)[tokens[end - 1][2]:])
            return MANAGER if opens else None
        if client:
            return None if _AND_ALL.search(about) else MANAGER
        return ENGINEER if platform else None

    def owner(self, role: str, *, folder: str | None = None, app: str | None = None, text: str | None = None) -> str:
        """Manda la carpeta propia; si no, la app que se dijo; si no, de qué trata el pedido. Sin nada claro, sigue siendo de ``role``."""
        if role not in SHARED:
            return role
        return self.of_folder(folder) or self.of_name(app) or self.of_text(text) or role

    def of_news(self, role: str, *, app: str | None = None, title: str = "") -> str:
        """Una novedad. Lo que escribió otra persona no la lleva a la Ingeniera aunque diga «fábrica»: para eso tiene que venir de una app nuestra."""
        if role not in SHARED:
            return role
        named = self.of_name(app)
        return named or (MANAGER if self.of_text(title) == MANAGER else role)
