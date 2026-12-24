"""Un agente que ya contestó y espera tareas de fondo sigue recibiendo los mensajes del chat, sin que se corte lo de fondo."""
import base64
import json
import shlex
import subprocess
import sys
import time

import pytest

from tests.bridge_process import ROOT, BridgeProcess
from tests.test_agent_executor import activity, bridge, chat, codex, heard, left_over, script, stop_all  # noqa: F401

PIXEL = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
LONG = 9999  # Una tarea que no termina nunca.


def waiting(bridge, seconds, steps="TOOL=0.1", **extra) -> dict:
    """Un chat cuyo agente ya contestó y sigue vivo por su tarea de fondo."""
    job = bridge.say(script(bridge, f"{steps} BG={seconds}"), **extra)
    bridge.until(lambda: "herramienta lista" in (bridge.job(job["job_id"])["response"] or ""), what="la primera respuesta")
    return job


def steer(bridge, job_id, text) -> dict:
    return bridge.post(f"/jobs/{job_id}/steer", {"message": text})


def queue(bridge, session_id, text) -> str:
    """Un mensaje que no se suma al turno en curso: va a la cola del chat."""
    return bridge.say(text, session_id=session_id)["job_id"]


def image(bridge, session_id, text) -> str:
    photo = bridge.folder / "foto.png"
    photo.write_bytes(PIXEL)
    done = subprocess.run(["curl", "-sf", f"http://127.0.0.1:{bridge.port}/message/image", "-F", f"image=@{photo};type=image/png",
                           "--form-string", f"message={text}", "--form-string", f"session_id={session_id}"], capture_output=True, text=True, check=True)
    return json.loads(done.stdout)["job_id"]


def started_once(bridge):
    assert heard(bridge).count("START") == 1


def test_a_message_enters_while_the_agent_waits_for_the_background(bridge):
    bridge.start()
    job = waiting(bridge, 4)
    assert steer(bridge, job["job_id"], "sumá el resumen")["steered"]
    bridge.until(lambda: "extra: sumá el resumen" in bridge.job(job["job_id"])["response"], 3, "la respuesta, sin esperar lo de fondo")
    assert "FONDO TERMINADO" not in heard(bridge)
    done = bridge.finished(job["job_id"])
    assert done["status"] == "completed", done["error"]
    assert done["response"].split("\n\n") == ["herramienta lista", "extra: sumá el resumen", "terminó lo de fondo"]
    started_once(bridge)
    bridge.until(lambda: "END" in heard(bridge) and not left_over(bridge), what="que cierre")


def test_two_in_a_row_from_the_queue_get_their_own_answers(bridge):
    bridge.start()
    job = waiting(bridge, 5)
    one, two = queue(bridge, job["session_id"], "primero DEMORA=0.5"), queue(bridge, job["session_id"], "segundo")
    assert bridge.finished(one, 4)["response"] == "extra: primero DEMORA=0.5"
    assert bridge.finished(two, 4)["response"] == "extra: segundo"
    assert "FONDO TERMINADO" not in heard(bridge) and bridge.job(job["job_id"])["status"] == "running"
    assert bridge.finished(job["job_id"])["response"] == "herramienta lista\n\nterminó lo de fondo"
    said = [(m["role"], m["content"], m["status"]) for m in chat(bridge, job["session_id"])]
    assert [c for r, c, _ in said if r == "user"][1:] == ["primero DEMORA=0.5", "segundo"] and {s for *_, s in said} == {"completed"}
    assert heard(bridge).count("primero DEMORA") == 1 and heard(bridge).count("segundo") == 1
    started_once(bridge)


def test_what_was_already_queued_enters_when_the_agent_answers(bridge):
    bridge.start()
    job = bridge.say(script(bridge, f"TOOL=2 BG={LONG}"))
    later = queue(bridge, job["session_id"], "mientras trabajaba")
    assert bridge.job(later)["status"] == "pending"
    assert bridge.finished(later, 8)["response"] == "extra: mientras trabajaba"
    started_once(bridge)


