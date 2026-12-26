"""La pantalla «Testers» de la app. Todo pide que no sea un agente: hay celulares y correos, y lo que se toca acá le escribe a gente.

Pasar a «Todos», mandar y reintentar piden además que el pedido salga del teléfono de Bruno.
"""
from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from backend.app.api.owner_device import from_owner_phone
from backend.app.api.routes import only_bruno
from backend.app.application.services.role_connectors import ConnectorError, load_config
from backend.app.testers import book as b
from backend.app.testers import run
from backend.app.testers.whatsapp import WhatsApp

router = APIRouter(tags=["testers"], dependencies=[Depends(only_bruno)])
_books: dict[str, b.Book] = {}


class TesterBody(BaseModel):
    name: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=200)
    phone: str | None = Field(None, max_length=60)
    paused: bool | None = None


class ModeBody(BaseModel):
    mode: str


class SendBody(BaseModel):
    testers: list[str] | None = None


def _settings() -> dict:
    settings = run.config()
    if settings is None:
        raise HTTPException(status_code=404, detail="Los testers se manejan en la Mac.")
    return settings


def get_book() -> b.Book:
    settings = _settings()
    key = str(settings.get("datos") or "")
    if key not in _books:
        _books[key] = run.open_book(settings)
    return _books[key]


async def owner_phone(request: Request) -> None:
    phones = {str(p) for p in (load_config().get("envio_correo") or {}).get("telefonos") or []}
    if not await run_in_threadpool(from_owner_phone, request.scope, phones):
        raise HTTPException(status_code=403, detail="Esto sólo se puede tocar desde el teléfono de Bruno.")


async def _do(work: Callable[[], Any], book: b.Book) -> dict:
    try:
        await run_in_threadpool(work)
    except KeyError:
        raise HTTPException(status_code=404, detail="Eso ya no está. Actualizá la pantalla.") from None
    except b.Refused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except ConnectorError as exc:
        raise HTTPException(status_code=503, detail=exc.reason) from None
    return await run_in_threadpool(book.view)


@router.get("/testers")
async def view(book: b.Book = Depends(get_book)) -> dict:
    return await run_in_threadpool(book.view)


@router.post("/testers")
async def add(payload: TesterBody, book: b.Book = Depends(get_book)) -> dict:
    return await _do(lambda: book.add(payload.model_dump(exclude_none=True)), book)


@router.patch("/testers/{id}")
async def edit(id: str, payload: TesterBody, book: b.Book = Depends(get_book)) -> dict:
    return await _do(lambda: book.edit(id, payload.model_dump(exclude_none=True)), book)


@router.delete("/testers/{id}")
async def remove(id: str, book: b.Book = Depends(get_book)) -> dict:
    return await _do(lambda: book.remove(id), book)


@router.post("/testers/mode")
async def mode(payload: ModeBody, request: Request, book: b.Book = Depends(get_book)) -> dict:
    if payload.mode != b.ONLY_BRUNO:
        await owner_phone(request)

    def change() -> None:
        if payload.mode not in (b.ONLY_BRUNO, b.EVERYONE):
            raise b.Refused("Modo desconocido.")
        # Abrir: primero la cuenta y después la libreta. Cerrar: al revés. Si algo queda a medias, queda cerrado.
        if payload.mode == b.ONLY_BRUNO:
            book.set_mode(payload.mode)
        WhatsApp(_settings()).mode(payload.mode)
        book.set_mode(payload.mode)
    return await _do(change, book)


@router.post("/testers/apps/{package}/send", dependencies=[Depends(owner_phone)])
async def send(package: str, payload: SendBody, book: b.Book = Depends(get_book)) -> dict:
    return await _do(lambda: book.send_missing(package, payload.testers), book)


@router.post("/testers/deliveries/{id}/retry", dependencies=[Depends(owner_phone)])
async def retry(id: str, book: b.Book = Depends(get_book)) -> dict:
    return await _do(lambda: book.retry(id), book)
