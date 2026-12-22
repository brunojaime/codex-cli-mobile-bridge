"""La charla de cada rol de Equipo, tal como la ve Bruno en el teléfono.

Cada rol habla en una sesión del Bridge que se renueva seguido (dos horas sin
charla, o al lanzar una ejecución), así que «lo último que hablamos» casi nunca
está en la sesión actual. Acá se junta lo de todas sus sesiones en una sola
charla limpia: lo que dijo Bruno y lo que respondió el rol, sin instrucciones
internas ni la línea ``[[opciones: …]]``.

Cada línea lleva el ``job_id`` de su turno (o el ``notice_id`` del aviso): con
eso la app no repite lo que ya recibió en vivo.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Iterable

from backend.app.application.services.voice_decision_options import extract_options

DEFAULT_LIMIT = 40
MAX_LIMIT = 80
SESSIONS_KEPT = 40
LOCAL_TURNS_KEPT = 20
MARKS_KEPT = 200

SUPERSEDED = "superseded"  # turno cortado en una pausa: lo reemplazó otro
SILENT = "silent"  # el rol habló solo (modo auto): Bruno no dijo nada

PENDING_STATUSES = {"reserved", "submission_pending", "submission_unknown", "pending", "running"}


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
    state: dict, role_id: str, *, job_id: str, said: str, reply: str, at: str
) -> None:
    """Un turno que respondió el Bridge solo (no queda en ninguna sesión)."""
    turns = state.setdefault("history_local", {}).setdefault(role_id, [])
    turns.append({"job_id": job_id, "said": said, "reply": reply, "at": at})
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
) -> list[dict]:
    # Los turnos ocultos no cuentan para el tope: se pide un poco más.
    messages = message_service.list_recent_messages(session_id, limit=limit * 2)
    jobs = message_service.list_stored_jobs_for_session(session_id)
    by_id = {job.id: job for job in jobs}
    job_of_said = {
        job.user_message_id: job.id for job in jobs if getattr(job, "user_message_id", None)
    }
    items: list[dict] = []
    for message in messages:
        bruno = _value(message.role) == "user"
        job_id = job_of_said.get(message.id) if bruno else message.job_id
        mark = marks.get(job_id) if job_id else None
        if mark == SUPERSEDED or (mark == SILENT and bruno):
            continue
        content = str(message.content or "").strip()
        base = {"job_id": job_id, "message_id": message.id}
        if bruno:
            if content:
                items.append(_item(role_id, bruno=True, text=content, at=message.created_at, **base))
            continue
        status = _value(message.status)
        if status in PENDING_STATUSES:
            # Igual que cuando el teléfono pregunta por su turno: si el Bridge
            # se reinició en el medio, acá queda como fallido y no espera más.
            view = job_view(job_id) if job_id else None
            status = view["status"] if view else "failed"
        else:
            job = by_id.get(job_id)
            view = stored_view(job) if job is not None else None
        options: list[str] = []
        if status in PENDING_STATUSES:
            text = view["spoken_text"]
            status = "pending"
        elif status == "completed":
            clean, options = extract_options(content)
            if view:
                text = view["spoken_text"] or clean
                options = view["options"] or options
            else:
                text = clean
        elif status == "cancelled":
            text = "Se frenó antes de terminar."
        else:
            error = (view or {}).get("error") or content
            text = f"No pude terminarlo. {error}".strip()
            status = "failed"
        if text.strip() or status == "pending":
            items.append(
                _item(role_id, bruno=False, text=text.strip(), at=message.created_at,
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
) -> list[dict]:
    """Las últimas [limit] líneas de la charla con este rol, la más nueva al final.

    [session_ids]: sus sesiones, de la más vieja a la más nueva.
    """
    limit = max(1, min(limit, MAX_LIMIT))
    marks = state.get("history_marks") or {}
    items: list[dict] = []
    for session_id in reversed(list(session_ids)):
        items = _session_items(
            role_id, session_id, message_service, marks, job_view, stored_view, limit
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
        items.append(_item(role_id, bruno=True, text=turn["said"], at=turn["at"], **base))
        items.append(_item(role_id, bruno=False, text=turn["reply"], at=turn["at"], **base))
    # Orden estable: Bruno y la respuesta de un mismo turno quedan juntos.
    items.sort(key=lambda item: _moment(item["at"]))
    items = items[-limit:]
    # Los botones son sólo de la pregunta abierta: la última línea.
    for item in items[:-1]:
        item["options"] = []
    return items