def test_an_image_enters_too(bridge):
    bridge.start()
    job = waiting(bridge, LONG)
    assert bridge.finished(image(bridge, job["session_id"], "mirá esto"), 5)["response"] == "extra: mirá esto (+1 imagen)"
    started_once(bridge)


def test_a_resumed_chat_listens_from_the_start(bridge):
    """Al retomar un chat con tareas viejas, Claude da primero un resultado vacío: no era la respuesta."""
    bridge.start()
    job = bridge.say(script(bridge, "HUERFANA TOOL=3"))
    bridge.until(lambda: activity(bridge.job(job["job_id"]), "tool"), what="la herramienta")
    assert steer(bridge, job["job_id"], "sumá esto")["steered"]
    done = bridge.finished(job["job_id"])
    assert done["status"] == "completed" and done["response"] == "herramienta lista\n\nextra: sumá esto"


def test_just_when_it_closes_nothing_is_lost_nor_repeated(bridge):
    """Mensajes seguidos mientras termina lo de fondo y se cierra la entrada: cada uno se contesta una sola vez."""
    bridge.start()
    job = waiting(bridge, 1.5)
    sent = []
    for n in range(24):
        sent.append(queue(bridge, job["session_id"], script(bridge, f"STREAM=0 numero{n}.")))
        time.sleep(.08)
    answers = [bridge.finished(id, 60) for id in sent]
    assert {a["status"] for a in answers} == {"completed"}, [a["error"] for a in answers]
    assert bridge.finished(job["job_id"])["status"] == "completed"
    taken = [line for line in heard(bridge).splitlines() if '"type": "user"' in line]
    assert [sum(f"numero{n}." in line for line in taken) for n in range(24)] == [1] * 24
    inside = sum("extra: " in a["response"] for a in answers)
    assert 0 < inside < 24, inside  # Se probaron los dos lados del cierre.


@pytest.mark.parametrize("moment", ["contestando", "esperando", "contestado"])
def test_restart_in_the_middle(bridge, moment):
    bridge.start()
    job = waiting(bridge, 18)  # Dos reinicios con la máquina cargada tardan varios segundos.
    guest = queue(bridge, job["session_id"], "con reinicio DEMORA=3")
    if moment == "contestado":
        bridge.finished(guest)
    elif moment == "contestando":
        bridge.until(lambda: bridge.job(guest)["status"] == "running", what="que lo tome")
    for _ in range(2):
        bridge.stop()
        bridge.start()
    assert bridge.finished(guest)["response"] == "extra: con reinicio DEMORA=3"
    late = queue(bridge, job["session_id"], "después")
    assert bridge.finished(late, 5)["response"] == "extra: después"
    done = bridge.finished(job["job_id"])
    assert done["response"] == "herramienta lista\n\nterminó lo de fondo", done["error"]
    assert heard(bridge).count("con reinicio") == 1 and heard(bridge).count("FONDO TERMINADO") == 1
    started_once(bridge)
    contents = [m["content"] for m in chat(bridge, job["session_id"])]
    assert contents.count("extra: con reinicio DEMORA=3") == 1
    bridge.until(lambda: not left_over(bridge), what="limpieza")


def test_the_bridge_died_before_ringing(bridge):
    """El mensaje quedó escrito pero nadie le avisó al agente: el Bridge que vuelve lo hace, sin esperar al cierre."""
    bridge.start()
    job = waiting(bridge, 12)
    bridge.stop()
    data = {"type": "user", "uuid": "sin-timbre", "message": {"role": "user", "content": [{"type": "text", "text": "no me oyó"}]}}
    with (bridge.folder / "datos/agentes" / job["job_id"] / "entrada").open("a") as entrada:
        entrada.write(json.dumps({"id": "sin-timbre", "op": "write", "data": json.dumps(data) + "\n", "meta": {"kind": "steer", "text": "no me oyó", "display": "no me oyó"}}) + "\n")
    bridge.start()
    bridge.until(lambda: "extra: no me oyó" in (bridge.job(job["job_id"])["response"] or ""), 5, "la respuesta")
    assert "FONDO TERMINADO" not in heard(bridge)


