from __future__ import annotations

import io
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.application.services.voice_mode_service import (
    VoiceModeService,
    spoken_text,
    detect_named_role,
    infer_role_by_topic,
)
from backend.app.infrastructure.config.settings import Settings
from backend.app.infrastructure.speech import edge_synthesizer
from backend.app.infrastructure.speech.edge_synthesizer import (
    EdgeSpeechSynthesizer,
    is_valid_edge_rate,
    is_valid_edge_voice,
)
from backend.app.main import create_app


# -- role detection ---------------------------------------------------------

def test_named_role_at_start_is_detected_and_stripped() -> None:
    role, rest = detect_named_role("Tesorero, ¿cuánto nos debe A Las Brasas?")
    assert role is not None and role.id == "tesorero"
    assert rest == "¿cuánto nos debe A Las Brasas?"


def test_named_role_tolerates_greeting_and_whisper_variants() -> None:
    role, rest = detect_named_role("Che vendedora qué respondió Sureste")
    assert role is not None and role.id == "vendedora"
    assert rest == "qué respondió Sureste"
    role, _ = detect_named_role("Ingeniero, sumá voces al SDK")
    assert role is not None and role.id == "ingeniera"
    role, _ = detect_named_role("Encargao, cómo viene Peloteo")
    assert role is not None and role.id == "encargado"


def test_role_name_later_in_sentence_does_not_route() -> None:
    role, rest = detect_named_role("Decile al cliente que el tesorero ya cobró")
    assert role is None
    assert rest == "Decile al cliente que el tesorero ya cobró"


def test_topic_inference() -> None:
    assert infer_role_by_topic("cuánto nos deben en facturas").id == "tesorero"
    assert infer_role_by_topic("nos respondieron por WhatsApp?").id == "vendedora"
    assert infer_role_by_topic("cómo viene el SDK de pagos").id == "ingeniera"
    assert infer_role_by_topic("cómo viene Peloteo") is None


# -- service ----------------------------------------------------------------

class _FakeSession:
    def __init__(self, session_id: str) -> None:
        self.id = session_id


class _FakeJob:
    def __init__(self, job_id: str) -> None:
        self.id = job_id


class _FakeMessage:
    def __init__(self, role: str, content: str) -> None:
        self.role = role
        self.content = content


class _FakeJobView:
    def __init__(self, job_id: str) -> None:
        self.id = job_id
        self.status = "running"
        self.response = None
        self.error = None
        self.latest_activity = "Claude is responding."
        self.activities = [
            {"kind": "tool", "title": "Bash"},
            {"kind": "commentary", "title": "Peloteo ya está publicado."},
            {"kind": "commentary", "title": "subagente", "parent_id": "x"},
        ]


class _FakeMessageService:
    def __init__(self) -> None:
        self.sessions: dict[str, dict] = {}
        self.submitted: list[dict] = []
        self.messages: dict[str, list[_FakeMessage]] = {}

    def list_recent_messages(self, session_id, *, limit):
        return getattr(self, "messages", {}).get(session_id, [])[-limit:]

    def list_messages(self, session_id: str):
        return self.messages.get(session_id, [])

    def get_job(self, job_id: str):
        return _FakeJobView(job_id)

    def get_session(self, session_id: str):
        return _FakeSession(session_id) if session_id in self.sessions else None

    def create_session(self, *, title: str, workspace_path: str | None = None):
        self.created = getattr(self, "created", 0) + 1
        session_id = f"s{self.created}"
        self.sessions[session_id] = {"title": title, "workspace": workspace_path}
        return _FakeSession(session_id)

    def submit_message(self, message, *, session_id, execution_message):
        self.submitted.append(
            {"message": message, "session_id": session_id, "exec": execution_message}
        )
        self.messages.setdefault(session_id, []).append(_FakeMessage("user", message))
        return _FakeJob(f"j{len(self.submitted)}")


def _service(tmp_path: Path, clock: list[datetime], **kwargs) -> tuple[VoiceModeService, _FakeMessageService]:
    messages = _FakeMessageService()
    service = VoiceModeService(
        message_service=messages,
        transcribe=lambda path, **_: "Vendedora, ¿nos respondió Sureste?",
        state_path=str(tmp_path / "voice.json"),
        now=lambda: clock[0],
        **kwargs,
    )
    return service, messages


