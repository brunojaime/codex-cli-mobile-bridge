"""Equipo como el chat de los agentes: adjuntos, steering, barrera e historial."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.application.services.message_service import (
    AttachmentInput,
    PreparedAttachments,
)
from backend.app.application.services.voice_chat_history import bruno_words
from backend.app.application.services.voice_delegation_service import (
    DelegationService,
    is_explicit_order,
)
from backend.app.application.services.voice_mode_service import (
    RICH_READ_RULES,
    READ_RULES,
    VoiceModeService,
    spoken_text,
)
from tests.test_voice_delegation import WORKSPACES, _Message
from tests.test_voice_history import Bridge
from backend.app.infrastructure.config.settings import Settings
from backend.app.main import create_app

START = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)


class TeamBridge(Bridge):
    """Adds what the composer of the agents' chat needs."""

    def __init__(self, clock) -> None:
        super().__init__(clock)
        self.accepts = True
        self.during_steer = lambda: None

    def submit_message(self, message, *, session_id, execution_message,
                       client_submission_id=None, image_paths=None,
                       video_paths=None, cleanup_paths=None):
        job = super().submit_message(
            message, session_id=session_id, execution_message=execution_message
        )
        job.run_id = f"run-{job.id}"
        job.image_paths = list(image_paths or [])
        job.video_paths = list(video_paths or [])
        for item in self.messages[session_id][-2:]:
            item.run_id = job.run_id
        return job

    def steer_job(self, job_id, message, *, client_submission_id=None):
        self.during_steer()
        if not self.accepts:
            return None
        self.clock[0] += timedelta(seconds=5)
        self.steered.append((job_id, message))
        job = self.jobs[job_id]
        job.activities.append({"id": "st", "kind": "steer", "title": message})
        said = _Message(self._id("m"), "user", message)
        said.created_at = self.clock[0]
        said.job_id, said.run_id = None, job.run_id
        said.reason_code = "steered_into_running_turn"
        self.messages[job.session_id].append(said)
        return said

    def finish(self, session_id, content, status="completed"):
        # The reply is the pending assistant message, not the last line.
        items = self.messages[session_id]
        reply = next(m for m in items if m.role == "assistant" and m.status == "pending")
        job = self.jobs[reply.job_id]
        job.status, job.response = status, content
        reply.content, reply.status = content, status
        self.sessions[session_id].active_agent_run_id = None

    def prepare_attachments(self, attachments, *, message=None, language=None):
        names = "\n".join(f"- image: {a.filename}" for a in attachments)
        block = f"[Attached files]\n{names}"
        return PreparedAttachments(
            display_message=f"{message}\n\n{block}" if message else block,
            execution_message=f"{message or 'Please analyze'} + {len(attachments)}",
            image_paths=[a.path for a in attachments],
            video_paths=[],
            cleanup_paths=[],
        )


@pytest.fixture
def team(tmp_path: Path):
    clock = [START]
    bridge = TeamBridge(clock)
    delegation = DelegationService(
        message_service=bridge,
        state_path=str(tmp_path / "delegations.json"),
        platform_workspace="/ws/nienfos-platform",
        now=lambda: clock[0],
    )

    def service(**kwargs) -> VoiceModeService:
        return VoiceModeService(
            message_service=bridge,
            transcribe=kwargs.pop("transcribe", lambda *_, **__: ""),
            state_path=str(tmp_path / "voice.json"),
            now=lambda: clock[0],
            delegation=delegation,
        )

    return service, bridge, delegation


BRIEF = "Arreglar el cartel de pagos."
PHOTO = [AttachmentInput(path="/tmp/foto.png", filename="mandalo.png", content_type="image/png")]


# -- steering -----------------------------------------------------------------

def test_what_he_writes_while_the_role_works_joins_the_task(team) -> None:
    service, bridge, _ = team
    voice = service()
    first = voice.submit_text("revisá el SDK", forced_role_id="ingeniera", steer=True)
    assert not first.steered  # Nobody was working: a normal turn.
    second = voice.submit_text("sólo pagos", forced_role_id="ingeniera", steer=True)
    assert second.steered and second.job_id == first.job_id and second.message_id
    assert bridge.steered == [(first.job_id, "sólo pagos")]
    assert len(bridge.submitted) == 1

    bridge.finish(first.session_id, "Pagos está bien.")
    chat = voice.history(role_id="ingeniera")["ingeniera"]
    # One final answer, after everything he said in that task.
    assert [(i["from_bruno"], i["text"], i["steered"]) for i in chat] == [
        (True, "revisá el SDK", False),
        (True, "sólo pagos", True),
        (False, "Pagos está bien.", False),
    ]
    assert chat[1]["job_id"] is None and chat[1]["message_id"] == second.message_id
    third = voice.submit_text("gracias", forced_role_id="ingeniera", steer=True)
    assert not third.steered and third.job_id != first.job_id


