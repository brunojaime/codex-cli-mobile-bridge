"""What Bruno said reaches the role once, even if the phone sends it again."""

import io
import wave
from pathlib import Path

import pytest

from tests.test_voice_team_chat import _client, _wait


def _wav() -> bytes:
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16_000)
        wav.writeframes(b"\x01\x02" * 16_000)
    return data.getvalue()


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    from backend.app.api import routes
    from backend.app.application.services import voice_mode_service, voice_stream_service

    said = "Ingeniera, revisá el informe de esta semana"
    for module in (voice_mode_service, voice_stream_service):
        monkeypatch.setattr(module, "check_speech", lambda *a, **k: None)
    monkeypatch.setattr(voice_stream_service.VoiceStreamService, "_transcribe_pcm", lambda *a: said)
    client = _client(tmp_path)
    container = client.app.dependency_overrides[routes.get_container]()
    monkeypatch.setattr(routes._voice_mode_service(container), "_transcribe", lambda *a, **k: said)
    return client


def _upload(client) -> dict:
    sent = client.post(
        "/voice/turn", data={"role_id": "ingeniera", "client_id": "equipo-1"},
        files={"audio": ("turno.wav", _wav(), "audio/wav")},
    )
    assert sent.status_code == 202, sent.text
    return sent.json()


def test_a_recording_sent_again_is_the_same_turn(client) -> None:
    first, again = _upload(client), _upload(client)
    assert again["job_id"] == first["job_id"]
    _wait(client, first["job_id"])


def test_the_file_after_a_live_turn_whose_answer_was_lost(client) -> None:
    stream = client.post("/voice/stream").json()["stream_id"]
    live = client.post(
        f"/voice/stream/{stream}/finish", content=b"\x01\x02" * 16_000,
        params={"role_id": "ingeniera", "client_id": "equipo-1"},
    )
    assert live.status_code == 202, live.text
    assert _upload(client)["job_id"] == live.json()["job_id"]
    _wait(client, live.json()["job_id"])
