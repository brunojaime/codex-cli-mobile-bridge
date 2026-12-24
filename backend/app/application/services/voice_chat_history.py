"""La charla de cada rol de Equipo, tal como la ve Bruno en el teléfono.

Cada rol habla en una sesión del Bridge que se renueva seguido (dos horas sin
charla, o al lanzar una ejecución), así que «lo último que hablamos» casi nunca
está en la sesión actual. Acá se junta lo de todas sus sesiones en una sola
charla limpia: lo que dijo Bruno y lo que respondió el rol, sin instrucciones
internas ni la línea ``[[opciones: …]]``.

Cada línea lleva el ``job_id`` de su turno (o el ``notice_id`` del aviso): con
eso la app no repite lo que ya recibió en vivo. Lo que Bruno escribió mientras el
rol trabajaba (``steered``) no es un turno: va sin ``job_id``, antes de la
respuesta de la tarea en la que entró.

Con ``rich`` cada respuesta suma lo que pinta la burbuja del chat de los agentes
(actividad, fase, duración).
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable

from backend.app.application.services.voice_decision_options import (
    extract_options,
    strip_options,
)

DEFAULT_LIMIT = 40
MAX_LIMIT = 80
SESSIONS_KEPT = 40
LOCAL_TURNS_KEPT = 20
MARKS_KEPT = 200

SUPERSEDED = "superseded"  # turno cortado en una pausa: lo reemplazó otro
SILENT = "silent"  # el rol habló solo (modo auto): Bruno no dijo nada

PENDING_STATUSES = {"reserved", "submission_pending", "submission_unknown", "pending", "running"}

STEERED_REASON = "steered_into_running_turn"
# La actividad es para mirar por dónde va: el detalle completo no viaja.
ACTIVITY_DETAIL_CHARS = 1200
HISTORY_DETAIL_CHARS = 300

_ATTACHED_BLOCK = re.compile(r"(?:^|\n)\[Attached files\]\n(?:- [^\n]*(?:\n|$))+\s*$")


def bruno_words(content: str | None) -> str:
    """Only what Bruno said: the list of attached files is not his words."""
    return _ATTACHED_BLOCK.sub("", content or "").strip()


def is_steered(message) -> bool:
    return _value(getattr(message, "reason_code", None)) == STEERED_REASON


def attachments_of(job) -> list[dict]:
    """Images and videos of a turn, as the agents' chat serves them."""
    images = list(getattr(job, "image_paths", None) or [])
    videos = list(getattr(job, "video_paths", None) or [])
    kinds = ["image"] * len(images) + ["video"] * len(videos)
    return [
        {
            "id": f"{job.id}:{kind}:{index}",
            "kind": kind,
            "job_id": job.id,
            "index": index,
            "download_url": f"/jobs/{job.id}/attachments/{index}",
        }
        for index, kind in enumerate(kinds)
    ]


def bubble_view(job, *, detail_chars: int = ACTIVITY_DETAIL_CHARS, appendix: str = "") -> dict:
    """What the reply bubble of the agents' chat shows besides the text."""
    activities: list[dict] = []
    for raw in getattr(job, "activities", None) or []:
        item = dict(raw)
        if item.get("kind") == "commentary":
            item["title"] = strip_options(str(item.get("title") or ""))
        detail = str(item.get("detail") or "")
        if len(detail) > detail_chars:
            item["detail"] = detail[:detail_chars].rstrip() + "…"
        activities.append(item)
    signature = "|".join(
        f"{a.get('id')}:{a.get('status')}:{a.get('resolution')}:"
        f"{len(str(a.get('title') or ''))}:{len(str(a.get('detail') or ''))}"
        for a in activities
    )
    return {
        "session_id": getattr(job, "session_id", None),
        "phase": getattr(job, "phase", None),
        "elapsed_seconds": getattr(job, "elapsed_seconds", None),
        # [appendix]: lo que agrega el Bridge (el borrador de un correo).
        "reply": "\n\n".join(
            filter(None, [strip_options(getattr(job, "response", None) or "").strip(), appendix])
        ),
        "activities": activities,
        "activities_version": hashlib.sha1(signature.encode()).hexdigest()[:16],
    }


def session_title(role_name: str) -> str:
    return f"Voz · {role_name}"


def _value(raw) -> str:
    return str(getattr(raw, "value", raw) or "")


def _moment(raw) -> datetime:
    if isinstance(raw, str):
        try:
            raw = datetime.fromisoformat(raw)
        except ValueError:
            raw = None
    if not isinstance(raw, datetime):
        return datetime.min.replace(tzinfo=timezone.utc)
    return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)


# -- lo que se guarda en el estado del modo voz -----------------------------------

def remember_session(state: dict, role_id: str, session_id: str) -> None:
    known = state.setdefault("history_sessions", {}).setdefault(role_id, [])
    if session_id not in known:
        known.append(session_id)
        del known[:-SESSIONS_KEPT]


def mark_turn(state: dict, job_id: str, mark: str) -> None:
    marks = state.setdefault("history_marks", {})
    marks[job_id] = mark
    for key in list(marks)[:-MARKS_KEPT]:
        marks.pop(key, None)


def remember_local_turn(
    state: dict, role_id: str, *, job_id: str, said: str, reply: str, at: str, options: list[str] | None = None
) -> None:
    """Un turno que respondió el Bridge solo (no queda en ninguna sesión)."""
    turns = state.setdefault("history_local", {}).setdefault(role_id, [])
    turns.append({"job_id": job_id, "said": said, "reply": reply, "at": at, **({"options": options} if options else {})})
    del turns[:-LOCAL_TURNS_KEPT]