def test_answered_while_the_bridge_was_down(bridge):
    bridge.start()
    job = waiting(bridge, 3)
    guest = queue(bridge, job["session_id"], "sin Bridge DEMORA=1")
    bridge.until(lambda: "sin Bridge" in heard(bridge), what="la entrega")
    bridge.stop()
    time.sleep(4)
    bridge.start()
    assert bridge.finished(guest)["response"] == "extra: sin Bridge DEMORA=1"
    assert bridge.finished(job["job_id"])["response"] == "herramienta lista\n\nterminó lo de fondo"
    started_once(bridge)


def test_a_background_task_that_never_ends_has_a_limit(tmp_path):
    bridge = BridgeProcess(tmp_path, CLAUDE_BACKGROUND_LISTEN_HOURS=str(3 / 3600))
    bridge.start()
    try:
        job = waiting(bridge, LONG)
        for text in ("uno", "dos"):  # Cada respuesta vuelve a contar desde cero.
            time.sleep(1.8)
            assert bridge.finished(queue(bridge, job["session_id"], text), 2)["response"] == f"extra: {text}"
        assert "CERRADA" not in heard(bridge)
        bridge.until(lambda: "CERRADA" in heard(bridge), 6, "el límite")
        assert bridge.job(job["job_id"])["status"] == "running" and "END" not in heard(bridge)  # No corta lo de fondo.
        pending = queue(bridge, job["session_id"], script(bridge, "STREAM=1"))
        time.sleep(1)
        assert bridge.job(pending)["status"] == "pending"
        bridge.post(f"/jobs/{job['job_id']}/cancel")
        assert bridge.finished(pending)["response"] == "parte0"
    finally:
        stop_all(bridge)


def test_stopping_the_message_does_not_stop_the_background(bridge):
    bridge.start()
    job = waiting(bridge, 5)
    guest = queue(bridge, job["session_id"], "me arrepentí DEMORA=60")
    bridge.until(lambda: bridge.job(guest)["status"] == "running", what="que lo tome")
    assert bridge.post(f"/jobs/{guest}/cancel")["status"] == "cancelled"
    assert bridge.finished(queue(bridge, job["session_id"], "mejor esto"), 4)["response"] == "extra: mejor esto"
    assert bridge.finished(job["job_id"])["response"] == "herramienta lista\n\nterminó lo de fondo"
    assert bridge.job(guest)["status"] == "cancelled"
    started_once(bridge)


def test_stopping_the_agent_stops_everything_and_the_queue_goes_on(bridge):
    bridge.start()
    job = waiting(bridge, LONG)
    guest = queue(bridge, job["session_id"], "a medias DEMORA=60")
    bridge.until(lambda: bridge.job(guest)["status"] == "running", what="que lo tome")
    behind = queue(bridge, job["session_id"], script(bridge, "STREAM=1"))
    assert bridge.post(f"/jobs/{job['job_id']}/cancel")["status"] == "cancelled"
    assert bridge.finished(guest)["status"] == "cancelled"
    assert bridge.finished(behind)["response"] == "parte0"
    assert "FONDO TERMINADO" not in heard(bridge)


def test_the_process_dies_and_nothing_is_left_hanging(bridge):
    bridge.start()
    job = waiting(bridge, LONG)
    guest = queue(bridge, job["session_id"], "a medias DEMORA=60")
    bridge.until(lambda: bridge.job(guest)["status"] == "running", what="que lo tome")
    behind = queue(bridge, job["session_id"], script(bridge, "STREAM=1"))
    line = next(l for l in (bridge.data / "agentes" / job["job_id"] / "diario").read_text().splitlines() if l.startswith("p "))
    subprocess.run(["kill", "-9", str(json.loads(line.split(" ", 2)[2])["pid"])], check=True)
    done = bridge.finished(guest)
    assert done["status"] == "failed" and "before finishing" in done["error"]
    assert bridge.finished(behind)["response"] == "parte0"


