"""Claude Code stream adapter using the local provider's queue and cancellation."""

from __future__ import annotations

import base64
import json
import time
import mimetypes
import shlex
import subprocess
import threading
from pathlib import Path
from uuid import NAMESPACE_OID, uuid4, uuid5

from backend.app.domain.entities.job import JobStatus
from backend.app.infrastructure.execution.claude_options import translate_options
from backend.app.infrastructure.execution.activity import activity_item, entry, record_time
from backend.app.infrastructure.execution import claude_interactions
from backend.app.infrastructure.execution.detached import ORPHAN_ERROR, DetachedProcess, write_line
from backend.app.application.services import project_permissions

ANSWER_SECONDS = 180.0  # Claude answers queued input right after a result: longer than this, stop waiting for it.
NOTICE_SECONDS = 20.0   # The last background task ended: Claude normally opens a turn to tell what happened.
RETRY_SECONDS = 30.0     # A queued message could not be written.
SILENCE_SECONDS = 1800.0  # A later turn that says nothing at all for this long is not a turn: tools report every 30 s.
STOP_NOTE = (
    "El usuario detuvo este pedido: «{asked}». No sigas con él ni deshagas nada. Las tareas de fondo siguen como están. "
    "Si después agregó otra cosa, atendé eso; si no, contestá sólo: Detenido."
)


class _Turn:
    """What one job of the chat is getting from this Claude process."""

    def __init__(self, job_id: str | None) -> None:
        self.job_id = job_id     # None: its job is over (stopped, or answered before a restart); nobody is listening.
        self.results: list[dict] = []
        self.compaction: dict = {}
        self.live = {"text": "", "prefix": "", "last_push": 0.0, "held": False}


class _Guest(_Turn):
    """A queued message of the same chat, handed to the Claude that is still waiting for its background tasks."""

    def __init__(self, job_id: str, input_id: str, text: str) -> None:
        super().__init__(job_id)
        self.queued, self.input_id, self.text = job_id, input_id, text
        self.seen = False        # Claude took it: from here to the next result it is answering this.


