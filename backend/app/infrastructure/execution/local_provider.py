from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import signal
import shlex
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import IO, Literal
from uuid import NAMESPACE_OID, uuid4, uuid5

from backend.app.domain.entities.codex_options import CodexRunOptions
from backend.app.domain.engine import is_claude_model, session_matches_model
from backend.app.domain.ai_runtime import AiRuntimePolicy
from backend.app.domain.entities.job import JobStatus
from backend.app.infrastructure.execution import activity as activity_log
from backend.app.infrastructure.execution.activity import activity_item, entry as activity_entry
from backend.app.domain.video_handoff import VIDEO_HANDOFF_HINT, with_video_handoff
from backend.app.infrastructure.codex_tooling import sync_repo_skills
from backend.app.infrastructure.execution.base import (
    ExecutionProvider,
    ExecutionSnapshot,
)
from backend.app.infrastructure.execution.detached import (
    ORPHAN_ERROR,
    DetachedProcess,
    LaunchError,
    Spool,
    pack,
    unpack_options,
    write_line,
)

log = logging.getLogger("ejecutor")
SAVE_SECONDS = 60.0

_MOBILE_FILE_CONTEXT = (
    "Mobile client context: The user reads this chat in a remote mobile app and cannot "
    "open files on the server's disk directly. Deliver reports and screenshots inside "
    "the current chat workspace and link to existing files with Markdown links. "
    "The app opens those links through its project file viewer, including relative "
    "links from a report to nearby screenshots. Put a useful summary in the reply. "
    "Do not present localhost URLs, file:// URLs, or files outside the workspace as "
    "public web links. If a deliverable is outside the workspace, copy only the "
    "intended non-secret deliverable into the project before linking it, or explain "
    "why it cannot be viewed. Never copy credentials, private backups or secrets "
    "into a report directory. Keep real HTTP(S) links as normal web links."
)


_SLASH_COMMAND = re.compile(r"/[A-Za-z][\w:-]*(?:[ \t][^\n]*)?")


def _message_with_mobile_file_context(message: str) -> str:
    # A one-line slash command (/compact, /cost…) only runs when it is the
    # first thing the CLI sees, so it is passed through untouched.
    if _SLASH_COMMAND.fullmatch(message.strip()):
        return message.strip()
    context = _MOBILE_FILE_CONTEXT
    if VIDEO_HANDOFF_HINT not in message:
        context = with_video_handoff(context)
    return f"{context}\n\nUser request:\n{message}"


def _skill_path(skill_id: str, workdir: str | None) -> Path | None:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", skill_id):
        return None
    roots = [Path.home() / ".codex" / "skills", Path.home() / ".agents" / "skills"]
    if workdir:
        repo_root = Path(workdir).resolve()
        roots.extend((repo_root / ".codex" / "skills", repo_root / "codex-skills"))
    for root in roots:
        candidate = root / skill_id / "SKILL.md"
        if candidate.is_file():
            return candidate.resolve()
    return None


def _message_with_skill_mentions(
    message: str,
    codex_options: CodexRunOptions | None,
) -> str:
    if codex_options is None:
        return message
    mentions = [
        f"${skill_id}"
        for skill_id in codex_options.normalized().skill_ids
        if f"${skill_id}" not in message
    ]
    if not mentions:
        return message
    return f"{' '.join(mentions)}\n\n{message}"


def _app_server_input_items(
    message: str,
    codex_options: CodexRunOptions | None,
    workdir: str | None,
) -> list[dict[str, object]]:
    items: list[dict[str, object]] = [
        {
            "type": "text",
            "text": _message_with_mobile_file_context(
                _message_with_skill_mentions(message, codex_options)
            ),
            "text_elements": [],
        }
    ]
    if codex_options is None:
        return items
    for skill_id in codex_options.normalized().skill_ids:
        path = _skill_path(skill_id, workdir)
        if path is not None:
            items.append({"type": "skill", "name": skill_id, "path": str(path)})
    return items


@dataclass(slots=True)
class _ExecutionState:
    status: JobStatus
    response: str | None = None
    error: str | None = None
    provider_session_id: str | None = None
    phase: str | None = None
    latest_activity: str | None = None
    activities: list[dict[str, str]] = field(default_factory=list)


@dataclass(slots=True)
class _QueuedExecution:
    job_id: str
    message: str
    image_paths: list[str] | None = None
    cleanup_paths: list[str] | None = None
    provider_session_id: str | None = None
    model: str | None = None
    codex_options: CodexRunOptions | None = None
    workdir: str | None = None
    serial_key: str | None = None


