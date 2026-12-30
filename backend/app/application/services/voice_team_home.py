"""Un solo Equipo: en qué máquina vive y qué trae de las otras.

Cada Bridge declara si es la casa de Equipo (`GET /voice/team`). Se configura en
el registro local de la flota (`~/.config/codex-bridge/flota.json`):

    "fleet": {"team_host": "mac", "team_sources": ["lenovo"], …}

La casa lee de cada ``team_sources`` los pendientes y las charlas de sus roles.
Lo que corre allá sigue corriendo allá: acá sólo se ve y se contesta. De los
otros equipos se lee por la API; lo único que se les escribe es la respuesta de
Bruno al chat de la ejecución y la marca de «visto» de un resultado.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

from backend.app.application.services import fleet_service as fs
from backend.app.application.services.voice_delegation_service import ANSWER_WITHIN, UNANSWERED

logger = logging.getLogger(__name__)

CHATS_EVERY_SECONDS = 60.0
CHAT_LINES = 40
STALE_AFTER_SECONDS = 120.0
SEND_WAIT_SECONDS = 12.0
MESSAGE_LIMIT = 10000
ANSWER_WITHIN_SECONDS = ANSWER_WITHIN.total_seconds()


def team_declaration() -> dict[str, Any]:
    """¿Equipo vive en este Bridge? Sin flota, un Bridge solo es su propia casa."""
    try:
        hosts, fleet = fs.load_config()
        me = fs.self_host(hosts)
    except (OSError, ValueError, KeyError):
        return {"home": True, "host": None, "label": None, "home_host": None, "home_label": None}
    home = fleet.get("team_host") or next(iter(fleet.get("order") or []), None)
    return {
        "home": me is not None and me == home,
        "host": me,
        "label": fs.label(hosts, me) if me else None,
        "home_host": home,
        "home_label": fs.label(hosts, home) if home else None,
    }


def team_sources() -> list["RemoteTeam"]:
    """Los equipos cuyos pendientes trae esta casa (ninguno si no es la casa)."""
    if not team_declaration()["home"]:
        return []
    try:
        hosts, fleet = fs.load_config()
    except (OSError, ValueError, KeyError):
        return []
    me = fs.self_host(hosts)
    sources = []
    for name in fleet.get("team_sources") or []:
        url = fs.remote_url(hosts.get(name) or {})
        if url and name != me:
            sources.append(RemoteTeam(name, fs.label(hosts, name), url))
    return sources


def remote_team(name: str) -> "RemoteTeam | None":
    """Cualquier otra máquina de la flota, sea o no de las que traen pendientes."""
    try:
        hosts, _ = fs.load_config()
        url = fs.remote_url(hosts.get(name) or {})
        return RemoteTeam(name, fs.label(hosts, name), url) if url and name != fs.self_host(hosts) else None
    except (OSError, ValueError, KeyError):
        return None


class RemoteTeam:
    """La API de Equipo de otro Bridge."""

    def __init__(self, host: str, label: str, url: str, *, timeout: float = 8.0) -> None:
        self.host = host
        self.label = label
        self._url = url.rstrip("/")
        self._timeout = timeout

    def has_folder(self, path: str) -> bool:
        found = fs.http_json("GET", f"{self._url}/fleet/path?path={urllib.parse.quote(path)}", timeout=self._timeout)
        return bool((found or {}).get("exists"))

    def open_chat(self, title: str, workspace_path: str) -> str:
        return self._call("POST", "/sessions", payload={"title": title, "workspace_path": workspace_path})["id"]

    def _call(self, method: str, path: str, form: dict[str, str] | None = None, *, payload: dict | None = None) -> Any:
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        headers = {}
        if payload is not None:
            data, headers = json.dumps(payload, ensure_ascii=False).encode(), {"Content-Type": "application/json"}
        request = urllib.request.Request(self._url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode(errors="ignore")
            raise fs.FleetHttpError(f"HTTP {exc.code} {detail}", exc.code) from None
        except (OSError, ValueError) as exc:
            raise fs.FleetHttpError(str(exc)) from None

    def board(self) -> list[dict]:
        return self._call("GET", "/voice/board")["items"]

    def results(self, *, include_seen: bool = False) -> list[dict]:
        return self._call("GET", "/voice/results" + ("?all=true" if include_seen else ""))["items"]

    def chats(self) -> dict[str, list[dict]]:
        return self._call("GET", f"/voice/history?limit={CHAT_LINES}")["roles"]

    def mark_seen(self, result_id: str) -> None:
        self._call("POST", f"/voice/results/{urllib.parse.quote(result_id)}/seen", {})

    def deliver(self, submission_id: str, session_id: str, text: str) -> dict:
        """Entrega idempotente: el mismo ``submission_id`` nunca corre dos veces."""
        payload = {
            "kind": "text", "message": text, "session_id": session_id,
            "conversation_key": session_id,
        }
        return self._call("POST", f"/message-outbox/{submission_id}",
                          {"payload_json": json.dumps(payload, ensure_ascii=False)})

    def delivery(self, submission_id: str) -> dict:
        return self._call("GET", f"/message-outbox/{submission_id}")

    def retry(self, submission_id: str) -> dict:
        return self._call("POST", f"/message-outbox/{submission_id}/retry", {})

    def waiting(self) -> list[dict]:
        """Lo que espera a Bruno en esa máquina."""
        return [run for run in self._call("GET", "/runs/overview")["runs"] if run.get("pending")]

    def informed(self) -> list[dict]:
        """Lo que allá siguió sin que nadie contestara."""
        return self._call("GET", "/voice/permissions")["informados"]

    def answer(self, job_id: str, request_id: str, decision: dict) -> bool:
        quote = urllib.parse.quote
        try:
            self._call("POST", f"/jobs/{quote(job_id, safe='')}/interactions/{quote(request_id, safe='')}", payload=decision)
        except fs.FleetHttpError as exc:
            if exc.status in {404, 409}:
                return False
            if exc.status is None:
                raise ValueError(f"La {self.label} no responde: no sé si le llegó. Mirá de nuevo en un momento.") from None
            raise ValueError(f"La {self.label} no aceptó la respuesta.") from None
        return True

    def cancel(self, job_id: str) -> str:
        """Lo frena y dice cómo quedó."""
        return self._call("POST", f"/jobs/{urllib.parse.quote(job_id, safe='')}/cancel", {})["status"]

    def job(self, job_id: str) -> dict:
        return self._call("GET", f"/response/{urllib.parse.quote(job_id)}")


class SentThere:
    """Lo que piden las ejecuciones mandadas desde acá, en una máquina de la que no se trae nada más."""

    def __init__(self, team: RemoteTeam, sessions: set[str]) -> None:
        self.host, self.label, self._team, self._sessions = team.host, team.label, team, sessions

    def waiting(self) -> list[dict]:
        return [run for run in self._team.waiting() if run.get("session_id") in self._sessions]

    def answer(self, job_id: str, request_id: str, decision: dict) -> bool:
        return self._team.answer(job_id, request_id, decision)


class TeamSourceSync:
    """Trae a la casa los pendientes y las charlas de los otros equipos."""

    def __init__(
        self,
        *,
        delegation,
        voice,
        sources: Callable[[], list[RemoteTeam]] = team_sources,
        adoptions: Callable[[], list[dict]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        other: Callable[[str], RemoteTeam | None] = remote_team,
    ) -> None:
        self._other = other
        self._asked: dict[tuple[str, str, str], float] = {}
        self._delegation = delegation
        self._voice = voice
        self._sources = sources
        self._adoptions = adoptions or _local_adoptions
        self._clock = clock
        self._sleep = sleep
        self._chats_at: dict[str, float] = {}
        self._offline: set[str] = set()
        self._read_at: dict[str, datetime] = {}
        delegation.attach_remote(self.send)

    def run(self) -> None:
        """Una pasada. Un equipo sin conexión no toca lo que ya se trajo."""
        sources = self._sources()
        for team in [*sources, *self._elsewhere(sources)]:
            try:
                if team in sources:
                    self._sync(team)
                else:
                    self._follow_deliveries(team)
                self._offline.discard(team.host)
                self._read_at[team.host] = datetime.now(timezone.utc)
            except fs.FleetHttpError as exc:
                if team.host not in self._offline:
                    self._offline.add(team.host)
                    logger.warning("equipo: %s no responde (%s)", team.label, exc)

    def _elsewhere(self, sources: list[RemoteTeam]) -> list[RemoteTeam]:
        """Máquinas que no son origen de pendientes pero corren algo mandado desde acá."""
        names = set(self._delegation.sent_sessions()) - {t.host for t in sources}
        return [team for name in sorted(names) if (team := self._other(name)) is not None]

    def asking(self) -> list:
        """De dónde junta permisos la mesa: los orígenes y, de las demás, sólo lo mandado desde acá."""
        sources = self._sources()
        sent = self._delegation.sent_sessions()
        return [*sources, *(SentThere(t, sent[t.host]) for t in self._elsewhere(sources))]

    def _answer_unattended(self, team: RemoteTeam) -> None:
        """Un permiso que nadie contesta tampoco cuelga lo que se mandó a otra máquina: se rechaza, nunca se concede."""
        sessions = self._delegation.sent_sessions().get(team.host)
        found = {}
        for run in team.waiting() if sessions else []:
            for ask in run["pending"] if run.get("session_id") in sessions else []:
                if ask.get("kind", "permission") == "permission":
                    found[(team.host, run["job_id"], ask["request_id"])] = None
        for key in found:
            since = self._asked.setdefault(key, self._clock())
            if self._clock() - since >= ANSWER_WITHIN_SECONDS:
                team.answer(key[1], key[2], {"action": "deny", "message": UNANSWERED})
        self._asked = {k: v for k, v in self._asked.items() if k[0] != team.host or k in found}

    def health(self) -> list[dict]:
        """De cada equipo, si contesta y de cuándo es lo último que se trajo."""
        now = datetime.now(timezone.utc)
        rows = []
        for team in self._sources():
            at = self._read_at.get(team.host)
            fresh = at is not None and (now - at).total_seconds() < STALE_AFTER_SECONDS
            rows.append({"label": team.label, "at": at,
                         "ok": fresh and team.host not in self._offline})
        return rows

    def _sync(self, team: RemoteTeam) -> None:
        # Si la flota retomó acá un chat de allá, desde ahora es de acá.
        self._delegation.adopt_remote(team.host, self._adoptions())
        self._follow_deliveries(team)
        board = team.board()
        results = team.results()
        if self._delegation.missing_decisions(board, results):
            results = team.results(include_seen=True)
        for result_id in self._delegation.import_remote(
            team.host, team.label, board=board, results=results
        ):
            team.mark_seen(result_id)
        last = self._chats_at.get(team.host)
        if last is None or self._clock() - last >= CHATS_EVERY_SECONDS:
            chats = team.chats()
            for role_id, lines in chats.items():
                self._delegation.import_question(team.host, team.label, role_id, lines)
                self._voice.note_remote_chat(team.host, team.label, role_id, lines)
            self._chats_at[team.host] = self._clock()

    def _follow_deliveries(self, team: RemoteTeam) -> None:
        try:
            self._answer_unattended(team)
        except ValueError as exc:  # No la aceptó o no se sabe si llegó: se repite en la próxima.
            logger.warning("equipo: permiso sin contestar en %s: %s", team.label, exc)
        for record in self._delegation.remote_deliveries(team.host):
            try:
                receipt = team.delivery(record["remote_submission"])
            except fs.FleetHttpError as exc:
                if exc.status != 404:
                    raise
                self._delegation.settle_remote(
                    record["id"], record["remote_submission"], status="failed",
                    content=f"La {team.label} no tiene registrada tu respuesta. Mandala de nuevo.")
                continue
            if receipt["state"] in {"failed", "uncertain", "discarded"}:
                self._delegation.settle_remote(
                    record["id"], record["remote_submission"], status="failed",
                    content="Tu respuesta no entró en el chat de la ejecución en la "
                            f"{team.label}: {receipt.get('error') or 'se descartó'}")
                continue
            if receipt["state"] != "accepted" or not receipt.get("job"):
                continue
            job = team.job(receipt["job"]["job_id"])
            self._delegation.note_agent(record["id"], job.get("provider_session_id"))
            if job["status"] in {"completed", "failed", "cancelled"}:
                self._delegation.settle_remote(
                    record["id"], record["remote_submission"], status=job["status"],
                    content=job.get("response") or job.get("error") or "")

    def send(self, record: dict, text: str, key: str) -> None:
        """La respuesta de Bruno, al chat original en el otro equipo."""
        team = next((t for t in self._sources() if t.host == record["origin_host"]), None) or self._other(record["origin_host"])
        label = record.get("origin_label") or record["origin_host"]
        if team is None:
            raise ValueError(f"La {label} ya no está configurada: no mandé nada.")
        if len(text) > MESSAGE_LIMIT:
            raise ValueError("El mensaje es demasiado largo para mandarlo a la otra máquina: resumilo.")
        receipt = None
        for attempt in range(3):
            try:
                receipt = team.deliver(key, record["session_id"], text)
                if receipt["state"] == "failed":  # Falló antes de entrar: es seguro repetir.
                    receipt = team.retry(key)
                break
            except fs.FleetHttpError as exc:
                if exc.status is not None:
                    raise ValueError(f"La {label} no aceptó la respuesta: {exc}") from None
                if attempt < 2:
                    self._sleep(1.0)
        if receipt is None:
            raise ValueError(
                f"La {label} no responde y no pude confirmar que le llegó. Cuando vuelva, "
                "mandá lo mismo otra vez: no se repite."
            )
        waited = 0.0
        while receipt["state"] not in {"accepted", "failed", "uncertain", "discarded"}:
            if waited >= SEND_WAIT_SECONDS:
                return  # Quedó en su cola: lo sigue `_follow_deliveries`.
            self._sleep(0.5)
            waited += 0.5
            try:
                receipt = team.delivery(key)
            except fs.FleetHttpError:
                return
        if receipt["state"] != "accepted":
            raise ValueError(
                f"La {label} recibió la respuesta pero no entró en el chat: "
                f"{receipt.get('error') or 'se descartó'}"
            )


def _local_adoptions() -> list[dict]:
    try:
        return fs.JsonStore(fs.state_dir() / "adopciones.json", {"items": []}).read()["items"]
    except (OSError, ValueError, KeyError):
        return []