def test_when_the_agent_cannot_take_it_it_is_the_next_turn(team) -> None:
    service, bridge, _ = team
    voice = service()
    first = voice.submit_text("revisá el SDK", forced_role_id="ingeniera")
    bridge.accepts = False
    second = voice.submit_text("sólo pagos", forced_role_id="ingeniera", steer=True)
    assert not second.steered and second.job_id != first.job_id
    assert [s["message"] for s in bridge.submitted] == ["revisá el SDK", "sólo pagos"]
    assert bridge.jobs[first.job_id].status == "running"  # Never cancelled.


def test_apps_that_do_not_ask_for_steering_keep_queueing(team) -> None:
    service, bridge, _ = team
    voice = service()
    voice.submit_text("revisá el SDK", forced_role_id="ingeniera")
    voice.submit_text("sólo pagos", forced_role_id="ingeniera")
    assert bridge.steered == [] and len(bridge.submitted) == 2


@pytest.mark.parametrize("accepts", [True, False])
def test_a_retry_is_never_sent_twice(team, accepts) -> None:
    service, bridge, _ = team
    voice = service()
    voice.submit_text("revisá el SDK", forced_role_id="ingeniera")
    bridge.accepts = accepts
    send = dict(forced_role_id="ingeniera", steer=True, client_id="c1")
    one = voice.submit_text("sólo pagos", **send)
    bridge.finish(one.session_id, "Listo.")
    again = voice.submit_text("sólo pagos", **send)
    after_restart = service().submit_text("sólo pagos", **send)
    assert one == again == after_restart
    assert len(bridge.steered) == (1 if accepts else 0)
    assert len(bridge.submitted) == (1 if accepts else 2)