def test_a_message_with_other_limits_keeps_its_place_in_the_queue(bridge):
    """Otros permisos, otro modelo o el freno de correcciones: nunca entra en un agente con otras reglas."""
    bridge.start()
    job = waiting(bridge, 3)
    other = bridge.say(script(bridge, "STREAM=1"), session_id=job["session_id"], codex_options={"config_overrides": ['web_search="disabled"']})["job_id"]
    time.sleep(1.5)
    assert bridge.job(other)["status"] == "pending"
    assert bridge.finished(other)["response"] == "parte0" and heard(bridge).count("START") == 2


def test_without_the_executor_it_works_the_same(tmp_path):
    bridge = BridgeProcess(tmp_path, AGENT_EXECUTOR="false")
    bridge.start()
    try:
        job = waiting(bridge, 4)
        assert bridge.finished(image(bridge, job["session_id"], "foto"), 3)["response"] == "extra: foto (+1 imagen)"
        assert steer(bridge, job["job_id"], "y esto")["steered"]
        assert bridge.finished(job["job_id"])["response"] == "herramienta lista\n\nextra: y esto\n\nterminó lo de fondo"
        started_once(bridge)
    finally:
        stop_all(bridge)


def test_codex_keeps_its_queue(tmp_path):
    bridge = codex(tmp_path, SCRIPTED_CODEX_STEPS="10")
    bridge.start()
    try:
        first = bridge.say("hola")
        second = queue(bridge, first["session_id"], "chau")
        assert bridge.finished(first["job_id"])["status"] == bridge.finished(second)["status"] == "completed"
        assert heard(bridge).split().count("turn/start") == 2
    finally:
        bridge.stop()


def test_the_brake_is_part_of_what_must_match(tmp_path):
    from backend.app.domain.entities.codex_options import CodexRunOptions
    from backend.app.infrastructure.execution.claude_runner import _build_request, _same_command
    from backend.app.infrastructure.execution.local_provider import LocalExecutionProvider

    provider = LocalExecutionProvider(command="x", claude_command="claude")

    def command(native_id=None, **options):
        return _build_request(provider, "hola", image_paths=None, native_id=native_id, model="claude:opus",
                              codex_options=CodexRunOptions(**options), workdir=str(tmp_path))[0]

    assert _same_command(command(native_id="claude:abc"), command())
    assert not _same_command(command(guarded=True), command())


def test_the_owner_does_not_end_an_agent_with_background_tasks(monkeypatch, tmp_path):
    """Con el Bridge caído más de un minuto y medio, un agente que esperaba lo de fondo se cortaba como si hubiera terminado."""
    from backend.app.infrastructure.execution.detached import Spool

    host = tmp_path / "agent_host.py"
    source = (ROOT / "backend/app/infrastructure/execution/agent_host.py").read_text()
    host.write_text(source.replace("IDLE_CLOSE = 30.0", "IDLE_CLOSE = 1.0").replace("IDLE_KILL = 90.0", "IDLE_KILL = 2.0").replace("TICK = 2.0", "TICK = 0.2"))
    monkeypatch.setattr("backend.app.infrastructure.execution.detached.HOST", host)
    said = ("import json,sys,time\ndef e(**k): print(json.dumps(k), flush=True)\n"
            "e(type='system', subtype='background_tasks_changed', tasks=[{'task_id': 'a'}]); e(type='result', result='ya')\n"
            "time.sleep(5); e(type='system', subtype='background_tasks_changed', tasks=[]); e(type='result', result='fin')\n"
            "sys.stdin.read()")
    spool = Spool(tmp_path / "agentes")
    spool.create("trabajo", {})
    process = spool.launch("trabajo", [sys.executable, "-c", said], cwd=None)
    spool.close()  # El Bridge se fue.
    assert '"fin"' in "".join(process.stdout) and process.wait(20) == 0


