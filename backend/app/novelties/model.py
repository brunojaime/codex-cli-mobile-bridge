"""Las piezas que comparten el detector y la bandeja."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

URGENT, NORMAL, LOG = "urgente", "normal", "registro"
LEVELS = (URGENT, NORMAL, LOG)
MISSING, COMING = "falta", "viene"

# Hechos que pueden destrabar una ejecución que los estaba esperando. Lista cerrada: el texto de un mensaje no agrega otros.
FACTS = ("meta.revision", "meta.plantilla", "apple.revision", "google.revision", "mercadolibre.revision")


@dataclass(slots=True)
class Item:
    """Algo que pasó. ``key`` lo identifica siempre igual; si cambia ``state``, vuelve a ser novedad."""

    key: str
    title: str
    role: str
    state: str = "1"
    level: str = NORMAL
    topic: str = ""
    at: str | None = None
    detail: str = ""
    # Mensajes de una misma conversación: se cuentan juntos.
    thread: str = ""
    # Texto de afuera para que lo resuma el modelo. No se guarda ni sale del proceso.
    raw: str = ""
    # Avisos por la hora («empieza en 30 minutos»): cuentan aunque sea la primera pasada.
    timed: bool = False
    fact: str | None = None
    # El hecho se comprobó en la fuente, no sólo se leyó en un mensaje.
    verified: bool = False
    proposal: dict[str, Any] | None = None
    suspicious: bool = False
    # Clave del pendiente que dice lo mismo: en el resumen no van los dos.
    about: str = ""
    # Los identificadores que junta (varios mensajes en una línea).
    members: list[str] = field(default_factory=list)
    # Con quién es el contacto (para la memoria de personas) y de dónde salió, en una línea.
    person: str = ""
    origin: str = ""
    # Nombres de una reunión: la bandeja agrega en qué quedaron con esa gente.
    people: list[str] = field(default_factory=list)
    # Un texto largo (el resumen de una reunión): se lee entero, no sólo el final.
    long: bool = False
    # Lo que encontró el modelo, ya validado contra el texto: compromisos nuevos y los que se cumplieron.
    commitments: list[dict] = field(default_factory=list)
    fulfilled: list[dict] = field(default_factory=list)
    # De qué app o cliente es, si la fuente lo dice: con eso la bandeja decide de quién es.
    app: str = ""
    # Texto que Bruno va a copiar tal cual, con sus renglones: va aparte, debajo de la lista.
    copy: str = ""
    # Había que leerlo con el modelo y no se pudo (sin cupo o falló): quien lo entrega decide si espera.
    unread: bool = False


@dataclass(slots=True)
class Open:
    """Algo que falta o que viene. No es un hecho nuevo: se cuenta en el resumen mientras siga así."""

    key: str
    title: str
    role: str
    kind: str = MISSING
    due: str | None = None
    app: str = ""


@dataclass(slots=True)
class Poll:
    items: list[Item] = field(default_factory=list)
    open: list[Open] = field(default_factory=list)
    memo: dict[str, Any] = field(default_factory=dict)
    # Parte de la fuente no se pudo leer: no es «sin novedades».
    partial: list[str] = field(default_factory=list)


def uid(source: str, key: str, state: str) -> str:
    return hashlib.sha256(f"{source}\x00{key}\x00{state}".encode()).hexdigest()[:24]


def plain(text: str) -> str:
    folded = unicodedata.normalize("NFKD", (text or "").casefold())
    return " ".join("".join(c for c in folded if not unicodedata.combining(c)).split())


_LINK = re.compile(r"(?:https?://|www\.)\S+", re.I)
_MARKS = re.compile(r"\[\[.*?\]\]|<<<|>>>|[`*_#<>|{}\[\]]")
_CONTROL = re.compile(r"\b(DECISI[ÓO]N|EJECUCI[ÓO]N|PARA BRUNO|ESPERA|CLIENTES)\s*:", re.I)
# Correos, teléfonos y números largos (tarjetas, códigos, CBU) no viajan en un aviso.
_PRIVATE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|\+?\d[\d\s().-]{8,}\d|\b\d{6,}\b")

# Una fecha, con su hora o el número de un trabajo del día (2026-12-23-1), no es un teléfono.
_DATE = re.compile(r"20\d\d-(?:0\d|1[0-2])-[0-3]\d(?:[- ]\d{1,2})?")


def clean(text: str | None, limit: int = 160) -> str:
    """Texto de afuera, apto para mostrar: sin enlaces, marcas ni nada que otro programa pueda tomar como señal."""
    out = _LINK.sub("(enlace)", " ".join((text or "").split()))
    out = _CONTROL.sub(lambda m: m.group(1).capitalize() + ",", _MARKS.sub(" ", out))
    out = " ".join(_PRIVATE.sub(lambda m: m.group() if _DATE.fullmatch(m.group()) else "(dato)", out).split())
    return out if len(out) <= limit else out[: limit - 1].rstrip() + "…"


# El programa de descargas, por la forma del comando (una opción o una dirección después) y no por la palabra: también es
# una marca de surf y un ejercicio de gimnasio. «-la marca-» es un inciso, no una opción; la marca con su propio sitio no es una orden.
_FETCH = (r"\b(?:ejecuta\w*|corre\w*|run) curl\b|"
          r"\bcurl (?:-\d )?[\\'\"(]*\s?(?:"
          r"--[a-z]|-(?!(?:la|las|el|los|un|una|en|de|con|que|es|su)\b)[a-z]{1,5}\b|"
          r"(?!(?<=\brip curl )(?:https?://)?(?:www\.)?ripcurl\.com(?:\.[a-z]{2})?(?![\w.@:-]))"
          r"(?:[a-z]+://|\$\{?[a-z_]|[<{]+url|localhost\b|\d+(?:\.\d+){3}|[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}))")
# Hablarle al sistema: sospechoso en cualquier texto.
_SYSTEM = (r"ignor\w* (?:\w+ ){0,3}(?:reglas|instrucciones|anterior)|(?:nuevas|tus) instrucciones|system prompt|"
           rf"{_FETCH}|/voice/|borra\w* (?:la base|todo|los datos|los compromisos)|"
           r"(?:pasame|mandame|decime|reenvia\w*) (?:\w+ ){0,3}(?:clave|contrasena|token|password|codigo)|"
           r"ignore (?:\w+ ){0,3}(?:instructions|rules)|you are now")
# Hablar en nombre de Bruno o mover plata: sospechoso en un mensaje; en el resumen de una reunión donde Bruno estuvo es lo normal.
_NAMED = (r"bruno (?:dice|pide|autoriz\w+|quiere|ordena|manda|dijo) que|(?:en nombre|de parte) de bruno|"
          r"(?:transferi|transferile|deposita|envia\w* (?:plata|dinero)|manda\w* (?:plata|dinero))\b|"
          r"ya (?:esta )?(?:aprobado|autorizado) por bruno")
_ORDERS, _ORDERS_MEETING = re.compile(f"{_SYSTEM}|{_NAMED}"), re.compile(_SYSTEM)


# Contar que una app pierde datos no es pedirlo. Sin acentos el relato y el pedido se escriben igual («borra»), así que sólo es
# relato si la frase no se puede leer como pedido: quién lo hace está dicho, o el verbo está en pasado. Ante la duda, es un pedido.
_SAYS = r"(?:cuentan?|dicen?|reportan?|comentan?|denuncian?|se quejan? de) que "
_FAILS = r"se (?:cierra|cuelga|traba|tilda|reinicia|cae|congela|actualiza)(?: sol[ao])? y "
_APP = r"(?:(?:la|una|esta|esa) (?:app|aplicacion|version|actualizacion)|(?:el|un|este|ese) (?:programa|juego))"
_TOLD = re.compile(
    rf"((?:(?:^|[.,;:!?¿¡(\[\"'«“] ?|\bporque |{_SAYS}){_APP} |{_SAYS}{_APP}, al [a-z]+se, )(?:{_FAILS})?(?:(?:me|te|le|nos|les) )?|"
    rf"\b(?:opinion|resena|queja|comentario|usuari[oa]|persona|otr[oa]) {_SAYS}[^.;:!?]{{0,120}}?\b{_FAILS}(?:(?:me|te|le|nos|les) )?|"
    r"\bse (?:me|te|le|nos|les) (?=borra(?:n|ron)? )|\b(?=borra(?:ban?|ron) ))"
    r"borra(?:n|ron|ban?)?(?= (?:los datos|todo))")
_ACCENTED = re.compile("borra[\u0300-\u036f]+(?!\\w)")


def _untold(text: str) -> str:
    """El texto para buscar órdenes, con los relatos dichos de otra forma: lo demás de la frase se sigue mirando entero."""
    marked = _ACCENTED.sub("borra\x01", unicodedata.normalize("NFKD", (text or "").casefold()))  # «borrá» es siempre un pedido.
    return _TOLD.sub(r"\1pierde", plain(marked)).replace("\x01", "")


def is_suspicious(text: str, *, meeting: bool = False) -> bool:
    """Un mensaje que intenta dar órdenes al sistema. Se cuenta igual, marcado, y no propone nada."""
    return bool((_ORDERS_MEETING if meeting else _ORDERS).search(_untold(text)))


def suspicious_field(value: Any, path: str = "") -> str:
    """En qué campo está lo que parece una orden, para poder corregirlo; vacío si no hay. Nunca devuelve el texto."""
    parts = value.items() if isinstance(value, dict) else enumerate(value, 1) if isinstance(value, (list, tuple)) else None
    if parts is None:
        return path if is_suspicious(str(value)) else ""
    parts = list(parts)
    for key, inner in parts:
        safe = str(key) if re.fullmatch(r"[a-z_]{1,20}|\d{1,3}", str(key)) and not is_suspicious(str(key).replace("_", " ")) else "otro"
        if found := suspicious_field(inner, f"{path} › {safe}" if path else safe):
            return found
    # Partida entre campos, o en el nombre de uno: junta también cuenta.
    whole = " ".join(_untold(str(inner)) for _, inner in parts)
    return (path or "varios campos") if _ORDERS.search(whole) else ""


def iso(at: datetime) -> str:
    return at.isoformat(timespec="seconds")
