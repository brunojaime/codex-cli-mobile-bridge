"""Rutas «Mostrar» (docs/mostrar.md)."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from backend.app.api.routes import get_container
from backend.app.application.services.show_request_service import (
    EmailOutbound,
    ShowRequestConflict,
    ShowRequestError,
    ShowRequestForbidden,
    ShowRequestMissing,
    ShowRequestService,
    WhatsAppOutbound,
)

router = APIRouter(prefix="/show-requests", tags=["show-requests"])

_SERVICE: dict[int, ShowRequestService] = {}


def build_service(container) -> ShowRequestService:
    settings = container.settings
    store = Path(settings.chat_store_path)
    return ShowRequestService(
        container.message_service,
        store.with_suffix(".shows.sqlite3"),
        targets_file=Path(settings.show_targets_file or store.parent / "show-targets.json"),
        whatsapp=WhatsAppOutbound(settings.show_whatsapp_url, settings.show_whatsapp_key),
        email=EmailOutbound(
            sender=settings.show_email_from,
            host=settings.show_email_smtp_host,
            port=settings.show_email_smtp_port,
            username=settings.show_email_smtp_username,
            password=settings.show_email_smtp_password,
            implicit_tls=settings.show_email_smtp_implicit_tls,
        ),
        api_base_url=f"http://127.0.0.1:{settings.api_port}",
    )


def service(container=Depends(get_container)) -> ShowRequestService:
    key = id(container)
    if key not in _SERVICE:
        _SERVICE[key] = build_service(container)
    return _SERVICE[key]


async def invoke(function, *args, **kwargs):
    try:
        return await run_in_threadpool(function, *args, **kwargs)
    except ShowRequestMissing as exc:
        raise HTTPException(404, str(exc)) from exc
    except ShowRequestForbidden as exc:
        raise HTTPException(403, str(exc)) from exc
    except ShowRequestConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ShowRequestError as exc:
        raise HTTPException(422, str(exc)) from exc


class ShowRequestCreate(BaseModel):
    session_id: str = Field(min_length=1)
    audience: str
    forms: list[str] = Field(min_length=1, max_length=10)
    note: str = Field(default="", max_length=2000)


class ShowDelivery(BaseModel):
    summary: str = Field(min_length=1, max_length=1500)
    files: list[str] = Field(default_factory=list, max_length=10)
    links: list[str] = Field(default_factory=list, max_length=10)


class ShowApproval(BaseModel):
    version: int = Field(ge=1)


@router.get("/options")
async def options(session_id: str = Query(min_length=1), svc: ShowRequestService = Depends(service)):
    return await invoke(svc.options, session_id)


@router.get("")
async def list_requests(session_id: str = Query(min_length=1), svc: ShowRequestService = Depends(service)):
    return {"items": await invoke(svc.list, session_id)}


@router.post("", status_code=201)
async def create(payload: ShowRequestCreate, svc: ShowRequestService = Depends(service)):
    return await invoke(
        svc.create, session_id=payload.session_id, audience=payload.audience, forms=payload.forms, note=payload.note
    )


@router.get("/{request_id}")
async def get(request_id: str, svc: ShowRequestService = Depends(service)):
    return await invoke(svc.get, request_id)


@router.post("/{request_id}/deliver")
async def deliver(
    request_id: str,
    payload: ShowDelivery,
    x_show_token: str | None = Header(default=None),
    svc: ShowRequestService = Depends(service),
):
    return await invoke(
        svc.deliver, request_id, x_show_token, summary=payload.summary, files=payload.files, links=payload.links
    )


@router.post("/{request_id}/approve")
async def approve(request_id: str, payload: ShowApproval, svc: ShowRequestService = Depends(service)):
    return await invoke(svc.approve, request_id, payload.version)


@router.post("/{request_id}/retry")
async def retry(request_id: str, svc: ShowRequestService = Depends(service)):
    return await invoke(svc.retry_after_failure, request_id)
