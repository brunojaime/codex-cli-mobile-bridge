"""El lugar en disco de las ejecuciones: dónde arrancan cuando falta y qué se borra cuando terminan (docs/espacio.md).

- **Al arrancar.** Con lugar, acá, como siempre. Con poco, lo que no necesita esta máquina va a otra de la flota que tenga margen; si
  ninguna puede, la orden queda anotada con el motivo y se vuelve a mirar sola. Nunca se pierde ni sale dos veces.
- **Lo automático** (docs/presupuesto.md) usa el mismo camino aunque acá haya lugar: lo elige el regulador, con ``choose(automatic=…)``.
- **Al terminar.** `nienfos-respaldo terminar` borra las copias de ese chat, sólo si está todo en GitHub y nadie más las usa. Las
  condiciones son de ese programa: acá sólo se lo llama.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from typing import Callable, Iterable

from backend.app.application.services import fleet_service as fs

log = logging.getLogger(__name__)

LOW_GB = 15         # Con menos que esto libre, lo nuevo no arranca acá.
SPARE_GB = 25       # Lo que tiene que tener libre la otra: cada trabajo clona y compila.
AT_ONCE = 1         # Cuántas ejecuciones mandadas desde acá corren a la vez en cada una…
MORE_AT_ONCE = {"lenovo": 2}
STALE_SECONDS = 300
PART = 9000         # La otra acepta mensajes de hasta 10.000 letras.
READINGS = "~/.local/state/equipos-20261224/estado.json"

# Lo que sólo se puede hacer en esta máquina: iPhone, firma, simuladores y el Bridge que corre acá.
ONLY_HERE = re.compile(
    r"\b(?:iphone|ipad|ios|xcode|testflight|app ?store|apple|simulador(?:es)?|emulador(?:es)?|firma(?:r|do|da)?|mac|macos|launchd|launchagents?|"
    r"bridge ?prod|equipo-prueba)\b")
_LOCAL = re.compile(r"http://(?:127\.0\.0\.1|localhost):8000\b")
_PATH = re.compile(r"(?:~|/Users/[\w.-]+|/home/[\w.-]+)/[\w./@+-]+")


class Rejected(Exception):
    """No entró y es seguro que no corre: se puede elegir otra vez."""


class Unsure(Exception):
    """No se sabe si entró: se repite lo mismo, a la misma máquina."""


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", (text or "").lower()) if not unicodedata.combining(c))


def _gb(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


class Placement:
    def __init__(
        self,
        *,
        fleet: Callable[[], tuple[dict[str, dict], dict, str | None]],
        team: Callable[[str], object | None],
        config: Callable[[], dict] = dict,
        free_gb: Callable[[], float] = lambda: shutil.disk_usage(Path.home()).free / 1e9,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        home: Path | None = None,
    ) -> None:
        self._fleet, self._team, self._config, self._free_gb, self._now = fleet, team, config, free_gb, now
        self._home = home or Path.home()

    # -- ¿acá? ---------------------------------------------------------------------
    def short(self, asked: str) -> str:
        """Por qué ``asked`` no puede arrancar acá ahora. Vacío si puede. No sale a la red."""
        config = self._config()
        if config.get("activo") is False:
            return ""
        free, low = self._free_gb(), config.get("poco_gb", LOW_GB)
        if free >= low or self.only_here(asked):
            return ""
        return f"en esta máquina quedan {_gb(free)} GB libres y hacen falta {low:g}"

    def only_here(self, asked: str) -> bool:
        if ONLY_HERE.search(_plain(asked)):
            return True
        # Una ruta que existe acá y no viaja con los proyectos: la otra máquina no la tiene.
        hosts, _, me = self._fleet()
        root = Path((hosts.get(me or "") or {}).get("projects_root") or self._home / "Projects")
        for raw in _PATH.findall(asked or ""):
            path = Path(str(self._home) + raw[1:] if raw.startswith("~") else raw.rstrip("."))
            inside = path.is_relative_to(root) and path != root
            if inside and not path.relative_to(root).parts[0].startswith("work-"):
                continue
            if path.is_relative_to(self._home) and path != root and path.exists():
                return True
        return False

    # -- ¿en cuál? -----------------------------------------------------------------
    @property
    def on(self) -> bool:
        return self._config().get("activo") is not False

    def choose(self, workspace: str, running: dict[str, int], *, automatic: set[str] | None = None) -> tuple[str | None, str]:
        """(máquina, "") o (None, por qué ninguna puede). ``automatic``: es un trabajo del regulador y sólo valen ésas; donde entran dos o
        más deja un lugar libre para lo que mande Bruno."""
        config = self._config()
        hosts, fleet, me = self._fleet()
        limits = config.get("equipos") or {}
        readings, why = self._readings(config), []
        most = lambda name: limits.get(name, MORE_AT_ONCE.get(name, AT_ONCE))  # noqa: E731
        names = fleet.get("order") or []
        for name in names if automatic is None else sorted(names, key=lambda n: -(most(n) or 0)):  # Lo automático, primero donde entra más: la otra queda para Bruno.
            limit = most(name)
            if name == me or name not in hosts or not limit or automatic is not None and name not in automatic:
                continue
            if automatic is not None:
                limit = max(1, limit - 1)
            label, seen = fs.label(hosts, name), readings.get(name)
            if seen is None:
                why.append(f"no sé cómo está la {label}")
            elif not seen.get("responde"):
                why.append(f"la {label} no responde")
            elif running.get(name, 0) >= limit:
                why.append(f"la {label} ya tiene lo que puede llevar")
            elif not seen.get("margen"):
                why.append(f"la {label} está cargada")
            elif (seen.get("disco_libre_gb") or 0) < config.get("margen_gb", SPARE_GB):
                why.append(f"la {label} también tiene poco lugar")
            else:
                try:
                    team = self._team(name)
                    if team is not None and team.has_folder(self._there(hosts, me, name, workspace)):
                        return name, ""
                    why.append(f"la {label} no tiene la carpeta del proyecto")
                except fs.FleetHttpError:
                    why.append(f"la {label} no responde")
        return None, "; ".join(why) or "no hay otra máquina configurada"

    def _readings(self, config: dict) -> dict[str, dict]:
        """Lo último que se midió de cada una. Un dato viejo es no saber."""
        try:
            found = json.loads(Path(config.get("estado") or READINGS).expanduser().read_text())["equipos"]
            return {n: r for n, r in found.items()
                    if 0 <= (self._now() - datetime.fromisoformat(r["hora"])).total_seconds() + 60 <= STALE_SECONDS + 60}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    @staticmethod
    def _there(hosts: dict, me: str | None, name: str, path: str) -> str:
        return fs.map_path(path, (hosts.get(me or "") or {}).get("projects_root"), (hosts.get(name) or {}).get("projects_root"))

    def addresses(self, name: str) -> set[str]:
        """Desde qué direcciones de la red privada llama esa máquina: la de su Bridge y las de ``llama_desde`` en la flota, si sale por otra."""
        host = self._fleet()[0].get(name) or {}
        return {a for a in (urlsplit(host.get("tailnet_bridge") or "").hostname, *(host.get("llama_desde") or [])) if a}

    def label(self, name: str) -> str:
        return fs.label(self._fleet()[0], name)

    # -- mandarla --------------------------------------------------------------------
    def send(self, name: str, *, key: str, title: str, workspace: str, text: str, session: str | None, opened: Callable[[str], None],
             automatic: bool = False) -> tuple[str, str]:
        """La deja en la otra máquina y devuelve (chat, envío a seguir). Repetirlo con la misma ``key`` no la corre dos veces."""
        team = self._team(name)
        if team is None:
            raise Rejected("ya no está configurada")
        hosts, _, me = self._fleet()
        there = self._there(hosts, me, name, workspace)
        if session is None:
            try:
                session = team.open_chat(title[:120], there)
            except fs.FleetHttpError as exc:  # A lo sumo quedó un chat vacío: no corre nada.
                raise Rejected(str(exc)) from None
            opened(session)
        root, their_root = (hosts.get(me or "") or {}).get("projects_root"), (hosts.get(name) or {}).get("projects_root")
        if automatic:
            where, text = self._about_there(hosts, me, name, text)
        else:
            where = (f"Esta ejecución la mandó el Equipo desde la {fs.label(hosts, me)} porque allá falta lugar en el disco. Corre acá, en la "
                     f"{fs.label(hosts, name)}: lo que diga {root}/… acá está en {their_root}/…, y otras rutas de la {fs.label(hosts, me)} no existen. "
                     "La dirección http://127.0.0.1:8000/voice/fallas no sirve desde acá: una falla clara de otra app contala al final, en una línea.\n\n")
        parts = _split(where + text)
        for number, part in enumerate(parts, 1):
            submission = f"ejecucion-{key}" + (f"-{number}" if len(parts) > 1 else "")
            if len(parts) > 1:
                part = f"(Parte {number} de {len(parts)} de un solo pedido. " + (
                    "Todavía no empieces: contestá sólo «listo» y esperá la que sigue.)\n\n" if number < len(parts) else "Con ésta está completo: hacelo.)\n\n") + part
            self._deliver(team, submission, session, part, last=number == len(parts))
        return session, submission

    @staticmethod
    def _about_there(hosts: dict, me: str | None, name: str, text: str) -> tuple[str, str]:
        """Lo que cambia para un trabajo del regulador que corre en ``name``, y el pedido con las direcciones que sirven desde allá."""
        mine, their, here, there = hosts.get(me or "") or {}, hosts.get(name) or {}, fs.label(hosts, me), fs.label(hosts, name)
        where = (f"Este trabajo corre en la {there} para no cargar la {here}: lo que diga {mine.get('projects_root')}/… acá está en {their.get('projects_root')}/…, y otras "
                 f"rutas de la {here} no existen. Suites y compilaciones, con «pesado» adelante: esta máquina tiene topes.")
        if url := (mine.get("tailnet_bridge") or "").rstrip("/"):
            text = _LOCAL.sub(url, text)
            proxy = f" y a curl sumale --socks5-hostname {their['socks5']}" if their.get("socks5") else ""
            where += f" El Bridge del Equipo quedó en la {here}: usá su dirección ({url}) sólo para lo que nombra este pedido{proxy}."
        return where + "\n\n", text

    # -- frenarla y retomarla (sólo el regulador) --------------------------------------
    def stop(self, name: str, submission: str) -> bool:
        """``True`` sólo si allá quedó frenada. Si terminó justo antes o no se sabe, sigue contando como corriendo."""
        team = self._team(name)
        try:
            receipt = team.delivery(submission) if team is not None else {}
            if receipt.get("state") != "accepted" or not receipt.get("job"):
                return False
            return team.cancel(receipt["job"]["job_id"]) not in {"completed", "failed"}
        except fs.FleetHttpError:
            return False

    def resume(self, name: str, *, key: str, session: str, text: str) -> None:
        """Le escribe al mismo chat de allá. ``Rejected``: no entró. ``Unsure``: pudo haber entrado, y repetirlo con la misma ``key`` no lo duplica."""
        team = self._team(name)
        if team is None:
            raise Rejected("ya no está configurada")
        self._deliver(team, key, session, text, last=True)

    @staticmethod
    def _deliver(team, submission: str, session: str, text: str, *, last: bool) -> None:
        try:
            receipt = team.deliver(submission, session, text)
            if receipt["state"] == "failed":  # Falló antes de entrar: es seguro repetir.
                receipt = team.retry(submission)
        except fs.FleetHttpError as exc:
            if exc.status is None or exc.status >= 500:
                raise Unsure(str(exc)) from None
            raise Rejected(str(exc)) from None
        if receipt["state"] in {"failed", "discarded"}:
            raise Rejected(receipt.get("error") or "no entró")
        if not last and receipt["state"] != "accepted":
            raise Unsure("la primera parte todavía no entró")


def _split(text: str) -> list[str]:
    """En pedazos que entren, cortando entre renglones."""
    parts = []
    while len(text) > PART:
        cut = text.rfind("\n", PART // 2, PART) + 1 or PART
        parts.append(text[:cut])
        text = text[cut:]
    return [*parts, text]


# -- al terminar -----------------------------------------------------------------
COMMAND = "~/.local/bin/nienfos-respaldo"
WAITS = (60, 600)   # El agente tarda en salir del todo, y mientras tanto su copia figura en uso.


def close_copies(chat: str, *, run: Callable[..., subprocess.CompletedProcess] = subprocess.run, sleep: Callable[[float], None] = time.sleep,
                 waits: Iterable[float] = WAITS, command: str = COMMAND) -> dict | None:
    """Borra las copias de trabajo que creó ese chat. Lo que no se pueda queda para la limpieza de la noche. ``None``: no se pudo pedir."""
    program = Path(command).expanduser()
    if not chat or not program.exists():
        return None
    result = None
    for wait in waits:
        sleep(wait)
        try:
            done = run([str(program), "terminar", "--chat", chat], capture_output=True, text=True, timeout=3600, cwd=Path.home())
            if done.returncode not in (0, 1):  # Una versión anterior no conoce la orden.
                return result
            result = json.loads(done.stdout)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            log.warning("no pude cerrar las copias de un trabajo: %s", type(exc).__name__)
            return result
        if not any("en uso" in why for why in (result.get("quedan") or {}).values()):
            break
    if result and result.get("copias"):
        log.warning("copias del trabajo terminado: borradas %s; quedan %s", result.get("borradas"), result.get("quedan"))
    return result