def run_claude(
    provider,
    job_id,
    message,
    *,
    image_paths,
    cleanup_paths,
    provider_session_id,
    model,
    codex_options,
    workdir,
):
    process = None
    main = _Turn(job_id)
    guest: _Guest | None = None
    hush: _Turn | None = None  # Claude is only answering a stop note: that is for nobody.
    input_state = {"closing": False, "timer": None}
    errors = []
    reader_errors = []
    native_id = provider_session_id

    def update(turn=None, **kwargs):
        target = (turn or main).job_id
        if target is not None:
            provider._set_state(target, provider_session_id=native_id, **kwargs)

    try:
        process = provider.adopted_process(job_id)
        adopted = process is not None
        payload = None
        if not adopted or "request" not in process.inputs:
            command, payload = _build_request(
                provider,
                message,
                image_paths=image_paths,
                native_id=native_id,
                model=model,
                codex_options=codex_options,
                workdir=workdir,
            )
        update(
            status=JobStatus.RUNNING,
            phase="Starting Claude Code",
            latest_activity="Launching Claude in the current workspace.",
        )
        with provider._lock:
            if provider._is_cancelled(job_id):
                return
            if adopted:
                provider._processes[job_id] = process
        if not adopted:
            process = provider.spawn(job_id, command, cwd=workdir)
            if process is None:
                return

        requests: dict[str, tuple[str | None, dict]] = {}
        stdin_lock = threading.Lock()
        pipe_lock = threading.Lock()
        # uuid -> text of steering messages Claude has not consumed yet.
        pending_steers: dict[str, str] = {}
        # Notes that ask Claude to drop a stopped message; what it says about them is for nobody.
        stop_notes: set[str] = set()
        # Of those steers, the ones the journal being re-read has not reached yet.
        ahead: set[str] = set()
        # What decides if the input stays open: is Claude in a turn, did it answer the
        # request, which background tasks are alive and since when nothing happens.
        flow = {"busy": True, "taken": False, "answered": False, "tasks": 0, "agents": False, "steered": False, "notice": False, "since": time.time(), "heard": time.monotonic()}
        detached = isinstance(process, DetachedProcess)
        if adopted:
            # What a previous Bridge sent counts from the start: an answer it is
            # still owed must not be cut by closing the input too early.
            pending_steers.update(
                (steer_id, item["meta"]["text"])
                for steer_id, item in process.inputs.items()
                if (item.get("meta") or {}).get("kind") == "steer"
            )
            ahead.update(pending_steers)

        def write(line, **kwargs):
            with pipe_lock:
                return write_line(process, line, **kwargs)

        def speaker():
            """The job Claude is answering right now."""
            return guest if guest is not None and guest.seen else hush or main

        def owner(event):
            """The job an event belongs to: what a subagent does stays with whoever launched it."""
            turn = speaker()
            parent = event.get("parent_tool_use_id")
            if turn is not main and parent and any(
                item["id"] == parent for item in provider.live_snapshot(main.job_id).activities
            ):
                return main
            return turn

        def send(obj, *, id=None, meta=None):
            with stdin_lock:
                if process.stdin is None or process.stdin.closed:
                    raise OSError("Claude input is closed.")
                if not write(json.dumps(obj) + "\n", id=id, meta=meta, ack=detached):
                    raise OSError("Claude input is closed.")

        def close_stdin_locked():
            input_state["closing"] = True
            try:
                if process.stdin is not None and not process.stdin.closed:
                    process.stdin.close()
            except OSError:
                pass

        def close_stdin():
            with stdin_lock:
                close_stdin_locked()

        def steer(text, steer_id=None, display_text=None, message_id=None):
            """Queue a user message on Claude's live input (real steering).

            Claude takes it at the next pause between tools; if the turn already
            ended it answers it as a continuation in this same process.
            """
            with stdin_lock:
                if (
                    input_state["closing"]
                    or process.stdin is None
                    or process.stdin.closed
                    or process.poll() is not None
                ):
                    return False
                steer_id = steer_id or str(uuid4())
                # A message already delivered by a previous Bridge is not owed twice.
                known = detached and steer_id in process.inputs
                if not known:
                    pending_steers[steer_id] = text
                try:
                    accepted = write(
                        json.dumps(
                            {
                                "type": "user",
                                "uuid": steer_id,
                                "message": {
                                    "role": "user",
                                    "content": [{"type": "text", "text": text}],
                                },
                            }
                        )
                        + "\n",
                        id=steer_id,
                        meta={"kind": "steer", "text": text, "display": display_text or text, "message_id": message_id},
                        ack=True,
                    )
                except (OSError, ValueError):
                    accepted = False  # It goes to the queue: nobody owes an answer to it here.
                if not accepted:
                    pending_steers.pop(steer_id, None)
                return accepted

        def steer_taken(steer_id):
            nonlocal guest, hush
            pending_steers.pop(steer_id, None)
            flow["steered"] = True
            hush = None
            if guest is not None and guest.seen and (guest.job_id is None or provider._is_cancelled(guest.job_id)):
                # What was added to a stopped message is answered in the main job, not where nobody reads.
                provider.leave(guest.job_id)
                guest = None

        def mark_consumed(event):
            """Claude took one of the messages it had waiting."""
            blocks = (event.get("message") or {}).get("content")
            texts = [
                str(block.get("text", ""))
                for block in (blocks if isinstance(blocks, list) else [])
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            nonlocal guest, hush
            boarded = None
            with stdin_lock:
                if event.get("uuid") in stop_notes:
                    stop_notes.discard(event["uuid"])
                    if not flow["steered"] and speaker() is main:  # The stopped answer ended first: this is a turn of its own.
                        hush = _Turn(None)
                    return
                if event.get("uuid") in pending_steers:
                    steer_taken(event["uuid"])
                    return
                if guest is not None and not guest.seen and (
                    event.get("uuid") == guest.input_id or guest.text in texts
                ):
                    guest.seen = True
                    boarded = guest
                else:
                    for steer_id, text in list(pending_steers.items()):
                        if text in texts:
                            steer_taken(steer_id)
                            return
            if boarded is None:
                if event.get("isReplay"):
                    flow["taken"] = True
                return
            queued = boarded.job_id
            if not provider.board(job_id, queued, steer=steer, interrupt=lambda: interrupt(queued)):
                boarded.job_id = None
                stop_unheard()
                return
            update(boarded, status=JobStatus.RUNNING, phase="Claude working", latest_activity="Claude took the message.")

        def stop_unheard():
            """Claude is answering a message that was stopped before it took it: nobody is going to read that."""
            if guest is not None and guest.seen and guest.job_id is None and not (detached and process.replaying):
                interrupt(guest.queued)

        def interrupt(queued):
            """Stop only the answer in progress: the process and its background tasks go on."""
            interrupt_id = f"interrupt-{queued}"
            meta = {"kind": "interrupt", "job_id": queued}
            note = flow["agents"]
            if note:
                # A real interrupt also kills the background subagents (measured with 2.1.355), but not the
                # commands. With subagents alive Claude is asked to drop it, at its next pause between tools.
                note_id = str(uuid5(NAMESPACE_OID, interrupt_id))
                stopped = guest
                asked = stopped.text.split("User message:\n")[-1].split("\n\nBridge handoff context")[0].strip() if stopped is not None else ""
                text = STOP_NOTE.format(asked=asked[:200])
                meta["note"] = note_id
                order = {
                    "type": "user",
                    "uuid": note_id,
                    "message": {"role": "user", "content": [{"type": "text", "text": text}]},
                }
            else:
                order = {"type": "control_request", "request_id": interrupt_id, "request": {"subtype": "interrupt"}}
            try:
                with stdin_lock:
                    if guest is None or guest.queued != queued:
                        return  # Already answered: what Claude is doing now is something else.
                    if note and not (detached and interrupt_id in process.inputs):
                        stop_notes.add(note_id)
                    write(json.dumps(order) + "\n", id=interrupt_id, meta=meta)
            except (OSError, ValueError):
                pass
            if note:
                provider.deny_interactions(queued)  # Waiting for a permission it would not read the note.

        def take_result(event):
            nonlocal guest, hush
            turn = speaker()
            if turn is hush and (event.get("origin") or {}).get("kind") == "task-notification":
                turn = main  # The note came in while it was telling what the background did.
            hush = None
            turn.results.append(event)
            if str(event.get("result") or "").strip():
                turn.live["prefix"] += str(event["result"]).strip() + "\n\n"
            turn.live["text"] = ""
            if (event.get("origin") or {}).get("kind") in (None, "human") or flow["taken"]:
                # A resumed chat first closes the tasks its last process left behind,
                # with an empty result that does not answer the request.
                flow["answered"] = True
            quiet(busy=False, steered=False)
            if turn is not guest:
                return
            with stdin_lock:
                if any(steer_id not in ahead for steer_id in pending_steers) and not (
                    turn.job_id is None or provider._is_cancelled(turn.job_id)
                ):
                    return  # One added on the way is still to be answered here; if this was stopped, in the main job.
                guest = None
            finish_guest(turn)

        def finish_guest(turn, error=None):
            if turn.job_id is None or provider._is_cancelled(turn.job_id):
                provider.leave(turn.job_id)
                return
            try:
                if error:
                    raise RuntimeError(error)
                _conclude(provider, turn, update)
            except RuntimeError as exc:
                update(turn, status=JobStatus.FAILED, phase="Failed", error=str(exc))
            finally:
                provider.leave(turn.job_id)

        def quiet(**changes):
            """Something happened: note it and from when Claude is quiet."""
            flow.update(changes, since=record_time.at or time.time())

        def arm(seconds):
            """Close the input after this long, unless something else is decided first. Closing never stops Claude."""

            def ring():
                with stdin_lock:
                    if input_state["timer"] is not timer:
                        return
                    left = SILENCE_SECONDS - (time.monotonic() - flow["heard"])
                    if provider.waits_for_user(main.job_id, guest.job_id if guest is not None else None):
                        left = max(left, SILENCE_SECONDS)  # It is silent because it asked something: the answer goes in here.
                    if flow["busy"] and left > 0:
                        arm(left)
                    else:
                        close_stdin_locked()

            timer = threading.Timer(seconds, ring)
            timer.daemon = True
            input_state["timer"] = timer
            timer.start()

        def settle():
            """With Claude quiet, decide if its input stays open, for how long, or closes so it can exit."""
            if detached and process.replaying:
                return  # What happened before a restart is already decided; see on_live.
            with stdin_lock:
                if input_state["timer"] is not None:
                    input_state["timer"].cancel()
                    input_state["timer"] = None
                if input_state["closing"] or process.stdin is None or process.stdin.closed:
                    return
                if flow["busy"]:
                    if flow["answered"]:
                        arm(SILENCE_SECONDS)
                    return
                if pending_steers or guest is not None or not flow["answered"]:
                    seconds = ANSWER_SECONDS
                elif flow["tasks"]:
                    seconds = provider._claude_background_seconds - (time.time() - flow["since"])
                elif flow["notice"]:
                    seconds = NOTICE_SECONDS
                else:
                    seconds = 0
                if seconds <= 0:
                    # The turn is over and nothing is waiting: closing stdin
                    # lets Claude exit.
                    close_stdin_locked()
                    return
                arm(seconds)
            if flow["tasks"]:
                threading.Thread(target=invite, daemon=True).start()

        def invite():
            """Give Claude the next queued message of this chat instead of leaving it waiting for the background tasks."""
            nonlocal guest
            with stdin_lock:
                if (
                    guest is not None
                    or not flow["answered"]
                    or not flow["tasks"]
                    or input_state["closing"]
                    or process.stdin is None
                    or process.stdin.closed
                    or process.poll() is not None
                    or (detached and process.replaying)
                ):
                    return
                queued = provider.next_in_line(job_id)
                if queued is None:
                    return
                try:
                    input_id = str(uuid5(NAMESPACE_OID, queued.job_id))
                    next_command, line = _build_request(
                        provider,
                        queued.message,
                        image_paths=queued.image_paths,
                        native_id=None,
                        model=queued.model,
                        codex_options=queued.codex_options,
                        workdir=queued.workdir,
                        uuid=input_id,
                    )
                except Exception:
                    return  # It fails on its own turn, where the error reaches the chat.
                if queued.workdir != workdir or not _same_command(next_command, process.args):
                    return  # Another model, permission mode or brake: it needs its own process.
                text = json.loads(line)["message"]["content"][0]["text"]
                invited = guest = _Guest(queued.job_id, input_id, text)
            try:
                accepted = write(
                    line,
                    id=invited.input_id,
                    meta={"kind": "turn", "job_id": invited.job_id, "text": text},
                    ack=True,
                )
            except (OSError, ValueError):
                # Not written (no disk, for example): it keeps its place in the queue.
                with stdin_lock:
                    if guest is invited:
                        guest = None
                again = threading.Timer(RETRY_SECONDS, invite)
                again.daemon = True
                again.start()
                return
            if not accepted:
                with stdin_lock:
                    if guest is invited and not invited.seen:
                        guest = None
                        close_stdin_locked()  # Nobody reads that input any more.

        def handle_control_request(event):
            request_id = str(event.get("request_id") or "")
            request = event.get("request") or {}
            if request.get("subtype") != "can_use_tool" or not request_id:
                send(
                    {
                        "type": "control_response",
                        "response": {
                            "subtype": "error",
                            "request_id": request_id,
                            "error": "Unsupported request from the bridge front.",
                        },
                    }
                )
                return
            activity = claude_interactions.interaction_activity(request_id, request)
            if parent := event.get("parent_tool_use_id") or request.get("parent_tool_use_id"):
                activity["parent_id"] = str(parent)

            turn = owner(event)
            requests[request_id] = (turn.job_id, activity)

            def respond(decision):
                payload, label, status = claude_interactions.build_response(
                    request, decision
                )
                send(
                    {
                        "type": "control_response",
                        "response": {
                            "subtype": "success",
                            "request_id": request_id,
                            "response": payload,
                        },
                    },
                    id=f"control-{request_id}",
                    meta={"kind": "control", "request_id": request_id, "label": label, "status": status},
                )
                provider._record_activity(
                    turn.job_id, {**activity, "status": status, "resolution": label}
                )
                update(
                    turn,
                    status=JobStatus.RUNNING,
                    phase="Claude working",
                    latest_activity=label,
                )

            provider.register_interaction(turn.job_id, request_id, respond)
            provider._record_activity(turn.job_id, dict(activity))
            update(
                turn,
                status=JobStatus.RUNNING,
                phase="Waiting for you",
                latest_activity=activity["title"],
            )

        def on_input(item, delivered):
            """Something a previous Bridge sent, at its exact place in the conversation."""
            nonlocal guest
            meta = item.get("meta") or {}
            if item.get("op") == "stop" and item.get("why") == "cancel":
                provider.mark_cancelled(job_id)
            elif meta.get("kind") == "steer":
                with stdin_lock:
                    ahead.discard(item["id"])
                    if not delivered:
                        pending_steers.pop(item["id"], None)
                        return
                provider.record_steer(speaker().job_id or job_id, item["id"], meta)
            elif meta.get("kind") == "turn":
                with stdin_lock:
                    if delivered and (guest is None or guest.input_id != item["id"]):
                        guest = _Guest(meta["job_id"], item["id"], meta["text"])
            elif meta.get("kind") == "interrupt":
                if meta.get("note") and delivered:
                    with stdin_lock:
                        stop_notes.add(meta["note"])
                if provider.has_job(meta["job_id"]):
                    provider.mark_cancelled(meta["job_id"])
            elif meta.get("kind") == "control":
                asked_by, activity = requests.get(meta["request_id"], (None, None))
                provider.drop_interaction(asked_by, meta["request_id"])
                if activity is not None:
                    provider._record_activity(
                        asked_by, {**activity, "status": meta["status"], "resolution": meta["label"]}
                    )
                    update(speaker(), status=JobStatus.RUNNING, phase="Claude working", latest_activity=meta["label"])

        def on_live():
            if speaker().live["held"]:
                push_live(speaker(), force=True)  # Re-reading goes faster than the live pace.
            provider.replay_done(job_id)
            stop_unheard()
            settle()

        if detached:
            process.on_input = on_input
            process.on_live = on_live

        def push_live(turn, force=False):
            live = turn.live
            now = time.monotonic()
            live["held"] = not force and now - live["last_push"] < 0.08
            if live["held"]:
                return
            live["last_push"] = now
            update(
                turn,
                status=JobStatus.RUNNING,
                phase="Claude responding",
                response=live["prefix"] + live["text"],
                latest_activity="Claude is responding.",
            )

        def read_stdout():
            nonlocal native_id
            try:
                for line in process.stdout:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    flow["heard"] = time.monotonic()
                    if event.get("session_id"):
                        native_id = "claude:" + event["session_id"]
                    kind = event.get("type")
                    top_level = not event.get("parent_tool_use_id")
                    if not flow["busy"] and top_level and (
                        kind in ("stream_event", "assistant", "user") or event.get("subtype") == "init"
                    ):
                        quiet(busy=True, notice=False)
                        settle()
                    if kind == "control_request":
                        handle_control_request(event)
                        continue
                    if kind == "control_cancel_request":
                        request_id = str(event.get("request_id") or "")
                        asked_by = requests.get(request_id, (job_id, None))[0]
                        if provider.drop_interaction(asked_by, request_id):
                            snapshot = provider.live_snapshot(asked_by)
                            previous = next(
                                (
                                    item
                                    for item in snapshot.activities
                                    if item["id"] == f"interaction-{request_id}"
                                ),
                                None,
                            )
                            if previous is not None:
                                provider._record_activity(
                                    asked_by,
                                    {
                                        **previous,
                                        "status": "cancelled",
                                        "resolution": "Claude retiró el pedido",
                                    },
                                )
                        continue
                    if kind == "stream_event":
                        stream = event.get("event") or {}
                        stream_type = stream.get("type")
                        if not top_level:
                            continue
                        turn = speaker()
                        live = turn.live
                        if stream_type == "message_start":
                            live["text"] = ""
                        elif stream_type == "content_block_delta":
                            delta = stream.get("delta") or {}
                            if delta.get("type") == "text_delta":
                                live["text"] += delta.get("text", "")
                                push_live(turn)
                        elif stream_type in ("content_block_stop", "message_stop"):
                            if live["text"]:
                                push_live(turn, force=True)
                        continue
                    if kind == "result":
                        take_result(event)
                        settle()
                        if flow["tasks"] and not input_state["closing"]:
                            update(
                                status=JobStatus.RUNNING,
                                response=main.live["prefix"].strip() or None,
                                latest_activity="Claude answered and waits for background tasks.",
                            )
                    elif kind == "assistant":
                        turn = owner(event)
                        live = turn.live
                        message_id = str(event.get("message", {}).get("id") or uuid4())
                        parent_id = event.get("parent_tool_use_id")
                        content = (event.get("message") or {}).get("content")
                        for block_index, block in enumerate(
                            content if isinstance(content, list) else []
                        ):
                            if not isinstance(block, dict):
                                continue
                            live["held"] = False
                            if block.get("type") == "text":
                                provider._record_activity(
                                    turn.job_id,
                                    entry(
                                        f"{message_id}-{block_index}",
                                        "commentary",
                                        block.get("text", ""),
                                        "",
                                        "completed",
                                        parent_id=parent_id,
                                    ),
                                )
                                if parent_id:
                                    # Subagent text belongs to its own node, never
                                    # to the main response shown in the chat.
                                    continue
                                update(
                                    turn,
                                    status=JobStatus.RUNNING,
                                    phase="Claude responding",
                                    response=live["prefix"] + block.get("text", ""),
                                    latest_activity="Claude is responding.",
                                )
                            elif block.get("type") == "tool_use":
                                activity = activity_item(block, completed=False)
                                if activity is not None and parent_id:
                                    activity["parent_id"] = str(parent_id)
                                provider._record_activity(turn.job_id, activity)
                                is_subagent = block.get("name") in {"Task", "Agent"}
                                update(
                                    turn,
                                    status=JobStatus.RUNNING,
                                    phase="Claude working",
                                    latest_activity=(
                                        "Subagente: "
                                        + str(
                                            (block.get("input") or {}).get("description")
                                            or "en curso"
                                        )
                                        if is_subagent
                                        else f"Claude: {block.get('name', 'tool')}"
                                    ),
                                )
                    elif kind == "user":
                        if event.get("isReplay") or pending_steers or stop_notes or guest is not None:
                            mark_consumed(event)
                        turn = owner(event)
                        blocks = (event.get("message") or {}).get("content")
                        # After /compact Claude replays the summary as a plain
                        # string; only tool results (lists of blocks) matter.
                        if not isinstance(blocks, list):
                            continue
                        for block in blocks:
                            if not isinstance(block, dict) or block.get("type") != "tool_result":
                                continue
                            tool_id = block.get("tool_use_id")
                            snapshot = provider.live_snapshot(turn.job_id)
                            previous = next(
                                (
                                    item
                                    for item in snapshot.activities
                                    if item["id"] == tool_id
                                ),
                                None,
                            )
                            if previous is not None:
                                content = block.get("content", "")
                                if isinstance(content, list):
                                    content = "\n".join(
                                        str(part.get("text", ""))
                                        for part in content
                                        if isinstance(part, dict)
                                        and part.get("type") == "text"
                                    )
                                provider._record_activity(
                                    turn.job_id,
                                    {
                                        **previous,
                                        "status": "failed"
                                        if block.get("is_error")
                                        else "completed",
                                        "detail": (
                                            previous["detail"] + "\n\n" + str(content)
                                        )[:16000],
                                    },
                                )
                    elif kind == "system" and event.get("subtype") == "compact_boundary":
                        speaker().compaction.update(event.get("compact_metadata") or {})
                    elif kind == "system" and event.get("status") == "compacting":
                        update(
                            speaker(),
                            status=JobStatus.RUNNING,
                            phase="Compacting",
                            latest_activity="Compactando la conversación.",
                        )
                    elif kind == "system" and event.get("subtype") == "background_tasks_changed":
                        # The whole list of what is alive in the background, each time it changes.
                        # Ambient ones are Claude's own housekeeping and never end.
                        tasks = [task for task in event.get("tasks") or [] if not task.get("ambient")]
                        alive = len(tasks)
                        flow["agents"] = any(task.get("task_type") != "local_bash" for task in tasks)
                        quiet(tasks=alive, notice=not alive and bool(flow["tasks"]) and not flow["busy"])
                        settle()
                    elif kind == "system":
                        update(
                            speaker(),
                            status=JobStatus.RUNNING,
                            phase="Claude working",
                            latest_activity="Claude session connected.",
                        )
            except Exception as exc:
                reader_errors.append(str(exc))
                # Never leave Claude waiting on an open stdin nobody reads.
                close_stdin()
                provider._terminate_process_tree(process, kill=True)

        def read_stderr():
            for line in process.stderr:
                errors.append(line.rstrip())
                del errors[:-30]

        readers = [
            threading.Thread(target=read_stdout, daemon=True),
            threading.Thread(target=read_stderr, daemon=True),
        ]
        for reader in readers:
            reader.start()
        try:
            if payload is not None:
                with stdin_lock:
                    write(payload, id="request")
        except OSError:
            pass  # Early startup/auth failures are reported through stdout/stderr.
        # Steering opens only after the request itself is on Claude's input.
        with provider._lock:
            provider._claude_steerers[job_id] = steer
            provider._inviters[job_id] = invite
        timeout = provider._timeout_seconds
        # A detached agent carries its own deadline, which a restart does not extend.
        return_code = process.wait(timeout=timeout if timeout and timeout > 0 and not detached else None)
        for reader in readers:
            reader.join(timeout=2)
        if provider._is_cancelled(job_id):
            return
        if detached and process.timed_out:
            raise subprocess.TimeoutExpired("claude", timeout or 0)
        if reader_errors:
            raise RuntimeError("Invalid Claude stream: " + reader_errors[0])
        if not main.results and detached and process.why == "huerfano":
            raise RuntimeError(ORPHAN_ERROR)
        if not main.results:
            raise RuntimeError(
                "Claude did not return a final result. " + "\n".join(errors)
            )
        if detached and process.why == "terminado":
            # The turn had finished; only the Bridge that closes the input was missing.
            return_code = 0
        _conclude(provider, main, update, return_code)
    except FileNotFoundError:
        update(
            status=JobStatus.FAILED,
            phase="Failed",
            error="Claude Code is not installed. Install it and authenticate on the bridge server, or set CLAUDE_COMMAND.",
        )
    except subprocess.TimeoutExpired:
        provider._terminate_process_tree(process, kill=True)
        update(
            status=JobStatus.FAILED,
            phase="Timed out",
            error="Claude execution timed out.",
        )
    except Exception as exc:
        update(status=JobStatus.FAILED, phase="Failed", error=str(exc))
    finally:
        with provider._lock:
            provider._claude_steerers.pop(job_id, None)
            provider._inviters.pop(job_id, None)
        if input_state["timer"] is not None:
            input_state["timer"].cancel()
        if guest is not None and guest.seen:
            # It was being answered here. One that Claude never took runs on its own, as the next turn.
            if provider._is_cancelled(job_id) and guest.job_id is not None:
                provider.mark_cancelled(guest.job_id)
            finish_guest(guest, None if guest.results else "Claude stopped before finishing this answer. " + "\n".join(errors))
        if process is not None:
            if process.poll() is None:
                provider._terminate_process_tree(process, kill=True)
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
        with provider._lock:
            provider._processes.pop(job_id, None)
        provider.clear_interactions(job_id)
        provider._cleanup_paths(cleanup_paths)


def _conclude(provider, turn, update, return_code=0):
    """Close a job with everything Claude answered to it; RuntimeError when that is a failure."""
    results, compaction = turn.results, turn.compaction
    result = results[-1]
    # A late instruction is answered as a continuation: keep every answer.
    response = "\n\n".join(
        str(item.get("result") or "").strip()
        for item in results
        if str(item.get("result") or "").strip()
    ) or (result.get("result") or "")
    if len(results) > 1:
        result = _merge_results(results)
    if return_code or result.get("is_error"):
        raise RuntimeError(
            response
            or "; ".join(result.get("errors", []))
            or f"Claude exited with code {return_code}."
        )
    denials = result.get("permission_denials") or []
    if denials and not response.strip():
        raise RuntimeError(
            "Claude requires tool permissions configured on the server. "
            "No permission was bypassed."
        )
    if denials:
        # Claude answered anyway: keep the answer and surface the blocked
        # tools as a warning step instead of failing the whole turn.
        names = sorted(
            {
                str(item.get("tool_name") or "herramienta")
                for item in denials
                if isinstance(item, dict)
            }
        ) or ["herramienta"]
        provider._record_activity(
            turn.job_id,
            entry(
                "permission-denials",
                "status",
                f"{len(denials)} uso(s) de herramienta bloqueado(s) por permisos: "
                + ", ".join(names),
                "No se saltó ningún permiso. Configurá los permisos de Claude en "
                "el servidor si estas herramientas son necesarias.",
                "warning",
            ),
        )
    if not response.strip() and compaction:
        before = compaction.get("pre_tokens")
        after = compaction.get("post_tokens")
        response = "Conversación compactada" + (
            f": {_compact_number(int(before))} → {_compact_number(int(after))} tokens de contexto."
            if isinstance(before, (int, float)) and isinstance(after, (int, float))
            else "."
        )
    usage_entry = _usage_activity(result)
    if usage_entry is not None:
        provider._record_activity(turn.job_id, usage_entry)
    update(
        turn,
        status=JobStatus.COMPLETED,
        response=response or "Execution completed.",
        phase="Completed",
        latest_activity="Claude returned a final response.",
    )


def _build_request(
    provider, message, *, image_paths, native_id, model, codex_options, workdir, uuid=None
) -> tuple[list[str], str]:
    """The Claude command line and the first line of its input."""
    option_args, option_context = translate_options(codex_options, workdir=workdir)
    command = shlex.split(provider._claude_command)
    if not command:
        raise ValueError("CLAUDE_COMMAND is empty.")
    command += [
        "--print",
        "--verbose",
        "--output-format",
        "stream-json",
        "--input-format",
        "stream-json",
        "--model",
        model.removeprefix("claude:"),
        "--effort",
        provider._claude_effort,
        "--include-partial-messages",
        # Echo every user message when Claude consumes it, so steering
        # instructions sent mid-turn can be tracked until answered.
        "--replay-user-messages",
        # Permission prompts, questions and plan approvals reach the
        # front through the stdio control protocol instead of being
        # silently denied.
        "--permission-prompt-tool",
        "stdio",
    ]
    if "--permission-mode" not in option_args:
        # The project's choice (saved from the front) wins over the server default.
        command += [
            "--permission-mode",
            project_permissions.effective_mode(workdir, provider._claude_permission_mode),
        ]
    if provider._claude_chrome and "--tools" not in option_args:
        # Restricted (read-only / no-tools) runs must not gain browser tools.
        command.append("--chrome")
    command += option_args
    if option_context and not message.lstrip().startswith("/"):
        # Slash commands (/compact, /cost…) only run when they are the
        # very first thing in the message, so they never get a prefix.
        message = option_context + "\n\n" + message
    command += [
        "--append-system-prompt",
        "Follow the project's AGENTS.md instructions: read applicable AGENTS.md "
        "files in the workspace and its ancestors before working, and nested ones "
        "before editing their directories. Never print secrets.",
    ]
    if native_id:
        command += ["--resume", native_id.removeprefix("claude:")]
    # Instructions go to the system prompt so the user's message reaches
    # Claude untouched (slash commands such as /compact keep working).
    content = [{"type": "text", "text": message}]
    for path in image_paths or []:
        media_type = mimetypes.guess_type(path)[0]
        if media_type not in {"image/png", "image/jpeg", "image/gif", "image/webp"}:
            raise ValueError(f"Unsupported Claude image type: {media_type}")
        content.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": base64.b64encode(Path(path).read_bytes()).decode(
                        "ascii"
                    ),
                },
            }
        )
    payload = (
        json.dumps(
            {
                "type": "user",
                **({"uuid": uuid} if uuid else {}),
                "message": {
                    "role": "user",
                    "content": content,
                },
            }
        )
        + "\n"
    )
    return command, payload