def test_simultaneous_retries_wait_for_the_first(team) -> None:
    service, bridge, _ = team
    voice = service()
    voice.submit_text("revisá el SDK", forced_role_id="ingeniera")
    bridge.during_steer = lambda: time.sleep(0.05)
    jobs: list[str] = []
    threads = [
        threading.Thread(target=lambda: jobs.append(voice.submit_text(
            "sólo pagos", forced_role_id="ingeniera", steer=True, client_id="c1").job_id))
        for _ in range(4)
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(jobs) == 4 and len(set(jobs)) == 1 and len(bridge.steered) == 1


def test_naming_another_role_never_joins_this_ones_task(team) -> None:
    service, bridge, _ = team
    voice = service()
    eng = voice.submit_text("revisá el SDK", forced_role_id="ingeniera")
    other = voice.submit_text(
        "Tesorero, ¿cuánto nos deben?", forced_role_id="ingeniera", steer=True
    )
    assert other.role.id == "tesorero" and not other.steered
    assert other.session_id != eng.session_id and bridge.steered == []


def _offer(voice, bridge, delegation):
    """A finished execution of the engineer, offered to Bruno."""
    talk = voice.submit_text("dale, mandalo a ejecutar a patsa", forced_role_id="ingeniera")
    out = voice.launch_execution(role_id="ingeniera", project="nienfos-platform", brief=BRIEF)
    bridge.finish(talk.session_id, "Lo lancé.")
    bridge.finish(out["session_id"], "Hecho.\nEJECUCIÓN: TERMINADA")
    delegation.refresh()
    bridge.clock[0] += timedelta(seconds=1)
    notice = delegation.next_notice(role_id="ingeniera")
    assert notice is not None
    assert delegation.ack_notice(notice["id"])  # el teléfono ya la mostró
    return notice


@pytest.mark.parametrize("answer", ["Sí, veamos", "Ahora no"])
def test_the_answer_to_an_offer_is_not_injected(team, answer) -> None:
    service, bridge, delegation = team
    voice = service()
    _offer(voice, bridge, delegation)
    # She is working on something else (another device) when he answers.
    session = voice.roles()[3]["session_id"]
    bridge.submit_message("otra cosa", session_id=session, execution_message="otra cosa")
    turn = voice.submit_text(answer, forced_role_id="ingeniera", steer=True, own_chat=True)
    assert bridge.steered == [] and not turn.steered
    assert turn.delegation_action == (
        "briefing" if answer.startswith("Sí") else "offer_declined"
    )


def test_a_cut_phrase_never_drops_what_was_added(team) -> None:
    service, bridge, _ = team
    voice = service()
    first = voice.submit_text("quería ver", forced_role_id="ingeniera")
    voice.submit_text("sólo pagos", forced_role_id="ingeniera", steer=True)
    third = voice.submit_text("y facturas", forced_role_id="ingeniera", continues=first.job_id)
    assert third.replaces_job_id is None and third.message == "y facturas"
    assert bridge.jobs[first.job_id].status == "running"


# -- barrera de orden -----------------------------------------------------------

def test_an_order_that_joins_the_task_counts(team) -> None:
    service, bridge, _ = team
    voice = service()
    voice.submit_text("¿qué le falta a patsa?", forced_role_id="ingeniera")
    launch = dict(role_id="ingeniera", project="patsa", brief=BRIEF)
    with pytest.raises(PermissionError):
        voice.launch_execution(**launch)
    voice.submit_text("sí, mandalo", forced_role_id="ingeniera", steer=True)
    assert voice.launch_execution(**launch)["execution_id"]


@pytest.mark.parametrize("stop", ["pará", "no", "no, esperá", "dejalo", "dejalo para mañana"])
def test_a_stop_that_joins_the_task_counts(team, stop) -> None:
    service, bridge, _ = team
    voice = service()
    voice.submit_text("dale, mandalo a patsa", forced_role_id="ingeniera")
    launch = dict(role_id="ingeniera", project="patsa", brief=BRIEF)
    refused: list[bool] = []

    def launching_meanwhile() -> None:
        try:
            voice._check_order(voice.roles()[3]["session_id"], force=False)
            refused.append(False)
        except PermissionError:
            refused.append(True)

    bridge.during_steer = launching_meanwhile
    voice.submit_text(stop, forced_role_id="ingeniera", steer=True)
    assert refused == [True]  # Already while it was on its way to the agent.
    with pytest.raises(PermissionError):
        voice.launch_execution(**launch)


def test_a_stop_waiting_as_next_turn_counts_too(team) -> None:
    service, bridge, _ = team
    voice = service()
    voice.submit_text("dale, mandalo a patsa", forced_role_id="ingeniera")
    bridge.accepts = False
    voice.submit_text("pará", forced_role_id="ingeniera", steer=True)
    with pytest.raises(PermissionError):
        voice.launch_execution(role_id="ingeniera", project="patsa", brief=BRIEF)


def test_the_name_of_a_file_is_not_an_order(team) -> None:
    service, bridge, _ = team
    voice = service()
    turn = voice.submit_text("", forced_role_id="ingeniera", attachments=PHOTO)
    assert "mandalo.png" in turn.message
    with pytest.raises(PermissionError):
        voice.launch_execution(role_id="ingeniera", project="patsa", brief=BRIEF)
    voice.submit_text("mandalo con esta foto", forced_role_id="ingeniera", attachments=PHOTO)
    out = voice.launch_execution(role_id="ingeniera", project="patsa", brief=BRIEF)
    # The execution can open the photo too.
    assert "/tmp/foto.png" in bridge.submitted[-1]["exec"] and out["execution_id"]


def test_hold_words() -> None:
    assert not is_explicit_order("dejalo ahí")
    assert not is_explicit_order("corré las pruebas, pero no lances nada")
    assert not is_explicit_order("che, no lo mandes todavía")
    assert is_explicit_order("mandalo, pero no toques el login")
    assert is_explicit_order("dejalo listo y publicalo")
    assert bruno_words("hola\n\n[Attached files]\n- image: a.png\n- pdf: b.pdf") == "hola"
    assert bruno_words("[Attached files]\n- image: a.png") == ""
    assert bruno_words("texto común") == "texto común"


# -- adjuntos e historial --------------------------------------------------------

def test_attachments_keep_the_role_prompt_and_show_in_the_history(team) -> None:
    service, bridge, _ = team
    voice = service()
    voice.submit_text("hola", forced_role_id="tesorero")
    turn = voice.submit_text(
        "Tesorero, mirá esta factura", forced_role_id="ingeniera",
        attachments=PHOTO, output="read", rich=True, steer=True,
    )
    assert turn.role.id == "tesorero" and not turn.steered  # Files are a turn.
    sent = bridge.submitted[-1]
    assert RICH_READ_RULES in sent["exec"] and "Bruno dice: mirá esta factura + 1" in sent["exec"]
    assert turn.attachments[0]["download_url"] == f"/jobs/{turn.job_id}/attachments/0"
    said = voice.history(role_id="tesorero")["tesorero"][2]
    assert said["text"] == "mirá esta factura\n\n[Attached files]\n- image: mandalo.png"
    assert said["attachments"] == turn.attachments
    assert "Bruno dice" not in str(voice.history(rich=True))


def test_old_apps_still_get_plain_text_rules(team) -> None:
    service, bridge, _ = team
    service().submit_text("hola", forced_role_id="tesorero", output="read")
    assert READ_RULES in bridge.submitted[-1]["exec"]
    assert RICH_READ_RULES not in bridge.submitted[-1]["exec"]


def test_a_voice_note_with_text_and_files_is_what_he_said(team) -> None:
    service, bridge, _ = team
    voice = service(transcribe=lambda *_, **__: "mandalo a ejecutar por favor")
    turn = voice.submit_audio(
        "/tmp/nota.m4a", forced_role_id="ingeniera", text="Con esta foto",
        attachments=PHOTO, client_id="v1",
    )
    assert bruno_words(turn.message) == "Con esta foto\n\nmandalo a ejecutar por favor"
    assert voice.launch_execution(role_id="ingeniera", project="patsa", brief=BRIEF)


def test_only_the_question_still_open_has_buttons(team) -> None:
    service, bridge, _ = team
    voice = service()
    turn = voice.submit_text("revisá", forced_role_id="ingeniera", steer=True)
    job = bridge.jobs[turn.job_id]
    asked = "¿Lo mando?\n\n[[opciones: Sí, mandalo | No]]"
    job.activities.append({"id": "c1", "kind": "commentary", "title": asked})
    voice.submit_text("sí, mandalo", forced_role_id="ingeniera", steer=True)
    job.activities.append({"id": "c2", "kind": "commentary", "title": "Lo lancé."})
    bridge.finish(turn.session_id, f"{asked}\n\nLo lancé.")
    view = voice.job_view(turn.job_id, rich=True)
    assert view["options"] == []
    assert view["reply"].startswith("¿Lo mando?") and view["reply"].endswith("Lo lancé.")
    assert "[[" not in str(view) and "[[" not in str(voice.history(rich=True))
    assert voice.history(role_id="ingeniera")["ingeniera"][-1]["options"] == []


def test_the_first_answer_is_not_said_twice_after_an_addition() -> None:
    assert spoken_text(["Uno."], "Uno.\n\nDos en", "running") == "Uno.\n\nDos en"
    assert spoken_text(["Uno."], "Uno.\n\n", "running") == "Uno."
    assert spoken_text(["Miro."], "Miro. Y", "running") == "Miro.\n\nMiro. Y"
    assert spoken_text(["Uno.", "Dos."], "Uno.\n\nDos.", "completed") == "Uno.\n\nDos."


def test_activities_only_travel_when_they_change(team) -> None:
    service, bridge, _ = team
    voice = service()
    turn = voice.submit_text("revisá", forced_role_id="ingeniera")
    bridge.jobs[turn.job_id].activities.append(
        {"id": "a", "kind": "tool", "title": "Bash", "detail": "x" * 9000}
    )
    assert "activities" not in voice.job_view(turn.job_id)
    view = voice.job_view(turn.job_id, rich=True)
    assert len(view["activities"][0]["detail"]) < 1300
    again = voice.job_view(
        turn.job_id, rich=True, known_activities=view["activities_version"]
    )
    assert again["activities"] is None


# -- API ---------------------------------------------------------------------------

def _client(tmp_path: Path) -> TestClient:
    """A Bridge with its own projects: these tests write files in them."""
    root = tmp_path / "proyectos"
    for name in ("nienfos-platform", "patsa"):
        (root / name / "docs").mkdir(parents=True)
    fake = Path("tests/fixtures/fake_codex.py").resolve()
    return TestClient(create_app(Settings(
        codex_command=f"python3 {fake}",
        codex_use_exec=False,
        codex_workdir=str(root / "nienfos-platform"),
        projects_root=str(root),
        chat_store_backend="memory",
        bridge_environment="dev",
        execution_timeout_seconds=10,
        poll_interval_seconds=0,
        audio_transcription_backend="disabled",
        speech_synthesis_backend="edge",
        voice_mode_state_path=str(tmp_path / "voice.json"),
        voice_mode_delegation_state_path=str(tmp_path / "delegations.json"),
        voice_mode_summary_model=None,
    )))


def _wait(client, job_id: str) -> dict:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        body = client.get(f"/voice/jobs/{job_id}", params={"rich": True}).json()
        if body["status"] not in {"pending", "running"}:
            return body
        time.sleep(0.05)
    raise AssertionError("job did not finish")


PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    b"\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99"
    b"=\x1d\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_attachments_over_the_api(tmp_path: Path) -> None:
    client = _client(tmp_path)
    roles = client.get("/voice/roles").json()
    assert roles[0]["features"] == ["attachments", "steering", "rich", "heard"]
    data = {"text": "mirá", "role_id": "ingeniera", "output": "read", "rich": "true",
            "client_id": "x1", "steer": "true"}
    files = [("attachments", ("foto.png", PNG, "image/png")),
             ("attachments", ("notas.txt", b"el total es 42", "text/plain"))]
    sent = client.post("/voice/turn/attachments", data=data, files=files)
    assert sent.status_code == 202, sent.text
    turn = sent.json()
    again = client.post("/voice/turn/attachments", data=data, files=files).json()
    assert again["job_id"] == turn["job_id"]
    assert "- image: foto.png" in turn["message"] and "notas.txt" in turn["message"]
    done = _wait(client, turn["job_id"])
    assert done["activities"] is not None and done["session_id"] == turn["session_id"]
    chat = client.get("/voice/history", params={"role": "ingeniera", "rich": True}).json()
    said, reply = chat["roles"]["ingeniera"]
    assert [a["kind"] for a in said["attachments"]] == ["image"]
    # Still there once the turn ended and the upload was removed.
    image = client.get(said["attachments"][0]["download_url"])
    assert image.status_code == 200 and image.content == PNG
    assert reply["activities_version"]
    assert client.post("/voice/turn/attachments", data={"text": " "}).status_code == 422


def test_a_role_links_reports_of_any_project(tmp_path: Path) -> None:
    client = _client(tmp_path)
    turn = client.post("/voice/turn/text", json={"text": "hola", "role_id": "ingeniera"}).json()
    session = client.get(f"/sessions/{turn['session_id']}").json()
    other = tmp_path / "proyectos" / "patsa"
    (other / "docs" / "informe.md").write_text("| a |\n|---|\n| 1 |", encoding="utf-8")
    (other / "docs" / "otro.md").write_text("otro", encoding="utf-8")
    (other / ".env").write_text("X=1", encoding="utf-8")
    outside = tmp_path / "proyectos" / "afuera.md"
    outside.write_text("no", encoding="utf-8")
    url = f"/sessions/{turn['session_id']}/files"
    report = client.get(url, params={"path": str(other / "docs" / "informe.md")})
    assert report.status_code == 200 and "| a |" in report.json()["text"]
    nested = client.get(url, params={"path": "otro.md", "relative_to": report.json()["path"]})
    assert nested.json()["text"] == "otro"
    assert client.get(url + "/content", params={"path": report.json()["path"]}).status_code == 200
    assert client.get(url, params={"path": str(outside)}).status_code == 403
    assert client.get(url, params={"path": str(other / ".env")}).status_code == 403
    sneaky = str(other / ".." / "afuera.md")
    assert client.get(url, params={"path": sneaky}).status_code == 403
    # Every other chat still opens only its own project.
    plain = client.post(
        "/sessions", json={"title": "Común", "workspace_path": session["workspace_path"]}
    ).json()
    blocked = client.get(
        f"/sessions/{plain['id']}/files", params={"path": str(other / "docs" / "informe.md")}
    )
    assert blocked.status_code == 403
