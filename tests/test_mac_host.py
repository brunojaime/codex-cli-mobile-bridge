"""Cosas que sólo fallaban con el Bridge corriendo en una Mac."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from backend.app.application.services import project_charter_document_service as charter
from backend.app.application.services.script_environment import script_environment
from backend.app.infrastructure.codex_tooling import _run_codex_app_server_requests
from backend.app.infrastructure.media import process_limits


def test_scripts_get_the_bridge_python_with_yaml(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    env = script_environment({"EXTRA": "1"})
    assert env["EXTRA"] == "1"
    assert env["PATH"].split(os.pathsep) == [
        str(Path(sys.executable).parent),
        "/usr/bin",
        "/bin",
    ]
    subprocess.run(["python3", "-c", "import yaml"], env=env, check=True)


@pytest.mark.parametrize(("platform", "caps_memory"), [("darwin", False), ("linux", True)])
def test_memory_cap_is_skipped_only_on_macos(monkeypatch, platform, caps_memory):
    import resource

    applied = []
    monkeypatch.setattr(resource, "setrlimit", lambda kind, _: applied.append(kind))
    monkeypatch.setattr(process_limits.sys, "platform", platform)
    process_limits.limit_process(cpu_seconds=1, file_bytes=1, memory_bytes=1)
    assert {resource.RLIMIT_CPU, resource.RLIMIT_FSIZE} <= set(applied)
    assert (resource.RLIMIT_AS in applied) is caps_memory


def test_app_server_replies_that_arrive_together_are_all_read(tmp_path):
    server = tmp_path / "server.py"
    server.write_text(
        "import sys\n"
        "sys.stdin.readline(); sys.stdin.readline()\n"
        'sys.stdout.write(\'{"id": 1, "result": {}}\\n{"id": 2, "result": {}}\\n\')\n'
        "sys.stdout.flush()\n"
        "sys.stdin.read()\n"
    )
    responses, error = _run_codex_app_server_requests(
        f"{sys.executable} {server}",
        requests=[{"id": 1, "method": "a"}, {"id": 2, "method": "b"}],
        timeout_seconds=5,
    )
    assert error is None
    assert set(responses) == {1, 2}, json.dumps(responses)


def test_chrome_is_searched_where_macos_installs_it():
    assert any(c.startswith("/Applications/") for c in charter._CHROME_CANDIDATES)