def test_an_older_claude_that_does_not_report_tasks_closes_as_always(tmp_path):
    from tests.test_enter_steering import start_claude, wait_done
    from backend.app.infrastructure.execution.local_provider import LocalExecutionProvider

    provider = LocalExecutionProvider(command="x", claude_command=f"{shlex.quote(sys.executable)} {shlex.quote(str(ROOT / 'tests/fixtures/fake_claude_steer.py'))}")
    job = start_claude(provider, "LATE", tmp_path)
    provider.steer_job(job, "sumá")
    assert wait_done(provider, job).response == "primera respuesta\n\ncontinuación: sumá"
    assert not provider._inviters and not provider._claude_steerers and not provider._aboard


# -- segunda revisión --------------------------------------------------------------------------------------------------


def test_a_task_of_claude_itself_does_not_keep_it_alive(bridge):
    """Las tareas «ambient» son del propio Claude y no terminan: esperarlas dejaba un proceso vivo todo el día."""
    bridge.start()
    job = bridge.say(script(bridge, "AMBIENTE"))
    done = bridge.finished(job["job_id"], 10)
    assert done["status"] == "completed" and done["response"] == "con tarea propia"
    bridge.until(lambda: "END" in heard(bridge) and not left_over(bridge), what="que cierre")


def test_the_owner_ignores_tasks_of_claude_itself(tmp_path):
    from backend.app.infrastructure.execution.agent_host import Host

    host = Host.__new__(Host)
    for task, waits in (({"task_id": "a", "ambient": True}, False), ({"task_id": "b"}, True)):
        assert host.take_tasks(json.dumps({"subtype": "background_tasks_changed", "tasks": [task]}).encode())
        assert host.waiting is waits


def test_a_message_that_could_not_be_written_waits_and_the_agent_still_ends(bridge):
    """Sin lugar en el disco no se podía entregar, y el Claude quedaba abierto para siempre con la cola detrás."""
    bridge.start()
    job = waiting(bridge, 3)
    path = bridge.data / "agentes" / job["job_id"] / "entrada"
    path.chmod(0o400)
    guest = queue(bridge, job["session_id"], script(bridge, "STREAM=1"))
    time.sleep(1)
    path.chmod(0o600)
    assert bridge.finished(job["job_id"], 12)["response"] == "herramienta lista\n\nterminó lo de fondo"
    assert bridge.finished(guest)["response"] == "parte0"


def test_one_stopped_before_claude_took_it_stops_even_across_a_restart(bridge):
    bridge.start()
    job = waiting(bridge, LONG)
    guest = queue(bridge, job["session_id"], "no lo hagas TOMA=5 DEMORA=60")
    bridge.until(lambda: "no lo hagas" in heard(bridge), what="la entrega")
    assert bridge.post(f"/jobs/{guest}/cancel")["status"] == "cancelled"
    bridge.stop()
    bridge.start()
    assert bridge.finished(queue(bridge, job["session_id"], "esto sí"), 12)["response"] == "extra: esto sí"
    assert bridge.job(guest)["status"] == "cancelled"
    started_once(bridge)


class Direct:
    """Sólo el proveedor, para acortar los plazos y mirar adentro."""

    def __init__(self, tmp_path) -> None:
        from backend.app.infrastructure.execution.local_provider import LocalExecutionProvider

        self.log, self.cwd = tmp_path / "agente.log", str(tmp_path)
        self.provider = LocalExecutionProvider(
            command="x", claude_command=f"{shlex.quote(sys.executable)} {shlex.quote(str(ROOT / 'tests/fixtures/scripted_claude.py'))}")

    def say(self, text) -> str:
        job = self.provider.execute(text, serial_key="chat", model="claude:opus", workdir=self.cwd)
        self.provider.job_saved(job)
        return job

    def until(self, check, seconds=8.0):
        end = time.monotonic() + seconds
        while not (value := check()):
            assert time.monotonic() < end, self.log.read_text()
            time.sleep(.02)
        return value

    def waiting(self, seconds=LONG) -> str:
        job = self.say(f"LOG={self.log} TOOL=0.1 BG={seconds}")
        self.until(lambda: "herramienta lista" in (self.provider.get_result(job) or ""))
        return job

    def running(self, job) -> str:
        self.until(lambda: job in self.provider._aboard)
        return job

    def done(self, job, seconds=8.0):
        self.until(lambda: self.provider.get_status(job).is_terminal, seconds)
        return self.provider.get_snapshot(job)