def _same_command(one: list[str], other: list[str]) -> bool:
    """If both turns would run with the same model, options, permissions and brake; only the resumed session may differ."""

    def bare(command):
        command = list(command)
        if "--resume" in command:
            at = command.index("--resume")
            del command[at : at + 2]
        return command

    return bare(one) == bare(other)


def _merge_results(results: list[dict]) -> dict:
    """Fold the results of one process (original turn plus continuations)."""
    merged = dict(results[-1])
    merged["permission_denials"] = [
        denial for item in results for denial in (item.get("permission_denials") or [])
    ]
    usage: dict[str, int] = {}
    for item in results:
        for key, value in (item.get("usage") or {}).items():
            if isinstance(value, (int, float)):
                usage[key] = usage.get(key, 0) + int(value)
    merged["usage"] = usage
    for key in ("total_cost_usd", "num_turns", "duration_ms"):
        values = [item.get(key) for item in results if isinstance(item.get(key), (int, float))]
        if values:
            merged[key] = sum(values)
    return merged


def _compact_number(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}k"
    return str(value)


def _usage_activity(result: dict) -> dict[str, str] | None:
    """Summarize tokens and cost of a Claude turn as a public activity."""
    usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
    def as_int(key: str) -> int:
        value = usage.get(key)
        return int(value) if isinstance(value, (int, float)) else 0

    input_tokens = (
        as_int("input_tokens")
        + as_int("cache_read_input_tokens")
        + as_int("cache_creation_input_tokens")
    )
    output_tokens = as_int("output_tokens")
    cost = result.get("total_cost_usd")
    if not input_tokens and not output_tokens and not isinstance(cost, (int, float)):
        return None
    parts = [
        f"{_compact_number(input_tokens)} entrada",
        f"{_compact_number(output_tokens)} salida",
    ]
    if isinstance(cost, (int, float)):
        parts.append(f"US${cost:.3f}")
    turns = result.get("num_turns")
    detail = json.dumps(
        {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_input_tokens": as_int("cache_read_input_tokens"),
            "total_cost_usd": cost,
            "num_turns": turns,
            "duration_ms": result.get("duration_ms"),
        }
    )
    return entry("usage", "usage", " · ".join(parts), detail, "completed")