# -- armado de la charla ----------------------------------------------------------

def _item(role_id: str, *, bruno: bool, text: str, at, **extra) -> dict:
    return {
        "role_id": role_id,
        "from_bruno": bruno,
        "text": text,
        "at": _moment(at).isoformat(),
        "status": "completed",
        "job_id": None,
        "message_id": None,
        "notice_id": None,
        "options": [],
        "steered": False,
        "attachments": [],
        **extra,
    }


def _session_items(
    role_id: str,
    session_id: str,
    message_service,
    marks: dict,
    job_view: Callable[[str], dict | None],
    stored_view: Callable[[object], dict],
    limit: int,
    rich: bool,
) -> list[dict]:
    # Los turnos ocultos no cuentan para el tope: se pide un poco más.
    messages = message_service.list_recent_messages(session_id, limit=limit * 2)
    jobs = message_service.list_stored_jobs_for_session(session_id)
    by_id = {job.id: job for job in jobs}
    job_of_said = {
        job.user_message_id: job.id for job in jobs if getattr(job, "user_message_id", None)
    }
    # Lo último que Bruno agregó a cada tarea: la respuesta va después.
    last_steer: dict[str, datetime] = {}
    for message in messages:
        run_id = getattr(message, "run_id", None)
        if run_id and is_steered(message):
            last_steer[run_id] = _moment(message.created_at)
    items: list[dict] = []
    for message in messages:
        bruno = _value(message.role) == "user"
        job_id = job_of_said.get(message.id) if bruno else message.job_id
        mark = marks.get(job_id) if job_id else None
        if mark == SUPERSEDED or (mark == SILENT and bruno):
            continue
        content = str(message.content or "").strip()
        base = {"job_id": job_id, "message_id": message.id, "session_id": session_id}
        if bruno:
            if content:
                items.append(
                    _item(role_id, bruno=True, text=content, at=message.created_at,
                          steered=is_steered(message),
                          attachments=attachments_of(by_id[job_id]) if job_id in by_id else [],
                          **base)
                )
            continue
        job = by_id.get(job_id)
        status = _value(message.status)
        if status in PENDING_STATUSES:
            # Igual que cuando el teléfono pregunta por su turno: si el Bridge
            # se reinició en el medio, acá queda como fallido y no espera más.
            view = job_view(job_id) if job_id else None
            status = view["status"] if view else "failed"
        else:
            view = stored_view(job) if job is not None else None
        options: list[str] = []
        if status in PENDING_STATUSES:
            text = view["spoken_text"]
            status = "pending"
        elif status == "completed":
            clean, options = extract_options(content)
            if view:
                text = view["spoken_text"] or clean
                options = view["options"]
            else:
                text = clean
        elif status == "cancelled":
            text = "Se frenó antes de terminar."
        else:
            error = (view or {}).get("error") or content
            text = f"No pude terminarlo. {error}".strip()
            status = "failed"
        if text.strip() or status == "pending":
            at = _moment(message.created_at)
            steered_at = last_steer.get(getattr(job, "run_id", None) or "")
            if steered_at is not None:
                at = max(at, steered_at + timedelta(microseconds=1))
            if rich and status == "pending":
                job = message_service.get_job(job_id) or job
            if rich and job is not None:
                base = {**base, **bubble_view(
                    job, detail_chars=HISTORY_DETAIL_CHARS, appendix=(view or {}).get("appendix", ""))}
            items.append(
                _item(role_id, bruno=False, text=text.strip(), at=at,
                      status=status, options=options, **base)
            )
    return items


def role_history(
    role_id: str,
    *,
    session_ids: Iterable[str],
    message_service,
    state: dict,
    notices: list[dict],
    job_view: Callable[[str], dict | None],
    stored_view: Callable[[object], dict],
    limit: int = DEFAULT_LIMIT,
    rich: bool = False,
) -> list[dict]:
    """Las últimas [limit] líneas de la charla con este rol, la más nueva al final.

    [session_ids]: sus sesiones, de la más vieja a la más nueva.
    """
    limit = max(1, min(limit, MAX_LIMIT))
    marks = state.get("history_marks") or {}
    items: list[dict] = []
    for session_id in reversed(list(session_ids)):
        items = _session_items(
            role_id, session_id, message_service, marks, job_view, stored_view, limit, rich
        ) + items
        if len(items) >= limit:
            break
    for notice in notices:
        items.append(
            _item(role_id, bruno=False, text=notice["speech"], at=notice["announced_at"],
                  notice_id=notice["id"])
        )
    for turn in (state.get("history_local") or {}).get(role_id, []):
        base = {"job_id": turn["job_id"]}
        if turn["said"]:  # En automático lo cuenta el Bridge solo: Bruno no dijo nada.
            items.append(_item(role_id, bruno=True, text=turn["said"], at=turn["at"], **base))
        items.append(_item(role_id, bruno=False, text=turn["reply"], at=turn["at"], options=list(turn.get("options") or []), **base))
    # Orden estable: Bruno y la respuesta de un mismo turno quedan juntos.
    items.sort(key=lambda item: _moment(item["at"]))
    items = items[-limit:]
    # Los botones son sólo de la pregunta abierta: la última línea.
    for item in items[:-1]:
        item["options"] = []
    return items