def test_turns_reuse_one_session_per_role_and_continue_recent_role(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    service, messages = _service(
        tmp_path, clock, role_workspaces={"tesorero": "/ws/gestion"}
    )

    first = service.submit_text("Tesorero, cuánto nos deben")
    assert first.role.id == "tesorero" and first.role_source == "named"
    assert messages.sessions[first.session_id] == {
        "title": "Voz · Tesorero",
        "workspace": "/ws/gestion",
    }
    assert messages.submitted[0]["message"] == "cuánto nos deben"
    assert "Sos el Tesorero" in messages.submitted[0]["exec"]
    assert "una a tres frases" in messages.submitted[0]["exec"]

    clock[0] += timedelta(minutes=5)
    follow_up = service.submit_text("y de esos quién está atrasado")
    assert follow_up.role.id == "tesorero" and follow_up.role_source == "continued"
    assert follow_up.session_id == first.session_id

    clock[0] += timedelta(hours=1)
    later = service.submit_text("cómo viene Peloteo")
    assert later.role.id == "encargado" and later.role_source == "default"
    assert later.session_id != first.session_id

    roles = {role["id"]: role for role in service.roles()}
    assert roles["tesorero"]["session_id"] == first.session_id
    assert roles["encargado"]["default"] is True


def test_selected_role_applies_when_no_name_is_spoken(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    service, _ = _service(tmp_path, clock)
    turn = service.submit_text("cómo vamos", forced_role_id="ingeniera")
    assert turn.role.id == "ingeniera" and turn.role_source == "selected"
    named = service.submit_text("Tesorero, y la plata?", forced_role_id="ingeniera")
    assert named.role.id == "tesorero"


def test_recreates_session_when_stored_one_is_gone(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    service, messages = _service(tmp_path, clock)
    first = service.submit_text("Encargado, estado general")
    del messages.sessions[first.session_id]
    second = service.submit_text("Encargado, de nuevo")
    assert second.session_id != first.session_id


def test_audio_turn_transcribes_in_spanish(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    calls: list[dict] = []
    messages = _FakeMessageService()

    def transcribe(path, **kwargs):
        calls.append(kwargs)
        return "Vendedora, ¿nos respondió Sureste?"

    service = VoiceModeService(
        message_service=messages,
        transcribe=transcribe,
        state_path=str(tmp_path / "voice.json"),
        now=lambda: clock[0],
    )
    turn = service.submit_audio(str(tmp_path / "a.m4a"), filename="a.m4a")
    assert turn.role.id == "vendedora"
    assert calls[0]["language"] == "es"


def test_two_idle_hours_rotate_the_session_with_a_summary(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    calls: list[tuple[str, str]] = []

    def quick(system: str, prompt: str, timeout: float) -> str:
        calls.append((system, prompt))
        if "Resumís" in system:
            return "Lo último: Peloteo publicado en dev. Antes: nada."
        raise AssertionError("no acknowledgement model any more")

    service, messages = _service(tmp_path, clock, summary_model=quick)
    first = service.submit_text("Encargado, cómo viene Peloteo")
    messages.messages[first.session_id].append(
        _FakeMessage("assistant", "Peloteo está publicado en dev.")
    )
    view = service.job_view(first.job_id)
    # The phone plays its own «recibido»: no model acknowledgement.
    assert view["quick_ready"] is True and view["quick_reply"] is None
    assert calls == []

    clock[0] += timedelta(hours=1, minutes=50)
    assert service.rotate_idle_sessions() == []

    clock[0] += timedelta(minutes=15)
    assert service.rotate_idle_sessions() == ["encargado"]
    summary_prompt = [p for s, p in calls if "Resumís" in s][-1]
    assert "Peloteo está publicado en dev." in summary_prompt

    later = service.submit_text("Encargado, y ahora qué falta")
    assert later.session_id != first.session_id
    assert "Peloteo publicado en dev" in messages.submitted[-1]["exec"]
    assert messages.submitted[-1]["message"] == "y ahora qué falta"

    # Only the first turn of the new session carries the summary.
    clock[0] += timedelta(minutes=1)
    service.submit_text("Encargado, algo más")
    assert "resumen de la charla anterior" not in messages.submitted[-1]["exec"]


def test_rotation_also_happens_on_the_turn_after_a_restart(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    service, messages = _service(tmp_path, clock)
    first = service.submit_text("Tesorero, cuánto nos deben")
    clock[0] += timedelta(hours=3)
    later = service.submit_text("Tesorero, y ahora")
    assert later.session_id != first.session_id
    # Without a quick model the last exchanges are carried verbatim.
    assert "Bruno: cuánto nos deben" in messages.submitted[-1]["exec"]


def test_job_view_speaks_only_main_agent_text(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 18, 10, tzinfo=timezone.utc)]
    service, _ = _service(tmp_path, clock)
    view = service.job_view("j9")
    assert view["commentary"] == ["Peloteo ya está publicado."]
    assert view["spoken_text"] == "Peloteo ya está publicado."


def test_spoken_text_only_grows_while_the_agent_writes() -> None:
    # Partial text of the block being written, then the same block completed.
    steps = [
        ([], "Miro", "running"),
        ([], "Miro el tablero.", "running"),
        (["Miro el tablero."], "Miro el tablero.", "running"),  # tool call
        (["Miro el tablero."], "Peloteo", "running"),
        (["Miro el tablero."], "Peloteo ya está en dev.", "running"),
        (["Miro el tablero.", "Peloteo ya está en dev."], "Peloteo ya está en dev.", "completed"),
    ]
    previous = ""
    for commentary, response, status in steps:
        text = spoken_text(commentary, response, status)
        assert text.startswith(previous), (previous, text)
        previous = text
    assert previous == "Miro el tablero.\n\nPeloteo ya está en dev."
    # Codex-like providers: only the final answer.
    assert spoken_text([], "Listo.", "completed") == "Listo."
    assert spoken_text([], None, "running") == ""


# -- edge synthesizer -------------------------------------------------------

def test_edge_voice_and_rate_validation() -> None:
    assert is_valid_edge_voice("es-AR-TomasNeural")
    assert is_valid_edge_voice("es-UY-ValentinaNeural")
    assert not is_valid_edge_voice("../etc/passwd")
    assert is_valid_edge_rate("+20%") and is_valid_edge_rate("-5%")
    assert not is_valid_edge_rate("20")


def test_edge_synthesizer_uses_requested_voice_and_rate(monkeypatch) -> None:
    seen: dict = {}

    async def fake(text, voice, rate):
        seen.update(text=text, voice=voice, rate=rate)
        return b"mp3"

    monkeypatch.setattr(edge_synthesizer, "_synthesize", fake)
    synth = EdgeSpeechSynthesizer(voice="es-AR-TomasNeural", rate="+20%")
    result = synth.synthesize("Hola", voice="es-UY-MateoNeural", rate="+10%")
    assert result.audio_bytes == b"mp3" and result.content_type == "audio/mpeg"
    assert seen == {"text": "Hola", "voice": "es-UY-MateoNeural", "rate": "+10%"}
    synth.synthesize("Hola", voice="bad voice", rate="fast")
    assert seen["voice"] == "es-AR-TomasNeural" and seen["rate"] == "+20%"


# -- API --------------------------------------------------------------------

def _client(tmp_path: Path) -> TestClient:
    settings = Settings(
        codex_command=f"python3 {Path('tests/fixtures/fake_codex.py').resolve()}",
        codex_use_exec=False,
        projects_root="..",
        chat_store_backend="memory",
        bridge_environment="dev",
        execution_timeout_seconds=10,
        poll_interval_seconds=0,
        audio_transcription_backend="disabled",
        speech_synthesis_backend="edge",
        voice_mode_state_path=str(tmp_path / "voice.json"),
        voice_mode_summary_model=None,
    )
    return TestClient(create_app(settings))


def test_voice_api_roles_text_turn_and_reply(tmp_path: Path) -> None:
    client = _client(tmp_path)
    roles = client.get("/voice/roles")
    assert roles.status_code == 200
    assert [role["name"] for role in roles.json()] == [
        "Encargado", "Vendedora", "Tesorero", "Ingeniera",
    ]
    assert client.get("/capabilities").json()["features"]["voice_mode_v1"] is True

    turn = client.post("/voice/turn/text", json={"text": "Tesorero, hola"})
    assert turn.status_code == 202
    body = turn.json()
    assert body["role_id"] == "tesorero" and body["voice"] == "es-UY-MateoNeural"
    assert body["message"] == "hola"

    deadline = time.time() + 10
    status = None
    while time.time() < deadline:
        status = client.get(f"/response/{body['job_id']}").json()
        if status["status"] in {"completed", "failed"}:
            break
        time.sleep(0.1)
    assert status is not None and status["status"] == "completed"

    session = client.get(f"/sessions/{body['session_id']}").json()
    assert session["title"] == "Voz · Tesorero"

    view = client.get(f"/voice/jobs/{body['job_id']}")
    assert view.status_code == 200
    assert view.json()["status"] == "completed"
    # /voice/jobs nunca muestra la línea [[opciones: …]] (sale aparte como botones).
    from backend.app.application.services.voice_decision_options import strip_options

    assert view.json()["response"] == strip_options(status["response"])
    assert client.get("/voice/jobs/nope").status_code == 404


def test_voice_audio_turn_reports_unavailable_transcription(tmp_path: Path) -> None:
    client = _client(tmp_path)
    response = client.post(
        "/voice/turn",
        files={"audio": ("a.m4a", io.BytesIO(b"fake"), "audio/mp4")},
    )
    assert response.status_code == 503


def test_speech_endpoint_passes_voice_and_rate_to_edge(tmp_path: Path, monkeypatch) -> None:
    seen: dict = {}

    async def fake(text, voice, rate):
        seen.update(voice=voice, rate=rate)
        return b"mp3-bytes"

    monkeypatch.setattr(edge_synthesizer, "_synthesize", fake)
    client = _client(tmp_path)
    response = client.post(
        "/audio/speech",
        json={"text": "Hola", "voice": "es-AR-ElenaNeural", "rate": "+20%"},
    )
    assert response.status_code == 200
    assert response.content == b"mp3-bytes"
    assert seen == {"voice": "es-AR-ElenaNeural", "rate": "+20%"}


def test_default_role_workspaces_use_nienfos_repos(tmp_path: Path) -> None:
    from backend.app.api.routes import _voice_mode_role_workspaces

    (tmp_path / "nienfos-platform").mkdir()
    (tmp_path / "nienfos-gestion").mkdir()
    settings = Settings(projects_root=str(tmp_path))
    resolved = _voice_mode_role_workspaces(settings)
    assert resolved["tesorero"] == str(tmp_path / "nienfos-gestion")
    assert resolved["encargado"] == str(tmp_path / "nienfos-platform")
    explicit = Settings(
        projects_root=str(tmp_path),
        voice_mode_role_workspaces={"tesorero": "/x"},
    )
    assert _voice_mode_role_workspaces(explicit) == {"tesorero": "/x"}


def test_read_output_uses_screen_rules(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 19, 10, tzinfo=timezone.utc)]
    service, messages = _service(tmp_path, clock)
    service.submit_text("Tesorero, cuánto nos deben", output="read")
    assert "lee tu respuesta en pantalla" in messages.submitted[-1]["exec"]
    assert "se va a escuchar en voz alta" not in messages.submitted[-1]["exec"]
    clock[0] += timedelta(minutes=1)
    service.submit_text("y A Las Brasas")
    assert "se va a escuchar en voz alta" in messages.submitted[-1]["exec"]


def test_text_from_the_car_is_remembered_so_the_reply_returns_as_a_car_message(tmp_path: Path) -> None:
    from backend.app.application.services.voice_mode_service import car_job_role

    clock = [datetime(2026, 12, 20, 10, tzinfo=timezone.utc)]
    service, _ = _service(tmp_path, clock)
    car = service.submit_text("¿cómo va Play?", forced_role_id="ingeniera", origin="car")
    phone = service.submit_text("y lo otro", forced_role_id="ingeniera")
    state_path = str(tmp_path / "voice.json")
    assert car_job_role(state_path, car.job_id) == "ingeniera"
    assert car_job_role(state_path, phone.job_id) is None
    assert car_job_role(None, car.job_id) is None
