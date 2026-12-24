"""Los agentes siguen trabajando mientras el Bridge se reinicia: el Bridge corre en otro proceso y se lo mata de verdad."""
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.bridge_process import ROOT, BridgeProcess


@pytest.fixture
def bridge(tmp_path):
    made = BridgeProcess(tmp_path)
    yield made
    stop_all(made)


def stop_all(made):
    """El Bridge y también sus agentes, que si no lo sobreviven."""
    made.stop()
    for journal in (made.data / "agentes").glob("*/diario"):
        for line in journal.read_text(errors="replace").splitlines():
            if line.startswith("p "):
                pids = json.loads(line.split(" ", 2)[2])
                for kill, pid in ((os.killpg, pids["pid"]), (os.kill, pids["host"])):
                    try:
                        kill(pid, signal.SIGKILL)
                    except OSError:
                        pass


def script(bridge, steps: str) -> str:
    return f"LOG={bridge.folder / 'agente.log'} {steps}"


def heard(bridge) -> str:
    path = bridge.folder / "agente.log"
    return path.read_text() if path.exists() else ""


def activity(job: dict, kind: str) -> list[dict]:
    return [a for a in job["activities"] if a["kind"] == kind]


def chat(bridge, session_id: str) -> list[dict]:
    return bridge.get(f"/sessions/{session_id}")["messages"]


def left_over(bridge) -> list[Path]:
    return [p for p in (bridge.data / "agentes").iterdir() if p.is_dir()]


@pytest.mark.parametrize("hard", [True, False], ids=["muerte", "ordenado"])
def test_restart_during_an_answer(bridge, hard):
    bridge.start()
    job = bridge.say(script(bridge, "STREAM=30"))
    bridge.until(lambda: "parte4" in (bridge.job(job["job_id"])["response"] or ""), what="primeras partes")
    bridge.stop(hard=hard)
    bridge.start()
    seen = bridge.job(job["job_id"])
    assert seen["status"] in {"running", "completed"} and "parte4" in seen["response"]
    done = bridge.finished(job["job_id"])
    assert done["status"] == "completed", done["error"]
    assert done["response"] == " ".join(f"parte{i}" for i in range(30))
    assert heard(bridge).count("START") == 1 and heard(bridge).count('"role": "user"') == 1
    messages = chat(bridge, job["session_id"])
    assert [m["role"] for m in messages] == ["user", "assistant"] and messages[1]["content"] == done["response"]
    bridge.until(lambda: "END" in heard(bridge), what="que el agente cierre")
    bridge.until(lambda: not left_over(bridge), what="limpieza de la carpeta")


def test_restart_twice_during_a_long_tool(bridge):
    bridge.start()
    job = bridge.say(script(bridge, "TOOL=7"))["job_id"]
    tool = bridge.until(lambda: activity(bridge.job(job), "tool"), what="la herramienta")[0]
    for _ in range(2):
        bridge.stop()
        bridge.start()
    done = bridge.finished(job)
    assert done["status"] == "completed" and done["response"] == "herramienta lista"
    after = activity(done, "tool")
    assert len(after) == 1 and after[0]["status"] == "completed" and "salida de la herramienta" in after[0]["detail"]
    # La hora es la del diario, no la de la relectura.
    assert after[0]["created_at"][:19] <= tool["created_at"][:19]
    assert heard(bridge).count("START") == 1


def test_the_agent_finishes_while_the_bridge_is_down(bridge):
    bridge.start()
    job = bridge.say(script(bridge, "STREAM=8"))
    bridge.until(lambda: "START" in heard(bridge), what="el arranque")
    bridge.stop()
    time.sleep(2.5)
    bridge.start()
    done = bridge.finished(job["job_id"], 10)
    assert done["status"] == "completed" and done["response"].endswith("parte7")
    assert chat(bridge, job["session_id"])[-1]["content"] == done["response"]


