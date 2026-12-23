"""A slow or interrupted hand-off to the Bridge must never lose the answer."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.whatsapp_ingest import interactive, worker as worker_module
from services.whatsapp_ingest.worker import BridgeClient

PROJECT = "demo"
TEXT = "Dame la transcripción"


class Bridge:
    """Real HTTP server, so timeouts are the real ones."""

    def __init__(self):
        self.delay = 0.0
        self.posts = 0
        self.messages = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, value):
                try:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(json.dumps(value).encode())
                except OSError:
                    pass

            def do_GET(self):
                if self.path.startswith("/response/"):
                    self.reply({"status": "completed", "response": "Listo"})
                elif self.path.startswith("/sessions/"):
                    self.reply({"messages": outer.messages})
                else:
                    self.reply([])

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.posts += 1
                time.sleep(outer.delay)
                outer.add(body["message"], "job-1")
                self.reply({"job_id": "job-1", "session_id": "s1"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def add(self, content, job, created=None):
        created = datetime.fromtimestamp(created or time.time(), timezone.utc)
        self.messages.append(
            {"role": "user", "content": content, "job_id": job,
             "created_at": created.isoformat().replace("+00:00", "Z")}
        )


@pytest.fixture
def env(tmp_path):
    bridge = Bridge()
    client = BridgeClient(bridge.url, timeout_seconds=0.3)
    projects = tmp_path / "projects"
    (projects / PROJECT).mkdir(parents=True)
    data = tmp_path / "data"
    folder = data / "inbox" / PROJECT / "2026-12-23" / "M1"
    folder.mkdir(parents=True)
    (folder / "message.json").write_text("{}")
    root = data / "interactive"
    (root / "requests").mkdir(parents=True)
    (root / "config.json").write_text('{"enabled": true}')
    (root / "catalog.json").write_text("{}")
    record = SimpleNamespace(path=folder)

    def send(records):
        (folder / "channel-session.json").write_text('{"session_id": "s1"}')
        response = client.submit_standard(
            session_id="s1", workspace_path=projects / PROJECT, prompt=TEXT
        )
        (folder / worker_module.SUBMISSION_FILENAME).write_text(
            json.dumps({"session_id": "s1", "job_id": response["job_id"]})
        )

    worker = SimpleNamespace(
        settings=SimpleNamespace(data_dir=data, projects_root=projects),
        bridge=client, direct_cli_bridge=client,
        _prepare_record=lambda source: record, _process_channel_batch=send,
    )
    file = root / "requests" / "r1.json"

    def write(**extra):
        file.write_text(json.dumps({
            "id": "r1", "status": "queued", "records": [str(folder.relative_to(data))],
            "project": PROJECT, "cli": True, "channel": "whatsapp", **extra}))

    yield SimpleNamespace(
        bridge=bridge, worker=worker, folder=folder, write=write,
        read=lambda: json.loads(file.read_text()),
        tick=lambda: interactive.tick(worker),
    )
    bridge.server.shutdown()


@pytest.fixture(autouse=True)
def message_text(monkeypatch):
    monkeypatch.setattr(worker_module, "build_direct_cli_message", lambda records: TEXT)


def test_slow_acceptance_is_waited_for(env):
    env.bridge.delay = 1.0  # beyond the general timeout
    env.write()
    env.tick()
    assert (env.read()["status"], env.read()["reply"]) == ("finished", "Listo")
    assert env.bridge.posts == 1


def test_lost_acceptance_is_recovered_without_sending_twice(env, monkeypatch):
    monkeypatch.setattr(worker_module, "MESSAGE_SUBMIT_TIMEOUT_SECONDS", 0.3)
    env.bridge.delay = 1.0
    env.write()
    env.tick()
    assert env.read()["status"] == "submitting"
    env.tick()  # the Bridge has not registered it yet
    assert env.read()["status"] == "submitting"
    time.sleep(1.2)
    env.tick()
    assert (env.read()["status"], env.read()["reply"]) == ("finished", "Listo")
    assert env.bridge.posts == 1


def test_unconfirmed_request_tells_the_user(env):
    (env.folder / "channel-session.json").write_text('{"session_id": "s1"}')
    env.write(status="submitting", submit_text=TEXT,
              submit_started_at=time.time() - interactive.RECOVERY_WINDOW_SECONDS - 1)
    env.tick()
    assert env.read()["reply"] == interactive.UNCERTAIN_REPLY
    assert env.bridge.posts == 0


def test_failure_before_sending_tells_the_user(env):
    env.write(status="submitting", submit_started_at=time.time())
    env.tick()
    assert env.read()["reply"] == interactive.NOT_SENT_REPLY


def test_request_that_never_gets_sent_tells_the_user(env):
    env.write(project="no-existe",
              first_error_at=time.time() - interactive.QUEUED_FAILURE_WINDOW_SECONDS - 1)
    env.tick()
    assert env.read()["reply"] == interactive.NOT_SENT_REPLY


def test_old_stuck_requests_are_left_alone(env):
    env.write(status="submitting", last_error="BridgeRequestError")
    before = env.read()
    env.tick()
    assert env.read() == before


def test_other_messages_in_the_chat_are_not_taken_as_the_answer(env):
    start = time.time()
    client = env.worker.bridge
    find = lambda: client.find_submitted_job(session_id="s1", prompt=TEXT, not_before=start)
    env.bridge.add(TEXT, "viejo", start - 60)
    assert find() is None
    env.bridge.add("otra cosa", "a", start + 1)
    env.bridge.add("otra más", "b", start + 2)
    assert find() is None
    env.bridge.add(TEXT, "mio", start + 3)
    assert find() == "mio"