@pytest.fixture
def direct(monkeypatch, tmp_path):
    monkeypatch.setattr("backend.app.infrastructure.execution.local_provider._message_with_mobile_file_context", lambda message: message)
    made = Direct(tmp_path)
    yield made
    for job in list(made.provider._states):
        made.provider.cancel_job(job)


def test_a_question_can_be_answered_hours_later(direct, monkeypatch):
    """Un pedido de permiso deja a Claude callado: a la media hora se le cerraba la entrada y ya no se podía contestar."""
    monkeypatch.setattr("backend.app.infrastructure.execution.claude_runner.SILENCE_SECONDS", .5)
    direct.waiting()
    guest = direct.running(direct.say("PIDE"))
    direct.until(lambda: direct.provider._interactions.get(guest))
    time.sleep(2)
    assert direct.provider.respond_interaction(guest, "req-2", {"action": "allow"})
    assert direct.done(guest).response == "extra: permiso allow"


def test_a_late_stop_does_not_hit_the_next_message(direct):
    direct.waiting()
    first = direct.running(direct.say("uno DEMORA=0.5"))
    stop = direct.provider._aboard[first][1]
    assert direct.done(first).response == "extra: uno DEMORA=0.5"
    second = direct.running(direct.say("dos DEMORA=1"))
    stop()
    assert direct.done(second).response == "extra: dos DEMORA=1"


def test_what_was_added_to_a_stopped_message_is_answered(direct):
    job = direct.waiting()
    guest = direct.running(direct.say("uno DEMORA=30"))
    assert direct.provider.steer_job(job, "mejor esto")
    assert direct.provider.cancel_job(guest)
    direct.until(lambda: "extra: mejor esto" in direct.provider.get_result(job))


def test_an_answer_already_given_is_kept_if_claude_dies(direct):
    job = direct.waiting()
    guest = direct.running(direct.say("uno DEMORA=0.6"))
    assert direct.provider.steer_job(guest, "dos DEMORA=30")
    time.sleep(1.5)  # Ya contestó «uno» y está con «dos».
    direct.provider._processes[job].kill()
    done = direct.done(guest)
    assert done.status.value == "completed" and done.response.startswith("extra: uno")


@pytest.mark.parametrize("wait", ["DEMORA=60", "PIDE"], ids=["trabajando", "pidiendo-permiso"])
def test_stopping_a_message_does_not_kill_the_subagents(bridge, wait):
    """Una interrupción corta también a los subagentes de fondo (visto con Claude real): se le pide que lo deje."""
    bridge.start()
    job = bridge.say(script(bridge, "SUBAGENTE TOOL=0.1 BG=6"))
    bridge.until(lambda: "herramienta lista" in (bridge.job(job["job_id"])["response"] or ""), what="la primera respuesta")
    guest = queue(bridge, job["session_id"], f"me arrepentí {wait}")
    bridge.until(lambda: bridge.job(guest)["status"] == "running", what="que lo tome")
    time.sleep(.3)
    assert bridge.post(f"/jobs/{guest}/cancel")["status"] == "cancelled"
    assert bridge.finished(queue(bridge, job["session_id"], "mejor esto"), 4)["response"] == "extra: mejor esto"
    assert bridge.finished(job["job_id"])["response"] == "herramienta lista\n\nterminó lo de fondo"
    assert "FONDO CORTADO" not in heard(bridge) and bridge.job(guest)["status"] == "cancelled"