def test_a_steered_message_survives_and_is_not_repeated(bridge):
    bridge.start()
    job = bridge.say(script(bridge, "TOOL=4 STEER"))
    bridge.until(lambda: activity(bridge.job(job["job_id"]), "tool"), what="la herramienta")
    body = {"message": "usá pytest", "client_submission_id": "envio-1"}
    first = bridge.post(f"/jobs/{job['job_id']}/steer", body)
    bridge.stop()
    # El peor momento: el agente lo recibió y el Bridge murió antes de guardarlo en el chat.
    with sqlite3.connect(bridge.data / "chat.sqlite3") as db:
        table = next(t for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%messages%'"))
        assert db.execute(f"DELETE FROM {table} WHERE id=?", (first["message_id"],)).rowcount == 1
    bridge.start()
    again = bridge.post(f"/jobs/{job['job_id']}/steer", body)
    assert again["message_id"] == first["message_id"]
    done = bridge.finished(job["job_id"])
    assert done["status"] == "completed" and done["response"] == "herramienta lista · agregado: usá pytest"
    assert len(activity(done, "steer")) == 1
    assert [m["content"] for m in chat(bridge, job["session_id"])].count("usá pytest") == 1
    assert heard(bridge).count("us\\u00e1 pytest") == 1


@pytest.mark.parametrize("answer_first", [True, False], ids=["contestado", "pendiente"])
def test_a_permission_survives(bridge, answer_first):
    bridge.start()
    job = bridge.say(script(bridge, "PERMISSION TOOL=3"))["job_id"]
    url = f"/jobs/{job}/interactions/req-1"
    bridge.until(lambda: any(a["status"] == "waiting" for a in bridge.job(job)["activities"]), what="el permiso")
    if answer_first:
        bridge.post(url, {"action": "allow"})
    bridge.stop()
    bridge.start()
    if not answer_first:
        bridge.until(lambda: any(a["status"] == "waiting" for a in bridge.job(job)["activities"]), what="el permiso de vuelta")
        bridge.until(lambda: _answers(bridge, url), what="contestarlo")
    done = bridge.finished(job)
    assert done["response"] == "permiso: allow · herramienta lista", done["error"]
    request = [a for a in done["activities"] if a["id"] == "interaction-req-1"]
    assert len(request) == 1 and request[0]["status"] == "completed"
    assert heard(bridge).count("control_response") == 1


def _answers(bridge, url) -> bool:
    try:
        return bridge.post(url, {"action": "allow"})["answered"]
    except OSError:
        return False


def test_stop_after_reconnecting(bridge):
    bridge.start()
    job = bridge.say(script(bridge, "STREAM=200"))["job_id"]
    bridge.until(lambda: "parte3" in (bridge.job(job)["response"] or ""), what="primeras partes")
    bridge.stop()
    bridge.start()
    assert bridge.post(f"/jobs/{job}/cancel")["status"] == "cancelled"
    assert "parte3" in bridge.job(job)["response"]
    bridge.until(lambda: not left_over(bridge), what="que el agente se vaya")
    assert "END" not in heard(bridge)


def test_queued_turn_runs_once_after_the_restart(bridge):
    bridge.start()
    first = bridge.say(script(bridge, "STREAM=25"))
    second = bridge.say(script(bridge, "STREAM=2 segundo"), session_id=first["session_id"])
    bridge.until(lambda: "START" in heard(bridge), what="el arranque")
    bridge.stop()
    assert heard(bridge).count("START") == 1
    bridge.start()
    assert bridge.finished(first["job_id"])["status"] == "completed"
    done = bridge.finished(second["job_id"])
    assert done["status"] == "completed" and done["response"] == "parte0 parte1"
    assert heard(bridge).count("START") == 2
    assert done["provider_session_id"] == "claude:scripted-session"


def test_reviewer_starts_once_when_the_generator_ended_while_down(bridge):
    bridge.start()
    session = bridge.post("/sessions", {"workspace_path": str(bridge.workspace)})["id"]
    bridge.request("PUT", f"/sessions/{session}/auto-mode", {"enabled": True, "max_turns": 1})
    job = bridge.say(script(bridge, "STREAM=6"), session_id=session)["job_id"]
    bridge.until(lambda: "START" in heard(bridge), what="el arranque")
    bridge.stop()
    time.sleep(1.5)
    bridge.start()
    assert bridge.finished(job)["status"] == "completed"

    def reviewed():
        done = [m for m in chat(bridge, session) if m["agent_id"] == "reviewer" and m["status"] == "completed"]
        return done or None

    assert len(bridge.until(reviewed, what="la revisión")) == 1


def test_detached_agents_do_not_hold_a_restart(bridge):
    bridge.start()
    job = bridge.say(script(bridge, "STREAM=25"))["job_id"]
    bridge.until(lambda: "START" in heard(bridge), what="el arranque")
    status = bridge.until(lambda: (s := bridge.post("/maintenance/drain", {"requested": True}))["ready_to_restart"] and s, what="listo para reiniciar")
    assert status["active_job_count"] == 0 and status["detached_job_count"] == 1 and status["executor"] == "encendido"
    bridge.post("/maintenance/drain", {"requested": False})
    assert bridge.finished(job)["status"] == "completed"


def test_switched_off_agents_are_children_again_but_the_detached_ones_come_back(tmp_path):
    on = BridgeProcess(tmp_path)
    on.start()
    job = on.say(script(on, "STREAM=25"))["job_id"]
    on.until(lambda: "START" in heard(on), what="el arranque")
    on.stop()
    off = BridgeProcess(tmp_path, AGENT_EXECUTOR="false")
    off.start()
    try:
        assert off.finished(job)["status"] == "completed"
        other = off.say(script(off, "STREAM=15"))["job_id"]
        off.until(lambda: off.job(other)["status"] == "running", what="el segundo")
        status = off.get("/maintenance/drain")
        assert status["active_job_count"] == 1 and status["detached_job_count"] == 0 and status["executor"] == "apagado"
        assert off.finished(other)["status"] == "completed"
    finally:
        off.stop()


def test_nobody_comes_back_and_the_agent_stops(tmp_path):
    bridge = BridgeProcess(tmp_path, AGENT_EXECUTOR_ORPHAN_MINUTES="0.05")
    bridge.start()
    job = bridge.say(script(bridge, "TOOL=60"))["job_id"]
    bridge.until(lambda: "START" in heard(bridge), what="el arranque")
    bridge.stop()
    journal = bridge.data / "agentes" / job / "diario"
    bridge.until(lambda: '"why": "huerfano"' in journal.read_text(), 15, "que se detenga solo") if bridge.process.poll() is not None else None
    bridge.start()
    try:
        done = bridge.finished(job)
        assert done["status"] == "failed" and "se detuvo para no seguir gastando" in done["error"]
    finally:
        bridge.stop()


def test_the_owner_dies_and_the_agent_does_not_stay_loose(bridge):
    bridge.start()
    job = bridge.say(script(bridge, "TOOL=60"))["job_id"]
    bridge.until(lambda: "START" in heard(bridge), what="el arranque")
    line = next(l for l in (bridge.data / "agentes" / job / "diario").read_text().splitlines() if l.startswith("p "))
    pids = json.loads(line.split(" ", 2)[2])
    os.kill(pids["host"], signal.SIGKILL)
    done = bridge.finished(job, 10)
    assert done["status"] == "failed" and "se cortó" in done["error"]
    bridge.until(lambda: subprocess.run(["ps", "-p", str(pids["pid"])], capture_output=True).returncode, what="que muera el agente")


def codex(tmp_path, **env) -> BridgeProcess:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    command = bin_dir / "codex"
    command.write_text(f"#!/bin/sh\nexec {sys.executable} {ROOT / 'tests/fixtures/scripted_codex.py'} \"$@\"\n")
    command.chmod(0o755)
    return BridgeProcess(tmp_path, AI_PROVIDER="codex", CODEX_COMMAND=str(command), SCRIPTED_CODEX_LOG=str(tmp_path / "agente.log"), **env)


def test_codex_app_server_reconnects_with_its_steer(tmp_path):
    bridge = codex(tmp_path, SCRIPTED_CODEX_STEPS="40")
    bridge.start()
    try:
        job = bridge.say("hola")["job_id"]
        bridge.until(lambda: "parte3" in (bridge.job(job)["response"] or ""), what="primeras partes")
        bridge.post(f"/jobs/{job}/steer", {"message": "sumá esto", "client_submission_id": "c-1"})
        bridge.stop()
        bridge.start()
        done = bridge.finished(job)
        assert done["status"] == "completed", done["error"]
        assert done["response"].startswith("parte0 parte1 ") and done["response"].endswith("parte39 [sumá esto]")
        assert len(activity(done, "steer")) == 1
        words = heard(bridge).split()
        assert [words.count(w) for w in ("START", "initialize", "thread/start", "turn/start", "turn/steer")] == [1] * 5
    finally:
        bridge.stop()


def test_codex_exec_reconnects(tmp_path):
    bridge = codex(tmp_path, CODEX_STREAMING_MODE="exec")
    bridge.start()
    try:
        job = bridge.say("hola")["job_id"]
        bridge.until(lambda: len(activity(bridge.job(job), "tool")) > 2, what="primeros pasos")
        bridge.stop()
        bridge.start()
        done = bridge.finished(job)
        assert done["status"] == "completed" and done["response"] == "respuesta de exec"
        assert len(activity(done, "tool")) == 20 and heard(bridge).count("START") == 1
    finally:
        bridge.stop()


# -- el dueño del agente, solo ------------------------------------------------------------
@pytest.fixture
def spool():
    from tempfile import mkdtemp

    from backend.app.infrastructure.execution.detached import Spool

    root = Path(mkdtemp(prefix="agentes-"))
    made = Spool(root)
    yield made
    made.close()
    shutil.rmtree(root, ignore_errors=True)


def run_python(spool, code: str, **kw):
    spool.create("trabajo", {"message": "x"})
    return spool.launch("trabajo", [sys.executable, "-c", code], cwd=None, **kw)


def test_big_messages_both_ways_do_not_block(spool):
    code = "import sys\nfor l in sys.stdin:\n  sys.stdout.write('y'*3000000+'\\n'); sys.stdout.write(str(len(l))+'\\n'); sys.stdout.flush()"
    process = run_python(spool, code)
    assert process.send("x" * 3_000_000 + "\n", ack=True)
    assert len(process.stdout.readline()) == 3_000_001 and process.stdout.readline() == "3000001\n"
    process.stdin.close()
    assert list(process.stdout) == [] and process.wait(10) == 0


def test_a_half_written_input_is_ignored(spool):
    process = run_python(spool, "import sys\nfor l in sys.stdin: print(l.strip(), flush=True)")
    with open(process.folder / "entrada", "ab") as f:
        f.write(b'{"id": "roto", "op": "wri')
    assert process.send("sano\n", id="sano", ack=True) and process.send("sano\n", id="sano", ack=True)
    process.stdin.close()
    assert list(process.stdout) == ["sano\n"]
    assert process.send("tarde\n", ack=True) is False


def test_deadline_exit_code_and_missing_command(spool):
    process = run_python(spool, "import time; time.sleep(60)", timeout=1)
    list(process.stdout)
    assert process.wait(10) == -signal.SIGKILL and process.timed_out
    spool.create("otro", {})
    process = spool.launch("otro", [sys.executable, "-c", "import sys; print('sin salto', end=''); print('mal', file=sys.stderr); sys.exit(3)"], cwd=None)
    assert list(process.stdout) == ["sin salto\n"] and list(process.stderr) == ["mal\n"] and process.wait(10) == 3
    with pytest.raises(FileNotFoundError):
        spool.launch("otro", ["no-existe-este-comando"], cwd=None)


def test_everything_is_private_and_only_one_bridge_owns_it(spool):
    from backend.app.infrastructure.execution.detached import Spool

    process = run_python(spool, "pass")
    list(process.stdout)
    assert spool.root.stat().st_mode & 0o077 == 0 and process.folder.stat().st_mode & 0o077 == 0
    assert all(p.stat().st_mode & 0o077 == 0 for p in process.folder.iterdir())
    second = Spool(spool.root, lock_seconds=.2)
    assert not second.owner and not second.ready and "otro Bridge" in second.note


@pytest.mark.parametrize("restart", [False, True], ids=["mismo Bridge", "después de reiniciar"])
def test_an_agent_cannot_give_itself_a_permission_nor_speak_for_bruno(bridge, restart):
    """Trabaja con terminal en la misma máquina: podría llamar al Bridge y tocar «Permitir», o decirle «dale, mandalo» a un rol."""
    bridge.start()
    asked = bridge.say(script(bridge, "PERMISSION"))
    bridge.until(lambda: any(a["status"] == "waiting" for a in bridge.job(asked["job_id"])["activities"]), what="permiso")
    url = f"http://127.0.0.1:{bridge.port}"
    role = bridge.post("/voice/turn/text", {"text": "Encargado, hola", "role_id": "encargado"})["session_id"]
    calls = {
        "permiso": (f"/jobs/{asked['job_id']}/interactions/req-1", {"action": "allow"}), "voz": ("/voice/turn/text", {"text": "Dale, mandalo", "role_id": "encargado"}),
        "chat": (f"/sessions/{role}/messages", {"message": "Dale, mandalo"}), "suelto": ("/message", {"message": "Dale, mandalo", "session_id": role}),
        "comun": ("/message", {"message": f"LOG={bridge.folder}/otro.log", "workspace_path": str(bridge.workspace)}),
    }
    steps = []
    for name, (path, body) in calls.items():
        (bridge.folder / f"{name}.json").write_text(json.dumps({"url": url + path, "body": body}))
        steps.append(f"CALL={bridge.folder / name}.json")
    job = bridge.post("/message", {"message": f"LOG={bridge.folder}/pide.log TOOL={3 if restart else 0.1} " + " ".join(steps), "workspace_path": str(bridge.workspace)})
    if restart:
        bridge.until((bridge.folder / "pide.log").exists, what="arrancó")
        bridge.stop()
        bridge.start()
    said = bridge.finished(job["job_id"])["response"]
    assert said.split(" · ")[1:] == ["respuesta 403"] * 4 + ["respuesta 202"]
    assert any(a["status"] == "waiting" for a in bridge.job(asked["job_id"])["activities"])
    bridge.post(f"/jobs/{asked['job_id']}/interactions/req-1", {"action": "allow"})  # El toque de Bruno sigue andando.
    assert "permiso: allow" in bridge.finished(asked["job_id"])["response"]
