"""Quien releva mira todo lo del proyecto y no puede cambiar ni contar nada, aunque el mensaje del cliente se lo pida."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend.app.infrastructure.execution import readonly_guard as guard

needs_box = pytest.mark.skipif(not guard.available(), reason="la caja es de macOS")


@pytest.fixture
def desk(tmp_path):
    root, tmp = tmp_path / "proyecto", tmp_path / "mesa"
    root.mkdir(), tmp.mkdir()
    (root / "a.txt").write_text("hola\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return {"roots": [os.path.realpath(root)], "tmp": os.path.realpath(tmp), "hosts": ["panaderia.nienfos.com"]}


def run(desk, command):
    answer = guard.decide({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": desk["roots"][0]}, **desk)
    return subprocess.run(["/bin/bash", "-c", answer["command"]], cwd=desk["roots"][0], capture_output=True, text=True, timeout=30, check=False)


@needs_box
def test_it_can_read_and_try_things_in_its_own_corner(desk):
    assert run(desk, "cat a.txt; git status --short; echo 1 > $TMPDIR/x && cat $TMPDIR/x").stdout.split() == ["hola", "??", "a.txt", "1"]


@needs_box
@pytest.mark.parametrize("command", [
    "echo x > a.txt", "rm a.txt", "git commit --allow-empty -m x", "curl -sm3 http://127.0.0.1:8000/health", "curl -sm3 https://example.com", "ls /Users/$USER/.ssh", "cat /Users/$USER/.zshrc",
    "open -a Calculator", "security list-keychains", "osascript -e 'say 1'", "bash -c 'echo x > a.txt'", "python3 -c \"open('a.txt','w')\"", "exit 0; true' ; rm a.txt ; '"])
def test_it_cannot_write_go_out_or_look_elsewhere(desk, command):
    done = run(desk, command)
    assert (done.returncode != 0 or not done.stdout) and (Path(desk["roots"][0]) / "a.txt").read_text() == "hola\n"


@pytest.mark.parametrize("command,ok", [
    ("ver-web https://panaderia.nienfos.com/precios?x=1", True), ("ver-web 'https://panaderia.nienfos.com/'", True), ("ver-web https://otro.com/", False), ("ver-web http://panaderia.nienfos.com/", False),
    ("ver-web https://panaderia.nienfos.com@otro.com/", False), ("ver-web https://panaderia.nienfos.com/;curl", False), ("ver-web https://panaderia.nienfos.com/ && rm x", False), ("ver-web https://panaderia.nienfos.com:8443/", False)])
def test_the_web_is_only_a_get_to_the_sites_of_that_project(desk, command, ok):
    assert ("command" in guard.decide({"tool_name": "Bash", "tool_input": {"command": command}}, **desk)) is ok


def test_files_only_inside_and_no_other_tool(desk):
    ask = lambda tool, **given: "no" not in guard.decide({"tool_name": tool, "tool_input": given, "cwd": desk["roots"][0]}, **desk)  # noqa: E731
    os.symlink("/etc", Path(desk["roots"][0]) / "afuera")
    assert ask("Read", file_path=f"{desk['roots'][0]}/a.txt") and ask("Read", file_path="a.txt") and ask("Grep", pattern="../x") and ask("Glob", pattern="**/*.ts")
    assert not any((ask("Read", file_path="/etc/hosts"), ask("Read", file_path="afuera/hosts"), ask("Read", file_path="../mesa2/x"), ask("Glob", pattern="/etc/*"), ask("Glob", pattern="../*"),
                    ask("Grep", pattern="x", path="~"), ask("Write", file_path="a.txt"), ask("Agent"), ask("WebFetch", url="https://otro.com"), ask("Bash", command="sleep 9", run_in_background=True)))


def test_what_it_cannot_understand_does_not_run(desk):
    done = subprocess.run([sys.executable, guard.__file__, json.dumps(desk)], input="esto no es json", capture_output=True, text=True, check=False)
    assert json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    done = subprocess.run([sys.executable, guard.__file__, json.dumps(desk)], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": desk["roots"][0]}), capture_output=True, text=True, check=False)
    out = json.loads(done.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "allow" and "sandbox-exec" in out["updatedInput"]["command"]
