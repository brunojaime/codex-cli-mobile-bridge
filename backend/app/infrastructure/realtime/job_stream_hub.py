from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect, WebSocketState

from backend.app.application.services.message_service import MessageService
from backend.app.api.schemas import JobResponse


class JobStreamHub:
    def __init__(self, *, poll_interval_seconds: int) -> None:
        self._poll_interval_seconds = poll_interval_seconds
        self._runs_reading: asyncio.Task | None = None
        self._runs_read: tuple[float, float, dict, str] | None = None

    async def _runs(self, service: MessageService, max_age: float) -> tuple[dict, str]:
        """The dashboard overview, read once for every open screen.

        It walks the whole job table. One read per screen and per second is what
        took the Lenovo down on 24/12/2026: slower answers, more reconnections,
        more reads. Now every screen waits for the same read, and a read is not
        repeated until four times what the last one took has passed (15 s at most).
        """
        last = self._runs_read
        if last is not None and time.monotonic() - last[0] < max(max_age, min(4 * last[1], 15.0)):
            return last[2], last[3]
        task = self._runs_reading
        if task is None or task.done():
            task = self._runs_reading = asyncio.create_task(self._read_runs(service))
            task.add_done_callback(lambda t: t.cancelled() or t.exception())
        # A screen that leaves does not cancel the read the others wait for.
        return await asyncio.shield(task)

    async def _read_runs(self, service: MessageService) -> tuple[dict, str]:
        from starlette.concurrency import run_in_threadpool

        started = time.monotonic()
        data, comparable = await run_in_threadpool(lambda: _runs_marker(service.runs_overview()))
        now = time.monotonic()
        self._runs_read = (now, now - started, data, comparable)
        return data, comparable

    async def stream_job(
        self, websocket: WebSocket, *, job_id: str, service: MessageService
    ) -> None:
        await websocket.accept()
        unsubscribe: Callable[[], None] | None = None

        try:
            initial_job = await self._send_job_snapshot(
                websocket, job_id=job_id, service=service
            )
            if initial_job is None or initial_job.status.is_terminal:
                return

            queue: asyncio.Queue[None] = asyncio.Queue(maxsize=1)
            loop = asyncio.get_running_loop()

            def on_change(_: object) -> None:
                loop.call_soon_threadsafe(self._enqueue_signal, queue)

            unsubscribe = service.watch_job(job_id, on_change)

            if unsubscribe is None:
                while True:
                    await asyncio.sleep(self._poll_interval_seconds)
                    job = await self._send_job_snapshot(
                        websocket, job_id=job_id, service=service
                    )
                    if job is None or job.status.is_terminal:
                        return
            else:
                while True:
                    await queue.get()
                    job = await self._send_job_snapshot(
                        websocket, job_id=job_id, service=service
                    )
                    if job is None or job.status.is_terminal:
                        return
        except (_ClientDisconnected, WebSocketDisconnect):
            return
        finally:
            if unsubscribe is not None:
                unsubscribe()
            await self._close_websocket(websocket)

    async def stream_session(
        self,
        websocket: WebSocket,
        *,
        session_id: str,
        service: MessageService,
        check_interval_seconds: float = 1.0,
        heartbeat_seconds: float = 25.0,
    ) -> None:
        """Push a small event whenever the session changes (any device)."""
        from starlette.concurrency import run_in_threadpool

        await websocket.accept()
        try:
            fingerprint = await run_in_threadpool(
                service.session_fingerprint, session_id
            )
            if fingerprint is None:
                await self._send_json(
                    websocket, {"type": "session.missing", "session_id": session_id}
                )
                return
            await self._send_json(
                websocket,
                {"type": "session.ready", "session_id": session_id},
            )
            idle = 0.0
            while True:
                await asyncio.sleep(check_interval_seconds)
                idle += check_interval_seconds
                current = await run_in_threadpool(
                    service.session_fingerprint, session_id
                )
                if current is None:
                    await self._send_json(
                        websocket,
                        {"type": "session.missing", "session_id": session_id},
                    )
                    return
                if current != fingerprint:
                    fingerprint = current
                    idle = 0.0
                    await self._send_json(
                        websocket,
                        {"type": "session.changed", "session_id": session_id},
                    )
                elif idle >= heartbeat_seconds:
                    idle = 0.0
                    await self._send_json(websocket, {"type": "ping"})
        except (_ClientDisconnected, WebSocketDisconnect):
            return
        finally:
            await self._close_websocket(websocket)

    async def stream_runs(
        self,
        websocket: WebSocket,
        *,
        service: MessageService,
        check_interval_seconds: float = 1.0,
        heartbeat_seconds: float = 25.0,
    ) -> None:
        """Push the dashboard overview now and again whenever it changes."""
        await websocket.accept()
        gone = asyncio.create_task(_until_gone(websocket))
        try:
            previous = None
            spoke = time.monotonic()
            while not gone.done():
                data, comparable = await self._runs(service, check_interval_seconds * 0.9)
                if gone.done():
                    return
                # Real time, not turns: with slow reads the ping never came and
                # screens that had already left kept asking.
                now = time.monotonic()
                if comparable != previous:
                    previous = comparable
                    spoke = now
                    await self._send_json(websocket, {"type": "runs.overview", **data})
                elif now - spoke >= heartbeat_seconds:
                    spoke = now
                    await self._send_json(websocket, {"type": "ping"})
                await asyncio.wait({gone}, timeout=check_interval_seconds)
        except (_ClientDisconnected, WebSocketDisconnect):
            return
        finally:
            gone.cancel()
            await self._close_websocket(websocket)

    async def _send_job_snapshot(
        self,
        websocket: WebSocket,
        *,
        job_id: str,
        service: MessageService,
    ):
        job = service.get_job(job_id)
        if job is None:
            await self._send_json(websocket, {"error": "Job not found."})
            return None

        await self._send_json(
            websocket,
            JobResponse.from_domain(job).model_dump(mode="json"),
        )
        return job

    def _enqueue_signal(self, queue: asyncio.Queue[None]) -> None:
        if queue.full():
            return
        queue.put_nowait(None)

    async def _send_json(self, websocket: WebSocket, payload: object) -> None:
        try:
            await websocket.send_json(payload)
        except (RuntimeError, WebSocketDisconnect) as exc:
            if self._is_client_disconnect(exc):
                raise _ClientDisconnected from exc
            raise

    async def _close_websocket(self, websocket: WebSocket) -> None:
        if websocket.application_state == WebSocketState.DISCONNECTED:
            return
        try:
            await websocket.close()
        except (RuntimeError, WebSocketDisconnect):
            return

    def _is_client_disconnect(self, exc: Exception) -> bool:
        return isinstance(exc, WebSocketDisconnect) or (
            isinstance(exc, RuntimeError)
            and "close message has been sent" in str(exc).lower()
        )


class _ClientDisconnected(RuntimeError):
    pass


async def _until_gone(websocket: WebSocket) -> None:
    """Ends when the screen on the other side leaves."""
    try:
        while (await websocket.receive())["type"] != "websocket.disconnect":
            pass
    except RuntimeError:
        return


def _runs_marker(data: dict) -> tuple[dict, str]:
    # elapsed_seconds/updated_at move on every read of a live job; the front
    # counts time itself, so only real changes are sent.
    return data, json.dumps(
        [
            {k: v for k, v in run.items() if k not in {"elapsed_seconds", "updated_at"}}
            for run in data["runs"]
        ],
        sort_keys=True,
        default=str,
    )
