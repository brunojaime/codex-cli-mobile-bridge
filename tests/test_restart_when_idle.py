"""El reinicio sólo se da por bueno si contesta un proceso nuevo; un error no es un éxito ni deja el Bridge en pausa."""
import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts/restart_when_idle.sh"


class FakeBridge:
    def __init__(self, tmp: Path, *, jobs=0, detached=0, refuse=0, restarts="yes", after="new1234", fails=False, status_fails=False):
        self.tmp, self.jobs, self.refuse, self.after, self.status_fails = tmp, jobs, refuse, after, status_fails
        self.detached, self.drain = detached, False
        self.asked: list[bool] = []
        (tmp / "bin").mkdir()
        (tmp / "pid").write_text("100")
        change = {"yes": f"echo 200 > {tmp}/pid", "same": ":", "fails": "exit 1"}[restarts]
        fake = tmp / "bin/launchctl"
        fake.write_text(f"""#!/bin/bash
if [[ $1 == list ]]; then printf '{{\\n\\t"PID" = %s;\\n}};\\n' "$(cat {tmp}/pid)"; exit; fi
echo "$@" >> {tmp}/calls; {change}
""")
        fake.chmod(0o755)
        me = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def answer(self, status, body):
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path == "/health":
                    new = (tmp / "pid").read_text().strip() == "200"
                    return self.answer(500, {}) if new and fails else self.answer(200, {"backend_commit": me.after if new else "old0000"})
                if me.drain and me.status_fails:
                    return self.answer(500, {})
                self.answer(200, me.status())

            def do_POST(self):
                want = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["requested"]
                me.asked.append(want)
                if want and me.refuse:
                    me.refuse -= 1
                    me.drain = True  # El peor caso: quedó en pausa y contestó error.
                    return self.answer(500, {})
                me.drain = want
                self.answer(200, me.status())

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def status(self):
        return {"active_job_count": self.jobs, "detached_job_count": self.detached, "requested": self.drain, "ready_to_restart": self.drain and not self.jobs and not self.status_fails}

    def run(self, wait="20", *more):
        env = {"HOME": str(self.tmp), "PATH": f"{self.tmp}/bin:{os.environ['PATH']}", "RESTART_STEP_SECONDS": "0.02"}
        done = subprocess.run([str(SCRIPT), "--url", f"http://127.0.0.1:{self.server.server_port}", "--launchd", "x", "--expect-commit", "new",
                               "--poll", "0.1", "--max-wait", wait, *more], env=env, capture_output=True, text=True, timeout=60, check=False)
        self.server.shutdown()
        self.server.server_close()
        return done.returncode, done.stdout

    @property
    def restarted(self):
        return (self.tmp / "calls").exists()


@pytest.mark.parametrize(("case", "code", "restarted", "says"), [
    ({}, 0, True, "pid 100 -> 200, backend_commit=new1234"),
    ({"refuse": 2}, 0, True, "refused the drain"),
    ({"after": "old0000"}, 3, True, "unexpected commit"),
    ({"restarts": "same"}, 5, True, "never changed"),
    ({"restarts": "fails"}, 5, True, "restart command failed"),
    ({"fails": True}, 4, True, "did not become healthy"),
])
def test_only_a_new_process_on_the_expected_commit_is_success(tmp_path, case, code, restarted, says):
    bridge = FakeBridge(tmp_path, **case)
    got, out = bridge.run()
    assert (got, bridge.restarted) == (code, restarted), out
    assert says in out and bridge.drain is False
    assert not (tmp_path / ".cache/nienfos-presupuesto/reinicio-pendiente").exists()


@pytest.mark.parametrize("case", [{"jobs": 2}, {"refuse": 999}, {"status_fails": True}])
def test_without_a_free_moment_nothing_is_restarted_nor_left_paused(tmp_path, case):
    bridge = FakeBridge(tmp_path, **case)
    got, out = bridge.run(wait="2")
    assert (got, bridge.restarted, bridge.drain) == (124, False, False), out
    assert not (tmp_path / ".cache/nienfos-presupuesto/reinicio-pendiente").exists()


def test_a_full_disk_does_not_break_the_wait(tmp_path):
    (tmp_path / ".cache").write_text("no es una carpeta")  # Escribir la marca falla, como con el disco lleno.
    bridge = FakeBridge(tmp_path, jobs=1)
    got, out = bridge.run(wait="1")
    assert (got, bridge.restarted) == (124, False), out


def test_agents_outside_the_bridge_only_hold_the_restart_when_asked(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert FakeBridge(tmp_path / "a", detached=3).run()[0] == 0
    held = FakeBridge(tmp_path / "b", detached=3)
    assert (held.run("1", "--wait-detached")[0], held.restarted) == (124, False)