class LocalExecutionProvider(ExecutionProvider):
    def __init__(
        self,
        *,
        command: str,
        claude_command: str = "claude",
        claude_effort: str = "medium",
        claude_permission_mode: str = "default",
        claude_chrome: bool = False,
        ai_policy: AiRuntimePolicy | None = None,
        use_exec_mode: bool = True,
        streaming_mode: Literal["auto", "exec", "app_server"] = "auto",
        exec_args: str = "--skip-git-repo-check --color never",
        resume_args: str = "--skip-git-repo-check",
        default_reasoning_effort: str | None = None,
        workdir: str | None = None,
        timeout_seconds: int | None = None,
        spool: Spool | None = None,
        claude_background_seconds: float = 86400.0,
    ) -> None:
        # Agents that outlive this process; None keeps every agent as a child.
        self._spool = spool
        # Durable jobs whose turn is not stored yet: they must not start.
        self._unsaved: dict[str, threading.Event] = {}
        self._durable: set[str] = set()
        self._released: set[str] = set()
        self._running: set[str] = set()
        self._adopted: dict[str, DetachedProcess] = {}
        # job_id -> last stored snapshot, shown while its journal is re-read.
        self._replaying: dict[str, ExecutionSnapshot] = {}
        self._replayed_steers: dict[str, list[dict]] = {}
        self._pending_replayed_steers: dict[str, dict] = {}
        self._command = command
        self._claude_command = claude_command
        self._claude_permission_mode = claude_permission_mode
        self._claude_effort = claude_effort
        self._claude_chrome = claude_chrome
        self._ai_policy = ai_policy or AiRuntimePolicy()
        self._use_exec_mode = use_exec_mode
        self._streaming_mode = streaming_mode
        self._exec_args = exec_args
        self._resume_args = resume_args
        # Batata bridge policy: every execution uses medium, including resumed chats.
        self._default_reasoning_effort = "medium"
        self._workdir = str(Path(workdir).resolve()) if workdir else None
        self._timeout_seconds = timeout_seconds
        self._states: dict[str, _ExecutionState] = {}
        self._subscribers: dict[str, list[Callable[[ExecutionSnapshot], None]]] = {}
        self._processes: dict[str, subprocess.Popen[str]] = {}
        # job_id -> (thread_id, turn_id) of the running app-server turn.
        self._steer_targets: dict[str, tuple[str, str]] = {}
        # job_id -> callable that injects a user message into a running Claude
        # process; returns False once the process can no longer take input.
        self._claude_steerers: dict[str, Callable[[str], bool]] = {}
        # How long a Claude that already answered keeps listening while its
        # background tasks go on and nothing else happens.
        self._claude_background_seconds = claude_background_seconds
        # job_id -> callable that hands the next queued message to that Claude.
        self._inviters: dict[str, Callable[[], None]] = {}
        # job answered inside another job's Claude -> (that job, stop this answer).
        self._aboard: dict[str, tuple[str, Callable[[], None]]] = {}
        # request id -> [event, error message or None] for in-flight turn/steer.
        self._pending_steer_requests: dict[str, list] = {}
        self._interactions: dict[str, dict[str, Callable[[dict], None]]] = {}
        self._token_usage: dict[str, dict[str, int]] = {}
        self._stdin_lock = threading.Lock()
        self._queued_executions: dict[str, _QueuedExecution] = {}
        self._serial_tails: dict[str, str] = {}
        self._serial_successors: dict[str, str] = {}
        self._serial_predecessors: dict[str, str] = {}
        self._job_serial_keys: dict[str, str] = {}
        self._submission_tokens: dict[str, str] = {}
        self._lock = threading.RLock()

    def resolve_model(self, requested: str | None = None) -> str | None:
        return self._ai_policy.resolve_model(requested)

    def execute(
        self,
        message: str,
        *,
        image_paths: list[str] | None = None,
        cleanup_paths: list[str] | None = None,
        provider_session_id: str | None = None,
        model: str | None = None,
        codex_options: CodexRunOptions | None = None,
        serial_key: str | None = None,
        submission_token: str | None = None,
        workdir: str | None = None,
        durable: bool = False,
    ) -> str:
        model = self.resolve_model(model)
        job_id = str(uuid4())
        execution = _QueuedExecution(
            job_id=job_id,
            message=message,
            image_paths=image_paths,
            cleanup_paths=cleanup_paths,
            provider_session_id=provider_session_id,
            model=model,
            codex_options=codex_options.normalized() if codex_options else None,
            workdir=workdir,
            serial_key=serial_key,
        )
        if durable and self._spool is not None and self._spool.ready:
            try:
                self._spool.create(job_id, {**pack(execution), "submission_token": submission_token})
                self._durable.add(job_id)
                self._unsaved[job_id] = threading.Event()
            except OSError as exc:
                log.warning("trabajo %s sin ejecutor aparte: %s", job_id, exc)
        if not self._enqueue(execution, submission_token):
            self._start_execution(job_id)
        return job_id

    def _enqueue(self, execution: _QueuedExecution, submission_token: str | None) -> bool:
        """Register the job; True when it waits for the previous turn of its chat."""
        job_id, serial_key = execution.job_id, execution.serial_key
        should_queue = False

        with self._lock:
            self._queued_executions[job_id] = execution
            if submission_token:
                self._submission_tokens[submission_token] = job_id
            predecessor_job_id: str | None = None
            if serial_key:
                self._job_serial_keys[job_id] = serial_key
                predecessor_job_id = self._serial_tails.get(serial_key)
                self._serial_tails[serial_key] = job_id
                predecessor_state = (
                    self._states.get(predecessor_job_id)
                    if predecessor_job_id is not None
                    else None
                )
                if (
                    predecessor_state is not None
                    and not predecessor_state.status.is_terminal
                ):
                    should_queue = True
                    self._serial_successors[predecessor_job_id] = job_id
                    self._serial_predecessors[job_id] = predecessor_job_id

        self._set_state(
            job_id,
            status=JobStatus.PENDING,
            phase="Queued behind previous turn" if should_queue else "Queued",
            latest_activity=(
                "Waiting for the previous turn in this chat to finish."
                if should_queue
                else "Prompt accepted by the backend."
            ),
        )
        return should_queue

    # -- agents that outlive the Bridge (docs/ejecutor.md) ---------------------------
    def supports_durable_jobs(self) -> bool:
        return self._spool is not None and self._spool.owner

    def executor_note(self) -> str:
        if self._spool is None:
            return "apagado"
        return self._spool.note or ("encendido" if self._spool.ready else "apagado")

    def recover(self, stored: dict[str, ExecutionSnapshot]) -> set[str]:
        if self._spool is None or not self._spool.owner:
            return set()
        found: set[str] = set()
        ready: list[str] = []
        for job_id, request in self._spool.entries():
            token = request.get("submission_token")
            seed = stored.get(job_id)
            if not request or (seed is None and not token):
                # Finished and stored, or never stored: nobody is waiting for it.
                self._discard(job_id)
                continue
            try:
                execution = _QueuedExecution(
                    **{
                        **{k: request.get(k) for k in _QueuedExecution.__slots__},
                        "codex_options": unpack_options(request.get("codex_options"), CodexRunOptions),
                    }
                )
                self._durable.add(job_id)
                launched = self._spool.launched(job_id)
                if seed is None:
                    if launched:   # Cannot happen by design: it only starts once stored.
                        self._discard(job_id)
                        continue
                    self._unsaved[job_id] = threading.Event()
                waits = self._enqueue(execution, token)
                if launched:
                    self._replaying[job_id] = seed
                    self._adopted[job_id] = self._spool.attach(job_id)
                    waits = False
                found.add(job_id)
                if not waits:
                    ready.append(job_id)
            except Exception:
                log.exception("no pude retomar %s", job_id)
                self._durable.discard(job_id)
                self._states.pop(job_id, None)
                found.discard(job_id)
                self._discard(job_id)
        for job_id in ready:  # Once all are known: a journal may name a job that was queued behind it.
            self._start_execution(job_id)
        return found

    def _discard(self, job_id: str) -> None:
        self._durable.discard(job_id)
        try:
            if self._spool.launched(job_id):
                process = self._spool.attach(job_id)
                if process.poll() is None:
                    process.stop(why="descartado")
                process.exited.wait(5)
        except OSError:
            pass
        self._spool.forget(job_id)

    def job_saved(self, job_id: str) -> None:
        waiter = self._unsaved.pop(job_id, None)
        if waiter is not None:
            waiter.set()
        with self._lock:
            invite = self._inviters.get(self._serial_predecessors.get(job_id, ""))
        if invite is not None:
            threading.Thread(target=invite, daemon=True).start()

    # -- a queued message answered by the Claude that waits for its background tasks ---
    def next_in_line(self, job_id: str) -> _QueuedExecution | None:
        """The message queued behind this job, if its Claude could take it."""
        with self._lock:
            queued = self._serial_successors.get(job_id)
            execution = self._queued_executions.get(queued) if queued else None
            if (
                execution is None
                or queued in self._unsaved
                or not is_claude_model(execution.model)
                # Native commands only work as the start of a turn.
                or _SLASH_COMMAND.fullmatch(execution.message.strip())
            ):
                return None
        return replace(
            execution,
            message=_message_with_mobile_file_context(execution.message),
            workdir=execution.workdir or self._workdir,
        )

    def board(
        self, job_id: str, queued: str, *, steer: Callable[..., bool], interrupt: Callable[[], None]
    ) -> bool:
        """The Claude of ``job_id`` took this queued message: it leaves the queue. False if it was no longer there."""
        with self._lock:
            state = self._states.get(job_id)
            if (
                self._serial_predecessors.get(queued) != job_id
                or state is None
                or state.status.is_terminal
            ):
                return False
            self._remove_queued_job(queued)
            self._aboard[queued] = (job_id, interrupt)
            self._claude_steerers[queued] = steer
            return True

    def leave(self, job_id: str | None) -> None:
        with self._lock:
            if self._aboard.pop(job_id, None) is not None:
                self._claude_steerers.pop(job_id, None)
                self._interactions.pop(job_id, None)

    def release_job(self, job_id: str) -> None:
        with self._lock:
            state = self._states.get(job_id)
            if job_id not in self._durable or (state is not None and not state.status.is_terminal):
                return
            self._released.add(job_id)
            if job_id in self._running:
                return
        self._forget(job_id)

    def _forget(self, job_id: str) -> None:
        with self._lock:
            self._durable.discard(job_id)
            self._released.discard(job_id)
            self._replayed_steers.pop(job_id, None)
        self._spool.forget(job_id)

    def survives_restart(self, job_id: str) -> bool:
        with self._lock:
            if job_id not in self._durable or job_id in self._unsaved:
                return False
            process = self._processes.get(job_id)
        # Without a process it is queued or about to start: its request is on disk.
        return process is None or isinstance(process, DetachedProcess)

    def auxiliary_job_count(self) -> int:
        with self._lock:
            return sum(
                1 for job_id in self._processes
                if job_id not in self._durable and not self._states[job_id].status.is_terminal
            )

    def adopted_process(self, job_id: str) -> DetachedProcess | None:
        with self._lock:
            return self._adopted.pop(job_id, None)

    def spawn(
        self, job_id: str, argv: list[str], *, cwd: str | None, stdin: bool = True
    ) -> subprocess.Popen[str] | DetachedProcess | None:
        """Start the agent, apart from the Bridge when possible; None if it was cancelled."""
        process: subprocess.Popen[str] | DetachedProcess | None = None
        if job_id in self._durable:
            try:
                process = self._spool.launch(job_id, argv, cwd=cwd, stdin=stdin, timeout=self._timeout_seconds)
            except LaunchError as exc:
                log.warning("trabajo %s sin ejecutor aparte: %s", job_id, exc)
                self._forget(job_id)
        with self._lock:
            if not self._is_cancelled(job_id):
                self._processes[job_id] = process or subprocess.Popen(
                    argv,
                    cwd=cwd,
                    stdin=subprocess.PIPE if stdin else None,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                    start_new_session=True,
                )
                return self._processes[job_id]
        if process is not None:
            process.stop(why="cancel")
        return None

    def replay_done(self, job_id: str) -> None:
        """The journal was re-read up to where it was: from here on, everything is live."""
        with self._lock:
            if self._replaying.pop(job_id, None) is None:
                return
            current = self._states.get(job_id)
        if current is not None:
            self._set_state(job_id, status=current.status)

    def live_snapshot(self, job_id: str) -> ExecutionSnapshot:
        with self._lock:
            return self._snapshot_from_state(job_id, self._states.get(job_id))

    def mark_cancelled(self, job_id: str) -> None:
        self._set_state(
            job_id,
            status=JobStatus.CANCELLED,
            error="Cancelled by user.",
            phase="Cancelled",
            latest_activity="Execution was cancelled by the user.",
        )

    def record_steer(self, job_id: str, steer_id: str, meta: dict) -> None:
        """An instruction delivered by a previous Bridge, back in its place."""
        with self._lock:
            self._replayed_steers.setdefault(job_id, []).append({**meta, "at": activity_log.record_time.at})
        self._record_steer_activity(job_id, steer_id, str(meta.get("display") or meta["text"]))

    def replayed_steers(self, job_id: str) -> list[dict]:
        with self._lock:
            return list(self._replayed_steers.get(job_id, ()))

    def _record_steer_activity(self, job_id: str, steer_id: str, text: str) -> None:
        self._record_activity(
            job_id,
            activity_entry(f"steer-{steer_id}", "steer", text.strip(), "", "completed"),
        )

    def get_status(self, job_id: str) -> JobStatus:
        state = self._shown_state(job_id)
        return state.status if state else JobStatus.FAILED

    def get_result(self, job_id: str) -> str | None:
        state = self._shown_state(job_id)
        return state.response if state else None

    def get_error(self, job_id: str) -> str | None:
        state = self._shown_state(job_id)
        return state.error if state else "Unknown job id."

    def has_job(self, job_id: str) -> bool:
        return self._get_state(job_id) is not None

    def get_provider_session_id(self, job_id: str) -> str | None:
        state = self._shown_state(job_id)
        return state.provider_session_id if state else None

    def get_phase(self, job_id: str) -> str | None:
        state = self._shown_state(job_id)
        return state.phase if state else None

    def get_latest_activity(self, job_id: str) -> str | None:
        state = self._shown_state(job_id)
        return state.latest_activity if state else None

    def get_snapshot(self, job_id: str) -> ExecutionSnapshot:
        with self._lock:
            return self._snapshot_from_state(job_id, self._shown_state(job_id))

    def watch_job(
        self,
        job_id: str,
        on_change: Callable[[ExecutionSnapshot], None],
    ) -> Callable[[], None] | None:
        with self._lock:
            self._subscribers.setdefault(job_id, []).append(on_change)
            snapshot = self._snapshot_from_state(job_id, self._shown_state(job_id))

        if snapshot is not None:
            on_change(snapshot)

        def unsubscribe() -> None:
            with self._lock:
                listeners = self._subscribers.get(job_id)
                if listeners is None:
                    return
                try:
                    listeners.remove(on_change)
                except ValueError:
                    return
                if not listeners:
                    self._subscribers.pop(job_id, None)

        return unsubscribe

    def supports_job_cancellation(self) -> bool:
        return True

    def supports_job_steering(self) -> bool:
        return True

    def supports_interactions(self) -> bool:
        return True

    def register_interaction(
        self, job_id: str, request_id: str, responder: Callable[[dict], None]
    ) -> None:
        with self._lock:
            self._interactions.setdefault(job_id, {})[request_id] = responder

    def waits_for_user(self, *job_ids: str | None) -> bool:
        with self._lock:
            return any(self._interactions.get(job_id) for job_id in job_ids if job_id)

    def drop_interaction(self, job_id: str, request_id: str) -> bool:
        with self._lock:
            pending = self._interactions.get(job_id, {})
            return pending.pop(request_id, None) is not None

    def deny_interactions(self, job_id: str) -> None:
        """What a stopped answer was asking for no longer needs a reply from the user."""
        with self._lock:
            pending = list(self._interactions.get(job_id, ()))
        for request_id in pending:
            self.respond_interaction(job_id, request_id, {"action": "deny", "message": "El usuario detuvo este pedido."})

    def clear_interactions(self, job_id: str) -> None:
        with self._lock:
            self._interactions.pop(job_id, None)

    def respond_interaction(self, job_id: str, request_id: str, decision: dict) -> bool:
        """Answer a pending agent request (permission, question or plan)."""
        with self._lock:
            responder = self._interactions.get(job_id, {}).pop(request_id, None)
        if responder is None:
            return False
        try:
            responder(decision)
        except ValueError:
            # Invalid decision: keep the request pending so it can be answered.
            self.register_interaction(job_id, request_id, responder)
            raise
        except OSError:
            return False
        return True

    def steer_job(
        self,
        job_id: str,
        message: str,
        *,
        display_text: str | None = None,
        message_id: str | None = None,
    ) -> bool:
        """Add a user instruction to the running turn without stopping it.

        Returns True only when the agent accepted the instruction: Claude got it
        on its open stream-json input, or Codex acknowledged ``turn/steer``.
        """
        text = message.strip()
        if not text:
            return False
        with self._lock:
            current = self._states.get(job_id)
            process = self._processes.get(self._aboard.get(job_id, (job_id,))[0])
            target = self._steer_targets.get(job_id)
            claude_steerer = self._claude_steerers.get(job_id)
        # The same message always gets the same id: a retry after a restart is
        # recognized instead of being delivered twice.
        steer_id = str(uuid5(NAMESPACE_OID, message_id) if message_id else uuid4())
        display = (display_text or text).strip()
        if (
            current is None
            or current.status.is_terminal
            or process is None
            or process.poll() is not None
        ):
            return False
        if claude_steerer is not None:
            try:
                accepted = bool(claude_steerer(text, steer_id, display, message_id))
            except (OSError, ValueError):
                accepted = False
        elif target is not None:
            accepted = self._steer_app_server_turn(
                job_id, process, target, text, steer_id=steer_id, display=display, message_id=message_id
            )
        else:
            return False
        if not accepted:
            return False
        self._record_steer_activity(job_id, steer_id, display)
        return True

    def _steer_app_server_turn(
        self,
        job_id: str,
        process: subprocess.Popen[str],
        target: tuple[str, str],
        text: str,
        *,
        steer_id: str | None = None,
        display: str | None = None,
        message_id: str | None = None,
        timeout_seconds: float = 10.0,
    ) -> bool:
        thread_id, turn_id = target
        request_id = f"steer-{steer_id or uuid4()}"
        if isinstance(process, DetachedProcess) and request_id in process.inputs:
            return True  # A previous Bridge already delivered it.
        waiter: list = [threading.Event(), None]
        with self._lock:
            self._pending_steer_requests[request_id] = waiter
        try:
            self._app_server_send(
                process,
                {
                    "id": request_id,
                    "method": "turn/steer",
                    "params": {
                        "threadId": thread_id,
                        "expectedTurnId": turn_id,
                        "input": [{"type": "text", "text": text}],
                    },
                },
                meta={"kind": "steer", "text": text, "display": display or text, "message_id": message_id},
            )
        except (OSError, ValueError, _AppServerRequestError):
            with self._lock:
                self._pending_steer_requests.pop(request_id, None)
            return False
        # The job thread reads stdout and resolves the request: only an explicit
        # success counts, so a turn that just ended never swallows the message.
        acknowledged = waiter[0].wait(timeout_seconds)
        with self._lock:
            self._pending_steer_requests.pop(request_id, None)
        return acknowledged and waiter[1] is None

    def _resolve_pending_steer(self, payload: dict[str, object]) -> bool:
        request_id = payload.get("id")
        if not isinstance(request_id, str) or "method" in payload:
            return False
        with self._lock:
            waiter = self._pending_steer_requests.get(request_id)
            replayed = self._pending_replayed_steers.pop(request_id, None)
        if replayed is not None and payload.get("error") is None:
            self.record_steer(replayed["job_id"], request_id.removeprefix("steer-"), replayed["meta"])
        if waiter is None:
            return replayed is not None
        error = payload.get("error")
        if error is not None:
            message = error.get("message") if isinstance(error, dict) else None
            waiter[1] = str(message or "turn/steer was rejected.")
        waiter[0].set()
        return True

    def _record_token_usage(self, job_id: str, params: object) -> None:
        if not isinstance(params, dict):
            return
        usage = params.get("tokenUsage")
        last = usage.get("last") if isinstance(usage, dict) else None
        if not isinstance(last, dict):
            return

        def as_int(key: str) -> int:
            value = last.get(key)
            return int(value) if isinstance(value, (int, float)) else 0

        with self._lock:
            totals = self._token_usage.setdefault(
                job_id, {"input": 0, "cached": 0, "output": 0, "reasoning": 0}
            )
            totals["input"] += as_int("inputTokens")
            totals["cached"] += as_int("cachedInputTokens")
            totals["output"] += as_int("outputTokens")
            totals["reasoning"] += as_int("reasoningOutputTokens")
            snapshot = dict(totals)

        def compact(value: int) -> str:
            if value >= 1_000_000:
                return f"{value / 1_000_000:.1f}M"
            if value >= 1_000:
                return f"{value / 1_000:.1f}k"
            return str(value)

        title = f"{compact(snapshot['input'])} entrada · {compact(snapshot['output'])} salida"
        if snapshot["reasoning"]:
            title += f" ({compact(snapshot['reasoning'])} razonamiento)"
        self._record_activity(
            job_id,
            activity_entry("usage", "usage", title, json.dumps(snapshot), "completed"),
        )

    def cancel_job(self, job_id: str) -> bool:
        with self._lock:
            current = self._states.get(job_id)
            process = self._processes.get(job_id)
            aboard = self._aboard.get(job_id)

        if current is None or current.status.is_terminal:
            return False

        if aboard is not None:
            aboard[1]()  # Only this answer: the process belongs to another job and its background tasks go on.
            self.mark_cancelled(job_id)
            return True

        if isinstance(process, DetachedProcess):
            process.stop(why="cancel")  # On disk first: it holds even if the Bridge dies now.
        self.mark_cancelled(job_id)

        if process is not None:
            self._terminate_process_tree(process)
        else:
            self._remove_queued_job(job_id)

        return True

    def supports_submission_lookup(self) -> bool:
        return True

    def get_job_id_by_submission_token(self, submission_token: str) -> str | None:
        with self._lock:
            return self._submission_tokens.get(submission_token)

    def _start_execution(
        self,
        job_id: str,
        *,
        provider_session_id_override: str | None = None,
    ) -> None:
        with self._lock:
            execution = self._queued_executions.get(job_id)

        if execution is None:
            return

        resolved_provider_session_id = (
            provider_session_id_override
            if provider_session_id_override is not None
            else execution.provider_session_id
        )
        with self._lock:
            self._running.add(job_id)
        worker = threading.Thread(
            target=self._run_saved_job,
            args=(
                job_id,
                execution.message,
                execution.image_paths,
                execution.cleanup_paths,
                resolved_provider_session_id,
                execution.model,
                execution.codex_options,
                execution.workdir,
            ),
            daemon=True,
        )
        worker.start()

    def _run_saved_job(self, job_id: str, *args) -> None:
        try:
            waiter = self._unsaved.get(job_id)
            if waiter is not None and not waiter.wait(SAVE_SECONDS):
                self._unsaved.pop(job_id, None)
                self._set_state(
                    job_id,
                    status=JobStatus.FAILED,
                    error="El pedido no quedó guardado en el chat y no se ejecutó.",
                    phase="Failed",
                )
                with self._lock:
                    self._released.add(job_id)
                return
            self._run_job(job_id, *args)
        finally:
            with self._lock:
                self._running.discard(job_id)
                self._replaying.pop(job_id, None)
                unused = self._adopted.pop(job_id, None)
                forget = job_id in self._released
            if unused is not None:  # Cancelled before anyone read it.
                unused.stop(why="cancel")
            if forget:
                self._forget(job_id)

    def _run_job(
        self,
        job_id: str,
        message: str,
        image_paths: list[str] | None = None,
        cleanup_paths: list[str] | None = None,
        provider_session_id: str | None = None,
        model: str | None = None,
        codex_options: CodexRunOptions | None = None,
        workdir: str | None = None,
    ) -> None:
        if self._is_cancelled(job_id):
            return
        if provider_session_id and not session_matches_model(provider_session_id, model):
            provider_session_id = None
        if is_claude_model(model):
            from backend.app.infrastructure.execution.claude_runner import run_claude

            run_claude(
                self, job_id, _message_with_mobile_file_context(message),
                image_paths=image_paths, cleanup_paths=cleanup_paths,
                provider_session_id=provider_session_id, model=model,
                codex_options=codex_options, workdir=workdir or self._workdir,
            )
            return
        self._set_state(
            job_id,
            status=JobStatus.RUNNING,
            phase="Starting Codex CLI",
            latest_activity="Launching the local Codex subprocess.",
            provider_session_id=provider_session_id,
        )
        if self._should_use_app_server(
            image_paths=image_paths,
            codex_options=codex_options,
        ):
            self._run_job_with_app_server(
                job_id,
                message,
                cleanup_paths=cleanup_paths,
                provider_session_id=provider_session_id,
                model=model,
                codex_options=codex_options,
                workdir=workdir,
            )
            return

        self._run_job_with_exec(
            job_id,
            message,
            image_paths=image_paths,
            cleanup_paths=cleanup_paths,
            provider_session_id=provider_session_id,
            model=model,
            codex_options=codex_options,
            workdir=workdir,
        )

    def _run_job_with_exec(
        self,
        job_id: str,
        message: str,
        *,
        image_paths: list[str] | None = None,
        cleanup_paths: list[str] | None = None,
        provider_session_id: str | None = None,
        model: str | None = None,
        codex_options: CodexRunOptions | None = None,
        workdir: str | None = None,
    ) -> None:
        output_path: str | None = None
        resolved_workdir = workdir or self._workdir
        try:
            process = self.adopted_process(job_id)
            stdin_prompt: str | None = None
            command_parts: list[str] = []
            adopted_request = self._spool.request(job_id) if process is not None else {}
            if process is not None:
                output_path = adopted_request.get("output_path")
            else:
                if resolved_workdir:
                    sync_repo_skills(
                        Path.home(),
                        repo_root=Path(resolved_workdir).resolve(),
                    )
                command_parts, output_path, stdin_prompt = self._build_command(
                    _message_with_skill_mentions(message, codex_options),
                    image_paths=image_paths,
                    provider_session_id=provider_session_id,
                    model=model,
                    codex_options=codex_options,
                )
                if job_id in self._durable:
                    self._spool.update(job_id, output_path=output_path, stdin_prompt=stdin_prompt)

            if self._is_cancelled(job_id):
                return

            try:
                if process is None:
                    process = self.spawn(
                        job_id, command_parts, cwd=resolved_workdir, stdin=stdin_prompt is not None
                    )
                    if process is None:
                        return
                else:
                    with self._lock:
                        self._processes[job_id] = process
                    if "request" not in process.inputs:
                        stdin_prompt = adopted_request.get("stdin_prompt")
            except FileNotFoundError as exc:
                if self._is_cancelled(job_id):
                    return
                self._set_state(
                    job_id,
                    status=JobStatus.FAILED,
                    error=f"Codex command not found: {exc}",
                    phase="Failed",
                    latest_activity="The configured Codex command was not found.",
                )
                return
            except Exception as exc:  # pragma: no cover - defensive path
                if self._is_cancelled(job_id):
                    return
                self._set_state(
                    job_id,
                    status=JobStatus.FAILED,
                    error=f"Unexpected execution error: {exc}",
                    phase="Failed",
                    latest_activity="The local Codex subprocess could not be started.",
                )
                return

            self._read_replay(job_id, process)
            stdout_lines: list[str] = []
            stderr_lines: list[str] = []
            stdout_thread = threading.Thread(
                target=self._consume_stream,
                args=(job_id, process.stdout, stdout_lines, True),
                daemon=True,
            )
            stderr_thread = threading.Thread(
                target=self._consume_stream,
                args=(job_id, process.stderr, stderr_lines, False),
                daemon=True,
            )
            stdout_thread.start()
            stderr_thread.start()
            if stdin_prompt is not None and process.stdin is not None:
                try:
                    write_line(process, stdin_prompt, id="request")
                    process.stdin.close()
                except OSError:
                    if self._is_cancelled(job_id):
                        return

            try:
                if isinstance(process, DetachedProcess):
                    return_code = process.wait()
                    if process.timed_out:
                        raise subprocess.TimeoutExpired("codex", self._timeout_seconds or 0)
                elif self._timeout_seconds is None or self._timeout_seconds <= 0:
                    return_code = process.wait()
                else:
                    return_code = process.wait(timeout=self._timeout_seconds)
            except subprocess.TimeoutExpired:
                self._terminate_process_tree(process, kill=True)
                stdout_thread.join(timeout=1)
                stderr_thread.join(timeout=1)
                if self._is_cancelled(job_id):
                    return
                self._set_state(
                    job_id,
                    status=JobStatus.FAILED,
                    error=f"Execution timed out after {self._timeout_seconds} seconds.",
                    phase="Timed out",
                    latest_activity="The Codex subprocess exceeded the configured timeout.",
                )
                return

            stdout_thread.join(timeout=1)
            stderr_thread.join(timeout=1)

            if self._is_cancelled(job_id):
                return

            stdout_text = "\n".join(stdout_lines).strip()
            stderr_text = "\n".join(stderr_lines).strip()
            resolved_provider_session_id = self._extract_provider_session_id(
                stdout_text
            )
            output = self._resolve_output(
                output_path=output_path,
                stdout_text=stdout_text,
                stderr_text=stderr_text,
            )

            if return_code == 0:
                self._set_state(
                    job_id,
                    status=JobStatus.COMPLETED,
                    response=output or "Execution completed with no output.",
                    provider_session_id=resolved_provider_session_id
                    or provider_session_id,
                    phase="Completed",
                    latest_activity="Codex returned a final response.",
                )
                return

            if self._is_cancelled(job_id):
                return
            self._set_state(
                job_id,
                status=JobStatus.FAILED,
                error=output or f"Codex exited with code {return_code}.",
                provider_session_id=resolved_provider_session_id or provider_session_id,
                phase="Failed",
                latest_activity=self._first_non_empty(stderr_lines)
                or "Codex exited with a non-zero status.",
            )
        finally:
            with self._lock:
                self._processes.pop(job_id, None)
                self._steer_targets.pop(job_id, None)
                self._token_usage.pop(job_id, None)
            self._cleanup_output_file(output_path)
            self._cleanup_paths(cleanup_paths)

    def _run_job_with_app_server(
        self,
        job_id: str,
        message: str,
        *,
        cleanup_paths: list[str] | None = None,
        provider_session_id: str | None = None,
        model: str | None = None,
        codex_options: CodexRunOptions | None = None,
        workdir: str | None = None,
    ) -> None:
        process: subprocess.Popen[str] | None = None
        stderr_lines: list[str] = []
        response_buffer = ""
        final_response: str | None = None
        turn_completed = False
        thread_id = provider_session_id
        resolved_workdir = workdir or self._workdir
        final_agent_message_item_ids: set[str] = set()
        non_final_agent_message_item_ids: set[str] = set()

        def response_buffer_setter(value: str) -> None:
            nonlocal response_buffer
            response_buffer = value

        def final_response_setter(value: str | None) -> None:
            nonlocal final_response
            final_response = value

        def turn_completed_setter() -> None:
            nonlocal turn_completed
            turn_completed = True

        try:
            # Reconnected: the exchange below is repeated against the journal, and
            # what was already sent (same id) is not sent again.
            process = self.adopted_process(job_id)
            if process is not None:
                with self._lock:
                    self._processes[job_id] = process
            else:
                if resolved_workdir:
                    sync_repo_skills(
                        Path.home(),
                        repo_root=Path(resolved_workdir).resolve(),
                    )
                process = self.spawn(
                    job_id,
                    self._build_app_server_command(codex_options=codex_options),
                    cwd=resolved_workdir,
                )
                if process is None:
                    return
            self._read_replay(job_id, process)

            stderr_thread = threading.Thread(
                target=self._consume_stream,
                args=(job_id, process.stderr, stderr_lines, False),
                daemon=True,
            )
            stderr_thread.start()

            self._app_server_send(
                process,
                {
                    "id": "initialize",
                    "method": "initialize",
                    "params": {
                        "clientInfo": {
                            "name": "codex-mobile-bridge",
                            "title": "Codex Mobile Bridge",
                            "version": "0.1.0",
                        },
                        "capabilities": {
                            "experimentalApi": True,
                        },
                    },
                },
            )
            self._await_app_server_response(
                process,
                request_id="initialize",
                job_id=job_id,
                response_buffer_ref=lambda: response_buffer,
                set_response_buffer=lambda value: None,
                set_final_response=lambda value: None,
                mark_turn_completed=lambda: None,
                final_agent_message_item_ids=final_agent_message_item_ids,
                non_final_agent_message_item_ids=non_final_agent_message_item_ids,
            )
            self._app_server_send(process, {"method": "initialized"})

            if provider_session_id:
                self._app_server_send(
                    process,
                    {
                        "id": "thread-resume",
                        "method": "thread/resume",
                        "params": {
                            "threadId": provider_session_id,
                            "cwd": resolved_workdir,
                            "approvalPolicy": self._approval_policy_for_app_server(
                                self._resume_args
                            ),
                            "sandbox": self._app_server_thread_sandbox(
                                self._resume_args
                            ),
                        },
                    },
                )
                try:
                    thread_id = self._await_thread_response(
                        process,
                        request_id="thread-resume",
                        job_id=job_id,
                        response_buffer_ref=lambda: response_buffer,
                        set_response_buffer=lambda value: None,
                        set_final_response=lambda value: None,
                        mark_turn_completed=lambda: None,
                        final_agent_message_item_ids=final_agent_message_item_ids,
                        non_final_agent_message_item_ids=non_final_agent_message_item_ids,
                    )
                except _AppServerRequestError:
                    thread_id = None

            if thread_id is None:
                self._app_server_send(
                    process,
                    {
                        "id": "thread-start",
                        "method": "thread/start",
                        "params": {
                            "cwd": resolved_workdir,
                            "model": model,
                            "approvalPolicy": self._approval_policy_for_app_server(
                                self._exec_args
                            ),
                            "sandbox": self._app_server_thread_sandbox(self._exec_args),
                            "experimentalRawEvents": False,
                        },
                    },
                )
                thread_id = self._await_thread_response(
                    process,
                    request_id="thread-start",
                    job_id=job_id,
                    response_buffer_ref=lambda: response_buffer,
                    set_response_buffer=lambda value: None,
                    set_final_response=lambda value: None,
                    mark_turn_completed=lambda: None,
                    final_agent_message_item_ids=final_agent_message_item_ids,
                    non_final_agent_message_item_ids=non_final_agent_message_item_ids,
                )

            if self._is_cancelled(job_id):
                return

            self._set_state(
                job_id,
                status=JobStatus.RUNNING,
                provider_session_id=thread_id,
                phase="Reasoning",
                latest_activity="Codex started working on the current turn.",
            )

            reasoning_effort = self._reasoning_effort_for_job(codex_options)
            is_compact = message.strip().lower() == "/compact"
            if is_compact:
                # Native compaction, same as the CLI's /compact: the thread's
                # history is summarized by Codex itself, not by a prompt.
                self._set_state(
                    job_id,
                    status=JobStatus.RUNNING,
                    provider_session_id=thread_id,
                    phase="Compacting",
                    latest_activity="Compactando la conversación.",
                )
            self._app_server_send(
                process,
                {
                    "id": "turn-start",
                    "method": "thread/compact/start",
                    "params": {"threadId": thread_id},
                }
                if is_compact
                else {
                    "id": "turn-start",
                    "method": "turn/start",
                    "params": {
                        "threadId": thread_id,
                        "input": _app_server_input_items(
                            message,
                            codex_options,
                            resolved_workdir,
                        ),
                        "cwd": resolved_workdir,
                        "approvalPolicy": self._approval_policy_for_app_server(
                            self._resume_args
                            if provider_session_id
                            else self._exec_args
                        ),
                        "sandboxPolicy": self._app_server_turn_sandbox_policy(
                            self._resume_args
                            if provider_session_id
                            else self._exec_args,
                            workdir=resolved_workdir,
                            codex_options=codex_options,
                        ),
                        "model": model,
                        "effort": reasoning_effort,
                    },
                },
            )
            self._await_app_server_response(
                process,
                request_id="turn-start",
                job_id=job_id,
                response_buffer_ref=lambda: response_buffer,
                set_response_buffer=lambda value: response_buffer_setter(value),
                set_final_response=lambda value: final_response_setter(value),
                mark_turn_completed=lambda: turn_completed_setter(),
                final_agent_message_item_ids=final_agent_message_item_ids,
                non_final_agent_message_item_ids=non_final_agent_message_item_ids,
            )

            if (
                self._timeout_seconds is None
                or self._timeout_seconds <= 0
                or isinstance(process, DetachedProcess)  # It carries its own deadline.
            ):
                self._stream_app_server_notifications(
                    process,
                    job_id=job_id,
                    thread_id=thread_id,
                    response_buffer_ref=lambda: response_buffer,
                    set_response_buffer=lambda value: response_buffer_setter(value),
                    set_final_response=lambda value: final_response_setter(value),
                    mark_turn_completed=lambda: turn_completed_setter(),
                    final_agent_message_item_ids=final_agent_message_item_ids,
                    non_final_agent_message_item_ids=non_final_agent_message_item_ids,
                )
            else:
                self._stream_app_server_notifications(
                    process,
                    job_id=job_id,
                    thread_id=thread_id,
                    response_buffer_ref=lambda: response_buffer,
                    set_response_buffer=lambda value: response_buffer_setter(value),
                    set_final_response=lambda value: final_response_setter(value),
                    mark_turn_completed=lambda: turn_completed_setter(),
                    timeout_seconds=self._timeout_seconds,
                    final_agent_message_item_ids=final_agent_message_item_ids,
                    non_final_agent_message_item_ids=non_final_agent_message_item_ids,
                )

            if self._is_cancelled(job_id):
                return

            completed_response = (
                final_response
                or response_buffer.strip()
                or (
                    "Conversación compactada: Codex resumió el historial y sigue con el mismo hilo."
                    if is_compact
                    else "Execution completed with no output."
                )
            )
            self._set_state(
                job_id,
                status=JobStatus.COMPLETED,
                response=completed_response,
                provider_session_id=thread_id,
                phase="Completed",
                latest_activity="Codex returned a final response.",
            )
        except FileNotFoundError as exc:
            if self._is_cancelled(job_id):
                return
            self._set_state(
                job_id,
                status=JobStatus.FAILED,
                error=f"Codex command not found: {exc}",
                phase="Failed",
                latest_activity="The configured Codex command was not found.",
            )
        except subprocess.TimeoutExpired:
            if process is not None:
                self._terminate_process_tree(process, kill=True)
            if self._is_cancelled(job_id):
                return
            self._set_state(
                job_id,
                status=JobStatus.FAILED,
                error=f"Execution timed out after {self._timeout_seconds} seconds.",
                provider_session_id=thread_id,
                phase="Timed out",
                latest_activity="The Codex subprocess exceeded the configured timeout.",
            )
        except _AppServerRequestError as exc:
            if self._is_cancelled(job_id):
                return
            fallback_error = self._first_non_empty(stderr_lines) or str(exc)
            self._set_state(
                job_id,
                status=JobStatus.FAILED,
                error=fallback_error,
                provider_session_id=thread_id,
                phase="Failed",
                latest_activity=str(exc),
            )
        except Exception as exc:  # pragma: no cover - defensive path
            if self._is_cancelled(job_id):
                return
            fallback_error = (
                self._first_non_empty(stderr_lines)
                or f"Unexpected execution error: {exc}"
            )
            self._set_state(
                job_id,
                status=JobStatus.FAILED,
                error=fallback_error,
                provider_session_id=thread_id,
                phase="Failed",
                latest_activity="The local Codex app-server could not be started.",
            )
        finally:
            with self._lock:
                self._processes.pop(job_id, None)
                self._steer_targets.pop(job_id, None)
                self._token_usage.pop(job_id, None)
            if process is not None and process.poll() is None:
                self._terminate_process_tree(process)
            self._cleanup_paths(cleanup_paths)

    def _read_replay(self, job_id: str, process: subprocess.Popen[str] | DetachedProcess) -> None:
        """What a previous Bridge sent to this Codex, at its exact place in the conversation."""
        if not isinstance(process, DetachedProcess):
            return

        def on_input(item: dict, delivered: bool) -> None:
            meta = item.get("meta") or {}
            if item.get("op") == "stop" and item.get("why") == "cancel":
                self.mark_cancelled(job_id)
            elif delivered and meta.get("kind") == "steer":
                # It counts once Codex acknowledges it.
                with self._lock:
                    self._pending_replayed_steers[item["id"]] = {"job_id": job_id, "meta": meta}

        process.on_input = on_input
        process.on_live = lambda: self.replay_done(job_id)

    def _terminate_process_tree(
        self,
        process: subprocess.Popen[str] | DetachedProcess,
        *,
        kill: bool = False,
    ) -> None:
        if isinstance(process, DetachedProcess):
            process.stop(kill=kill)
            return
        if process.poll() is not None:
            return
        signal_to_send = signal.SIGKILL if kill else signal.SIGTERM
        try:
            os.killpg(process.pid, signal_to_send)
        except ProcessLookupError:
            return
        except OSError:
            try:
                if kill:
                    process.kill()
                else:
                    process.terminate()
            except OSError:
                return
        try:
            process.wait(timeout=1)
        except (OSError, subprocess.TimeoutExpired):
            if kill:
                return
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                try:
                    process.kill()
                except OSError:
                    pass

    def _should_use_app_server(
        self,
        *,
        image_paths: list[str] | None,
        codex_options: CodexRunOptions | None,
    ) -> bool:
        if not self._use_exec_mode:
            return False
        if self._streaming_mode == "exec":
            return False
        if image_paths:
            return False
        if codex_options is not None and codex_options.normalized().search_enabled:
            return False
        if self._streaming_mode == "app_server":
            return True
        base_parts = shlex.split(self._command)
        if not base_parts:
            return False
        return Path(base_parts[0]).name == "codex"

    def _build_command(
        self,
        message: str,
        *,
        image_paths: list[str] | None = None,
        provider_session_id: str | None = None,
        model: str | None = None,
        codex_options: CodexRunOptions | None = None,
    ) -> tuple[list[str], str | None, str | None]:
        base_parts = shlex.split(self._command)
        image_args = self._build_image_args(image_paths)
        model_args = ["--model", model] if model else []
        codex_args = self._build_codex_args(
            codex_options,
            include_default_reasoning_effort=self._use_exec_mode,
        )

        if not self._use_exec_mode:
            return (
                [*base_parts, *model_args, *codex_args, message, *image_args],
                None,
                None,
            )

        file_descriptor, output_path = tempfile.mkstemp(
            prefix="codex-last-message-",
            suffix=".txt",
        )
        os.close(file_descriptor)

        if provider_session_id:
            resume_options = [
                *shlex.split(self._resume_args),
                "--json",
                "-o",
                output_path,
            ]
            exec_parts = [
                *base_parts,
                "exec",
                "resume",
                *resume_options,
                *model_args,
                *codex_args,
                provider_session_id,
                "-",
                *image_args,
            ]
        else:
            exec_options = [*shlex.split(self._exec_args), "--json", "-o", output_path]
            exec_parts = [
                *base_parts,
                "exec",
                *exec_options,
                *model_args,
                *codex_args,
                "-",
                *image_args,
            ]
        return exec_parts, output_path, _message_with_mobile_file_context(message)

    def _build_app_server_command(
        self,
        *,
        codex_options: CodexRunOptions | None,
    ) -> list[str]:
        return [
            *shlex.split(self._command),
            *self._build_app_server_config_args(codex_options),
            "app-server",
            "--listen",
            "stdio://",
            *self._build_app_server_profile_args(codex_options),
        ]

    def _build_app_server_config_args(
        self,
        codex_options: CodexRunOptions | None,
    ) -> list[str]:
        normalized = codex_options.normalized() if codex_options is not None else None
        overrides = [
            override
            for override in (normalized.config_overrides if normalized else ())
            if override.partition("=")[0].strip() != "model_reasoning_effort"
        ]
        has_sandbox_override = any(
            override.partition("=")[0].strip() == "sandbox_mode"
            for override in overrides
        )
        args: list[str] = []
        if (
            not has_sandbox_override
            and self._sandbox_for_app_server(self._exec_args) == "danger-full-access"
        ):
            args.extend(["-c", 'sandbox_mode="danger-full-access"'])
        for override in overrides:
            args.extend(["-c", override])
        return args

    def _build_app_server_profile_args(
        self,
        codex_options: CodexRunOptions | None,
    ) -> list[str]:
        if codex_options is None:
            return []

        normalized = codex_options.normalized()
        args: list[str] = []
        if normalized.profile:
            args.extend(["--profile", normalized.profile])
        return args

    def _build_codex_args(
        self,
        codex_options: CodexRunOptions | None,
        *,
        include_default_reasoning_effort: bool = True,
    ) -> list[str]:
        normalized = codex_options.normalized() if codex_options is not None else None
        codex_args: list[str] = []
        if normalized is not None and normalized.profile:
            codex_args.extend(["--profile", normalized.profile])
        if normalized is not None and normalized.search_enabled:
            codex_args.append("--search")
        overrides = [
            override
            for override in (normalized.config_overrides if normalized else ())
            if override.partition("=")[0].strip() != "model_reasoning_effort"
        ]
        if include_default_reasoning_effort:
            overrides.append('model_reasoning_effort="medium"')
        for override in overrides:
            codex_args.extend(["-c", override])
        return codex_args

    def _build_image_args(self, image_paths: list[str] | None) -> list[str]:
        if not image_paths:
            return []

        image_args: list[str] = []
        for image_path in image_paths:
            image_args.extend(["-i", image_path])
        return image_args

    def _reasoning_effort_for_job(
        self,
        codex_options: CodexRunOptions | None,
    ) -> str | None:
        # Enforce the same policy for app-server turns and CLI executions.
        return self._default_reasoning_effort

    def _approval_policy_for_app_server(self, args: str) -> str | None:
        parts = shlex.split(args)
        if "--dangerously-bypass-approvals-and-sandbox" in parts:
            return "never"
        if "--full-auto" in parts:
            return "on-request"
        for index, part in enumerate(parts):
            if part in {"-a", "--ask-for-approval"} and index + 1 < len(parts):
                return parts[index + 1]
        return None

    def _sandbox_for_app_server(self, args: str) -> str | None:
        parts = shlex.split(args)
        if "--dangerously-bypass-approvals-and-sandbox" in parts:
            return "danger-full-access"
        if "--full-auto" in parts:
            return "workspace-write"
        for index, part in enumerate(parts):
            if part in {"-s", "--sandbox"} and index + 1 < len(parts):
                return parts[index + 1]
        return None

    def _app_server_thread_sandbox(self, args: str) -> str | None:
        return self._sandbox_for_app_server(args)

    def _app_server_turn_sandbox_policy(
        self,
        args: str,
        *,
        workdir: str | None,
        codex_options: CodexRunOptions | None = None,
    ) -> dict[str, object] | None:
        sandbox = self._sandbox_for_codex_options(codex_options)
        if sandbox is None:
            sandbox = self._sandbox_for_app_server(args)
        if sandbox == "danger-full-access":
            return {"type": "dangerFullAccess"}
        if sandbox == "read-only":
            return {"type": "readOnly", "networkAccess": False}
        if sandbox == "workspace-write":
            writable_roots = [str(Path(workdir).resolve())] if workdir else []
            return {
                "type": "workspaceWrite",
                "writableRoots": writable_roots,
                "networkAccess": False,
                "excludeTmpdirEnvVar": False,
                "excludeSlashTmp": False,
            }
        return None

    def _sandbox_for_codex_options(
        self,
        codex_options: CodexRunOptions | None,
    ) -> str | None:
        normalized = codex_options.normalized() if codex_options is not None else None
        if normalized is None:
            return None
        for override in normalized.config_overrides:
            key, _, value = override.partition("=")
            if key.strip() != "sandbox_mode":
                continue
            return value.strip().strip('"').strip("'") or None
        return None

    def _app_server_send(
        self,
        process: subprocess.Popen[str],
        payload: dict[str, object],
        *,
        meta: dict | None = None,
    ) -> None:
        if process.stdin is None:
            raise _AppServerRequestError("Codex app-server stdin is not available.")
        request_id = str(payload.get("id") or payload.get("method"))
        with self._stdin_lock:
            if not write_line(process, json.dumps(payload) + "\n", id=request_id, meta=meta):
                raise _AppServerRequestError("Codex app-server is not running.")

    def _await_thread_response(
        self,
        process: subprocess.Popen[str],
        *,
        request_id: str,
        job_id: str,
        response_buffer_ref: Callable[[], str],
        set_response_buffer: Callable[[str], None],
        set_final_response: Callable[[str | None], None],
        mark_turn_completed: Callable[[], None],
        final_agent_message_item_ids: set[str],
        non_final_agent_message_item_ids: set[str],
    ) -> str:
        payload = self._await_app_server_response(
            process,
            request_id=request_id,
            job_id=job_id,
            response_buffer_ref=response_buffer_ref,
            set_response_buffer=set_response_buffer,
            set_final_response=set_final_response,
            mark_turn_completed=mark_turn_completed,
            final_agent_message_item_ids=final_agent_message_item_ids,
            non_final_agent_message_item_ids=non_final_agent_message_item_ids,
        )
        result = payload.get("result")
        if not isinstance(result, dict):
            raise _AppServerRequestError(
                f"Codex app-server returned no result for {request_id}."
            )
        thread = result.get("thread")
        if not isinstance(thread, dict):
            raise _AppServerRequestError(
                f"Codex app-server returned no thread for {request_id}."
            )
        thread_id = thread.get("id")
        if not isinstance(thread_id, str) or not thread_id.strip():
            raise _AppServerRequestError(
                f"Codex app-server returned an invalid thread id for {request_id}."
            )
        return thread_id

    def _await_app_server_response(
        self,
        process: subprocess.Popen[str],
        *,
        request_id: str,
        job_id: str,
        response_buffer_ref: Callable[[], str],
        set_response_buffer: Callable[[str], None],
        set_final_response: Callable[[str | None], None],
        mark_turn_completed: Callable[[], None],
        final_agent_message_item_ids: set[str],
        non_final_agent_message_item_ids: set[str],
    ) -> dict[str, object]:
        while True:
            payload = self._read_app_server_payload(process)
            if payload.get("id") == request_id:
                error = payload.get("error")
                if isinstance(error, dict):
                    message = error.get("message")
                    if isinstance(message, str) and message.strip():
                        raise _AppServerRequestError(message)
                    raise _AppServerRequestError(
                        f"Codex app-server request {request_id} failed."
                    )
                return payload
            self._handle_app_server_payload(
                job_id,
                payload,
                response_buffer_ref=response_buffer_ref,
                set_response_buffer=set_response_buffer,
                set_final_response=set_final_response,
                mark_turn_completed=mark_turn_completed,
                final_agent_message_item_ids=final_agent_message_item_ids,
                non_final_agent_message_item_ids=non_final_agent_message_item_ids,
            )

    def _stream_app_server_notifications(
        self,
        process: subprocess.Popen[str],
        *,
        job_id: str,
        thread_id: str,
        response_buffer_ref: Callable[[], str],
        set_response_buffer: Callable[[str], None],
        set_final_response: Callable[[str | None], None],
        mark_turn_completed: Callable[[], None],
        final_agent_message_item_ids: set[str],
        non_final_agent_message_item_ids: set[str],
        timeout_seconds: int | None = None,
    ) -> None:
        deadline = (
            time.monotonic() + timeout_seconds
            if timeout_seconds is not None and timeout_seconds > 0
            else None
        )
        while True:
            remaining_timeout: int | None
            if deadline is None:
                remaining_timeout = None
            else:
                remaining_seconds = max(0.0, deadline - time.monotonic())
                if remaining_seconds <= 0:
                    raise subprocess.TimeoutExpired(
                        "codex app-server", timeout_seconds or 0
                    )
                remaining_timeout = max(1, int(remaining_seconds))
            payload = self._read_app_server_payload(
                process,
                timeout_seconds=remaining_timeout,
            )
            if self._handle_app_server_payload(
                job_id,
                payload,
                response_buffer_ref=response_buffer_ref,
                set_response_buffer=set_response_buffer,
                set_final_response=set_final_response,
                mark_turn_completed=mark_turn_completed,
                final_agent_message_item_ids=final_agent_message_item_ids,
                non_final_agent_message_item_ids=non_final_agent_message_item_ids,
            ):
                return

    def _read_app_server_payload(
        self,
        process: subprocess.Popen[str],
        *,
        timeout_seconds: int | None = None,
    ) -> dict[str, object]:
        if process.stdout is None:
            raise _AppServerRequestError("Codex app-server stdout is not available.")
        if timeout_seconds is None or timeout_seconds <= 0:
            line = process.stdout.readline()
        else:
            result: dict[str, str | None] = {"line": None}
            error: dict[str, BaseException | None] = {"value": None}

            def reader() -> None:
                try:
                    result["line"] = process.stdout.readline()
                except BaseException as exc:  # pragma: no cover - defensive path
                    error["value"] = exc

            worker = threading.Thread(target=reader, daemon=True)
            worker.start()
            worker.join(timeout_seconds)
            if worker.is_alive():
                raise subprocess.TimeoutExpired("codex app-server", timeout_seconds)
            if error["value"] is not None:
                raise _AppServerRequestError(str(error["value"]))
            line = result["line"] or ""

        if not line and isinstance(process, DetachedProcess):
            if process.timed_out:
                raise subprocess.TimeoutExpired("codex app-server", self._timeout_seconds or 0)
            if process.why == "huerfano":
                raise _AppServerRequestError(ORPHAN_ERROR)
        if not line:
            if process.poll() is not None:
                raise _AppServerRequestError(
                    "Codex app-server exited before returning a complete response."
                )
            raise _AppServerRequestError(
                "Codex app-server closed stdout before returning a complete response."
            )

        payload = self._parse_json_line(line.rstrip())
        if payload is None:
            raise _AppServerRequestError("Codex app-server emitted a non-JSON payload.")
        return payload

    def _handle_app_server_payload(
        self,
        job_id: str,
        payload: dict[str, object],
        *,
        response_buffer_ref: Callable[[], str],
        set_response_buffer: Callable[[str], None],
        set_final_response: Callable[[str | None], None],
        mark_turn_completed: Callable[[], None],
        final_agent_message_item_ids: set[str],
        non_final_agent_message_item_ids: set[str],
    ) -> bool:
        if self._resolve_pending_steer(payload):
            return False
        method = payload.get("method")
        if not isinstance(method, str):
            return False

        if method == "turn/started":
            params = payload.get("params")
            turn = params.get("turn") if isinstance(params, dict) else None
            thread_id = params.get("threadId") if isinstance(params, dict) else None
            if isinstance(turn, dict) and isinstance(turn.get("id"), str) and isinstance(thread_id, str):
                with self._lock:
                    self._steer_targets[job_id] = (thread_id, turn["id"])

        if method == "thread/tokenUsage/updated":
            self._record_token_usage(job_id, payload.get("params"))
            return False

        if method == "turn/plan/updated":
            params = payload.get("params")
            if isinstance(params, dict):
                for step in params.get("plan", []):
                    if not isinstance(step, dict) or not isinstance(step.get("step"), str):
                        continue
                    title = step["step"]
                    state = {"inProgress": "running", "in_progress": "running", "pending": "pending", "completed": "completed"}.get(str(step.get("status")), "unknown")
                    step_id = "plan-" + hashlib.sha256(title.encode()).hexdigest()[:16]
                    self._record_activity(job_id, activity_entry(step_id, "plan", title, "", state))
            return False

        if method in {"item/started", "item/completed"}:
            item = self._app_server_item(payload)
            if item is not None:
                self._record_activity(job_id, activity_item(item, completed=method == "item/completed"))
            self._track_app_server_agent_message_item(
                payload,
                final_agent_message_item_ids=final_agent_message_item_ids,
                non_final_agent_message_item_ids=non_final_agent_message_item_ids,
            )

        if method in {
            "codex/event/agent_message_content_delta",
            "item/agentMessage/delta",
        }:
            params = payload.get("params")
            if not isinstance(params, dict):
                return False
            delta: object | None
            msg = params.get("msg")
            if isinstance(msg, dict):
                delta = msg.get("delta")
            else:
                delta = params.get("delta")
            if not isinstance(delta, str) or not delta:
                return False
            item_id = params.get("itemId")
            if isinstance(item_id, str):
                if item_id in non_final_agent_message_item_ids:
                    snapshot = self.live_snapshot(job_id)
                    previous = next((item for item in snapshot.activities if item["id"] == item_id), None)
                    text = (previous["title"] if previous else "") + delta
                    self._record_activity(job_id, activity_entry(item_id, "commentary", text, "", "running"))
                    return False
                if (
                    final_agent_message_item_ids
                    and item_id not in final_agent_message_item_ids
                ):
                    return False
            updated_response = response_buffer_ref() + delta
            set_response_buffer(updated_response)
            self._set_state(
                job_id,
                status=JobStatus.RUNNING,
                response=updated_response,
                phase="Drafting reply",
                latest_activity="Codex is composing the reply.",
            )
            return False

        if method in {"item/completed", "codex/event/item_completed"}:
            final_text = self._extract_app_server_agent_message(
                payload,
                final_agent_message_item_ids=final_agent_message_item_ids,
                non_final_agent_message_item_ids=non_final_agent_message_item_ids,
            )
            if final_text is not None:
                set_final_response(final_text)
                set_response_buffer(final_text)
                self._set_state(
                    job_id,
                    status=JobStatus.RUNNING,
                    response=final_text,
                    phase="Finalizing",
                    latest_activity="Codex finished the turn and is preparing the final output.",
                )
                return False

        if method == "codex/event/agent_message":
            params = payload.get("params")
            if isinstance(params, dict):
                msg = params.get("msg")
                if isinstance(msg, dict):
                    message = msg.get("message")
                    if isinstance(message, str):
                        set_final_response(message)
                        set_response_buffer(message)
                        self._set_state(
                            job_id,
                            status=JobStatus.RUNNING,
                            response=message,
                            phase="Finalizing",
                            latest_activity="Codex completed the reply.",
                        )
            return False

        phase, latest_activity = self._describe_app_server_event(payload)
        if phase is not None or latest_activity is not None:
            self._set_state(
                job_id,
                status=JobStatus.RUNNING,
                phase=phase,
                latest_activity=latest_activity,
            )

        if method == "turn/completed":
            # Later instructions must become the next turn, not a lost steer.
            with self._lock:
                self._steer_targets.pop(job_id, None)
            mark_turn_completed()
            return True

        return False

    def _track_app_server_agent_message_item(
        self,
        payload: dict[str, object],
        *,
        final_agent_message_item_ids: set[str],
        non_final_agent_message_item_ids: set[str],
    ) -> None:
        item = self._app_server_item(payload)
        if item is None:
            return
        if self._app_server_item_type(item) not in {"agentMessage", "AgentMessage"}:
            return
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            return
        phase = item.get("phase")
        if phase == "commentary":
            non_final_agent_message_item_ids.add(item_id)
            final_agent_message_item_ids.discard(item_id)
            return
        if phase == "final_answer":
            final_agent_message_item_ids.add(item_id)
            non_final_agent_message_item_ids.discard(item_id)

    def _extract_app_server_agent_message(
        self,
        payload: dict[str, object],
        *,
        final_agent_message_item_ids: set[str],
        non_final_agent_message_item_ids: set[str],
    ) -> str | None:
        item = self._app_server_item(payload)
        if item is None:
            return None
        if self._app_server_item_type(item) not in {"agentMessage", "AgentMessage"}:
            return None
        item_id = item.get("id")
        if isinstance(item_id, str):
            if item_id in non_final_agent_message_item_ids:
                return None
            if (
                final_agent_message_item_ids
                and item_id not in final_agent_message_item_ids
            ):
                return None
        phase = item.get("phase")
        if phase == "commentary":
            return None
        text = item.get("text")
        if isinstance(text, str):
            return text
        content = item.get("content")
        if not isinstance(content, list):
            return None
        segments: list[str] = []
        for entry in content:
            if not isinstance(entry, dict):
                continue
            text_value = entry.get("text")
            if isinstance(text_value, str):
                segments.append(text_value)
        if not segments:
            return None
        return "".join(segments)

    def _app_server_item(self, payload: dict[str, object]) -> dict[str, object] | None:
        params = payload.get("params")
        if not isinstance(params, dict):
            return None
        item = params.get("item")
        return item if isinstance(item, dict) else None

    def _app_server_item_type(self, item: dict[str, object]) -> str:
        return str(item.get("type") or "")

    def _describe_app_server_event(
        self,
        payload: dict[str, object],
    ) -> tuple[str | None, str | None]:
        method = payload.get("method")
        if not isinstance(method, str):
            return (None, None)
        if method == "thread/started":
            return ("Starting session", "Codex started a new chat session.")
        if method == "turn/started":
            return ("Reasoning", "Codex started working on the current turn.")
        if method == "turn/completed":
            return (
                "Finalizing",
                "Codex finished the turn and is preparing the final output.",
            )
        if method in {
            "item/reasoning/textDelta",
            "item/reasoning/summaryTextDelta",
            "item/reasoning/summaryPartAdded",
        }:
            return ("Reasoning", "Codex is reasoning.")
        if method == "item/mcpToolCall/progress":
            params = payload.get("params")
            if isinstance(params, dict):
                message = params.get("message")
                if isinstance(message, str) and message.strip():
                    return ("Running tools", message.strip())
            return ("Running tools", "MCP tool call is running.")
        if method in {
            "codex/event/mcp_startup_update",
            "mcpServer/startupStatus/updated",
        }:
            params = payload.get("params")
            if not isinstance(params, dict):
                return ("Starting Codex CLI", None)
            msg = params.get("msg")
            server = "MCP server"
            state = "starting"
            error: str | None = None
            if isinstance(msg, dict):
                server = str(msg.get("server") or server)
                status = msg.get("status")
                if isinstance(status, dict):
                    state = str(status.get("state") or state)
                    raw_error = status.get("error")
                    if raw_error is not None:
                        error = str(raw_error)
            else:
                server = str(params.get("name") or server)
                state = str(params.get("status") or state)
                raw_error = params.get("error")
                if raw_error is not None:
                    error = str(raw_error)
            if state == "failed":
                return (
                    "Starting Codex CLI",
                    f"{server} failed to start: {error or 'unknown error'}",
                )
            return ("Starting Codex CLI", f"{server} is {state}.")
        if method in {"item/started", "item/completed"}:
            item = self._app_server_item(payload)
            if item is None:
                return ("Running Codex", None)
            item_type = self._app_server_item_type(item)
            if item_type in {"agentMessage", "AgentMessage"}:
                if method == "item/completed":
                    return ("Finalizing", "Codex completed the reply.")
                return ("Drafting reply", "Codex is composing the reply.")
            if item_type in {"reasoning", "Reasoning"}:
                if method == "item/completed":
                    return ("Reasoning", "Codex finished reasoning.")
                return ("Reasoning", "Codex is reasoning.")
            if item_type in {"mcpToolCall", "McpToolCall", "call-mcp-tool"}:
                tool_name = self._app_server_tool_name(item)
                label = f"MCP tool `{tool_name}`" if tool_name else "MCP tool"
                if method == "item/completed":
                    return ("Running tools", f"Completed {label}.")
                return ("Running tools", f"Calling {label}.")
            if item_type in {
                "dynamicToolCall",
                "DynamicToolCall",
                "collabAgentToolCall",
                "CollabAgentToolCall",
            }:
                tool_name = self._app_server_tool_name(item)
                label = f"tool `{tool_name}`" if tool_name else "tool"
                if method == "item/completed":
                    return ("Running tools", f"Completed {label}.")
                return ("Running tools", f"Calling {label}.")
            if item_type in {"commandExecution", "CommandExecution"}:
                if method == "item/completed":
                    return ("Running command", "Command completed.")
                return ("Running command", "Running command.")
            if item_type in {"fileChange", "FileChange"}:
                if method == "item/completed":
                    return ("Editing files", "File changes completed.")
                return ("Editing files", "Applying file changes.")
            if item_type:
                human_item = self._humanize(item_type)
                if method == "item/completed":
                    return ("Running tools", f"Completed {human_item.lower()}.")
                return ("Running tools", f"Started {human_item.lower()}.")
        return (None, None)

    def _app_server_tool_name(self, item: dict[str, object]) -> str | None:
        for key in ("tool", "name"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    def _consume_stream(
        self,
        job_id: str,
        stream: IO[str] | None,
        sink: list[str],
        is_stdout: bool,
    ) -> None:
        if stream is None:
            return

        try:
            for raw_line in iter(stream.readline, ""):
                line = raw_line.rstrip()
                if not line:
                    continue
                sink.append(line)
                if is_stdout:
                    self._handle_stdout_line(job_id, line)
                else:
                    self._handle_stderr_line(job_id, line)
        finally:
            stream.close()

    def _handle_stdout_line(self, job_id: str, line: str) -> None:
        if self._is_cancelled(job_id):
            return
        payload = self._parse_json_line(line)
        if payload is None:
            self._set_state(
                job_id,
                status=JobStatus.RUNNING,
                phase="Running Codex",
                latest_activity=line,
            )
            return

        if payload.get("type") in {"item.started", "item.completed"} and isinstance(payload.get("item"), dict):
            item = payload["item"]
            if item.get("type") == "agent_message" and not item.get("phase"):
                item = {**item, "phase": "commentary"}
            self._record_activity(job_id, activity_item(item, completed=payload["type"] == "item.completed"))
        provider_session_id = payload.get("thread_id")
        phase, latest_activity = self._describe_event(payload)
        self._set_state(
            job_id,
            status=JobStatus.RUNNING,
            provider_session_id=provider_session_id,
            phase=phase,
            latest_activity=latest_activity,
        )

    def _handle_stderr_line(self, job_id: str, line: str) -> None:
        # Keep stderr for terminal diagnostics, but do not surface transient
        # transport/auth noise in the live chat UI while the run is still active.
        return

    def _resolve_output(
        self,
        *,
        output_path: str | None,
        stdout_text: str,
        stderr_text: str,
    ) -> str:
        last_message = self._read_last_message(output_path)
        if last_message:
            return last_message

        streamed_message = self._extract_agent_message(stdout_text)
        if streamed_message:
            return streamed_message

        return self._build_output(stdout_text, stderr_text)

    def _build_output(self, stdout_text: str, stderr_text: str) -> str:
        stdout_human = "\n".join(
            line for line in stdout_text.splitlines() if not self._looks_like_json(line)
        ).strip()
        if stdout_human and stderr_text:
            return f"{stdout_human}\n\n[stderr]\n{stderr_text}"
        return stdout_human or stderr_text

    def _extract_provider_session_id(self, stdout_text: str) -> str | None:
        for line in stdout_text.splitlines():
            payload = self._parse_json_line(line)
            if payload and payload.get("type") == "thread.started":
                return payload.get("thread_id")
        return None

    def _extract_agent_message(self, stdout_text: str) -> str | None:
        latest_message: str | None = None

        for line in stdout_text.splitlines():
            payload = self._parse_json_line(line)
            if payload is None or payload.get("type") != "item.completed":
                continue

            item = payload.get("item")
            if not isinstance(item, dict) or item.get("type") != "agent_message":
                continue

            text = item.get("text")
            if isinstance(text, str) and text.strip():
                latest_message = text.strip()

        return latest_message

    def _read_last_message(self, output_path: str | None) -> str | None:
        if output_path is None:
            return None

        try:
            content = Path(output_path).read_text(encoding="utf-8").strip()
            return content or None
        except OSError:
            return None
        finally:
            self._cleanup_output_file(output_path)

    def _cleanup_output_file(self, output_path: str | None) -> None:
        if output_path is None:
            return

        try:
            Path(output_path).unlink(missing_ok=True)
        except OSError:
            pass

    def _cleanup_paths(self, paths: list[str] | None) -> None:
        if not paths:
            return

        for path in paths:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass

    def _parse_json_line(self, line: str) -> dict[str, object] | None:
        if not line.startswith("{"):
            return None
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            return None
        return payload if isinstance(payload, dict) else None

    def _looks_like_json(self, line: str) -> bool:
        return self._parse_json_line(line) is not None

    def _describe_event(self, payload: dict[str, object]) -> tuple[str, str]:
        event_type = str(payload.get("type") or "running")
        if event_type == "thread.started":
            return ("Starting session", "Codex started a new chat session.")
        if event_type == "turn.started":
            return ("Reasoning", "Codex started working on the current turn.")
        if event_type == "turn.completed":
            return (
                "Finalizing",
                "Codex finished the turn and is preparing the final output.",
            )

        if event_type in {"item.started", "item.completed"}:
            item = payload.get("item")
            item_type = ""
            if isinstance(item, dict):
                item_type = str(item.get("type") or "")

            if item_type == "agent_message":
                if event_type == "item.completed":
                    return ("Drafting reply", "Codex produced an assistant message.")
                return ("Drafting reply", "Codex is composing the reply.")
            if item_type:
                human_item = self._humanize(item_type)
                if event_type == "item.completed":
                    return ("Running tools", f"Completed {human_item.lower()}.")
                return ("Running tools", f"Started {human_item.lower()}.")

        return ("Running Codex", self._humanize(event_type))

    def _humanize(self, value: str) -> str:
        spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", value)
        words = spaced.replace(".", " ").replace("_", " ").replace("-", " ").strip()
        if not words:
            return ""
        return " ".join(words.split()).capitalize()

    def _first_non_empty(self, lines: list[str]) -> str | None:
        for line in lines:
            if line.strip():
                return line.strip()
        return None

    def _record_activity(self, job_id: str, activity: dict[str, str] | None) -> None:
        if activity is None:
            return
        with self._lock:
            current = self._states.get(job_id)
            if current is None or current.status.is_terminal:
                return
            activities = [dict(item) for item in current.activities]
            for index, previous in enumerate(activities):
                if previous["id"] == activity["id"]:
                    activity["created_at"] = previous["created_at"]
                    if previous["status"] in {"completed", "failed", "cancelled", "unknown"} and activity["status"] in {"running", "pending"}:
                        return
                    if previous["detail"] and not activity["detail"].startswith(previous["detail"]):
                        activity["detail"] = (previous["detail"] + "\n\n" + activity["detail"])[:16000]
                    if activity["title"] in {"Herramienta", "Comando"}:
                        activity["title"] = previous["title"]
                    if previous.get("parent_id") and not activity.get("parent_id"):
                        activity["parent_id"] = previous["parent_id"]
                    activities[index] = activity
                    break
            else:
                activities.append(activity)
            current.activities = activities
        self._set_state(job_id, status=current.status)

    def _set_state(
        self,
        job_id: str,
        *,
        status: JobStatus,
        response: str | None = None,
        error: str | None = None,
        provider_session_id: str | None = None,
        phase: str | None = None,
        latest_activity: str | None = None,
    ) -> None:
        listeners: list[Callable[[ExecutionSnapshot], None]]
        snapshot: ExecutionSnapshot
        should_start_successor = False
        provider_session_id_to_pass: str | None = None
        with self._lock:
            if status.is_terminal:
                self._replaying.pop(job_id, None)
            current = self._states.get(job_id)
            if (
                current is not None
                and current.status.is_terminal
                and status != current.status
            ):
                snapshot = self._snapshot_from_state(job_id, current)
                listeners = list(self._subscribers.get(job_id, ()))
            else:
                self._states[job_id] = _ExecutionState(
                    status=status,
                    response=response
                    if response is not None
                    else (current.response if current else None),
                    error=error
                    if error is not None
                    else (current.error if current else None),
                    provider_session_id=provider_session_id
                    if provider_session_id is not None
                    else (current.provider_session_id if current else None),
                    phase=phase
                    if phase is not None
                    else (current.phase if current else None),
                    activities=[dict(item) for item in current.activities] if current else [],
                    latest_activity=latest_activity
                    if latest_activity is not None
                    else (current.latest_activity if current else None),
                )
                if status.is_terminal:
                    self._states[job_id].activities = [
                        {**item, "status": status.value if status != JobStatus.COMPLETED else "unknown"}
                        if item["status"] in {"running", "pending"} else item
                        for item in self._states[job_id].activities
                    ]
                snapshot = self._snapshot_from_state(job_id, self._states[job_id])
                listeners = list(self._subscribers.get(job_id, ()))
                should_start_successor = (
                    status.is_terminal
                    and not (current.status.is_terminal if current else False)
                    and job_id not in self._serial_predecessors
                )
                provider_session_id_to_pass = self._states[job_id].provider_session_id
                successor = self._serial_successors.get(job_id) if should_start_successor else None
                if successor in self._durable and provider_session_id_to_pass:
                    # Before anyone stores this result: if the Bridge stops here,
                    # the next turn still continues the same conversation.
                    try:
                        self._spool.update(successor, provider_session_id=provider_session_id_to_pass)
                    except (OSError, ValueError) as exc:
                        log.warning("no pude anotar la sesión de %s: %s", successor, exc)
            if job_id in self._replaying:
                return

        for listener in listeners:
            try:
                listener(snapshot)
            except Exception:
                continue

        if should_start_successor:
            self._start_serial_successor(
                job_id,
                provider_session_id=provider_session_id_to_pass,
            )

    def _get_state(self, job_id: str) -> _ExecutionState | None:
        with self._lock:
            return self._states.get(job_id)

    def _shown_state(self, job_id: str) -> _ExecutionState | ExecutionSnapshot | None:
        """What the chat sees: the stored progress until the journal catches up with it."""
        with self._lock:
            return self._replaying.get(job_id) or self._states.get(job_id)

    def _is_cancelled(self, job_id: str) -> bool:
        state = self._get_state(job_id)
        return state is not None and state.status == JobStatus.CANCELLED

    def _snapshot_from_state(
        self,
        job_id: str,
        state: _ExecutionState | ExecutionSnapshot | None,
    ) -> ExecutionSnapshot:
        if state is None:
            return ExecutionSnapshot(job_id=job_id, status=JobStatus.FAILED)
        return ExecutionSnapshot(
            job_id=job_id,
            status=state.status,
            response=state.response,
            error=state.error,
            provider_session_id=state.provider_session_id,
            phase=state.phase,
            latest_activity=state.latest_activity,
            activities=[dict(item) for item in state.activities],
        )

    def _remove_queued_job(self, job_id: str) -> None:
        with self._lock:
            execution = self._queued_executions.pop(job_id, None)
            predecessor_job_id = self._serial_predecessors.pop(job_id, None)
            successor_job_id = self._serial_successors.pop(job_id, None)
            serial_key = self._job_serial_keys.pop(job_id, None)

            if predecessor_job_id is not None:
                if successor_job_id is not None:
                    self._serial_successors[predecessor_job_id] = successor_job_id
                    self._serial_predecessors[successor_job_id] = predecessor_job_id
                else:
                    self._serial_successors.pop(predecessor_job_id, None)
            elif successor_job_id is not None:
                self._serial_predecessors.pop(successor_job_id, None)

            if serial_key is not None and self._serial_tails.get(serial_key) == job_id:
                replacement_tail = successor_job_id or predecessor_job_id
                if replacement_tail is None:
                    self._serial_tails.pop(serial_key, None)
                else:
                    self._serial_tails[serial_key] = replacement_tail

        if execution is not None:
            self._cleanup_paths(execution.cleanup_paths)

    def _start_serial_successor(
        self,
        completed_job_id: str,
        *,
        provider_session_id: str | None,
    ) -> None:
        with self._lock:
            successor_job_id = self._serial_successors.pop(completed_job_id, None)
            serial_key = self._job_serial_keys.get(completed_job_id)
            if successor_job_id is None:
                if (
                    serial_key is not None
                    and self._serial_tails.get(serial_key) == completed_job_id
                ):
                    self._serial_tails.pop(serial_key, None)
                self._queued_executions.pop(completed_job_id, None)
                self._job_serial_keys.pop(completed_job_id, None)
                self._serial_predecessors.pop(completed_job_id, None)
                return

            self._serial_predecessors.pop(successor_job_id, None)
            self._queued_executions.pop(completed_job_id, None)
            self._job_serial_keys.pop(completed_job_id, None)
            self._serial_predecessors.pop(completed_job_id, None)

        self._start_execution(
            successor_job_id,
            provider_session_id_override=provider_session_id,
        )


class _AppServerRequestError(RuntimeError):
    pass
