"""Silencio, ruido de motor/ambiente y frases inventadas no llegan al rol."""
from __future__ import annotations

import wave
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.application.services.voice_mode_service import VoiceModeService
from backend.app.application.services.voice_speech_guard import (
    NoSpeechError,
    audio_file_has_speech,
    is_noise_transcript,
    pcm_has_speech,
)
from backend.app.application.services.voice_stream_service import VoiceStreamService
from backend.app.infrastructure.config.settings import Settings
from backend.app.main import create_app

FIXTURES = Path(__file__).resolve().parent.parent / "frontend/mobile_app/test/fixtures/voice_vad"


def _pcm(name: str) -> bytes:
    with wave.open(str(FIXTURES / f"{name}.wav")) as wav:
        return wav.readframes(wav.getnframes())


@pytest.mark.parametrize("name", ["silence", "engine", "ambient"])
def test_noise_has_no_human_voice(name: str) -> None:
    assert pcm_has_speech(_pcm(name)) is False
    assert audio_file_has_speech(FIXTURES / f"{name}.wav") is False


@pytest.mark.parametrize("name", ["speech_silence", "speech_engine", "speech_ambient"])
def test_voice_over_noise_is_heard(name: str) -> None:
    assert pcm_has_speech(_pcm(name)) is True
    assert audio_file_has_speech(FIXTURES / f"{name}.wav") is True


def test_unknown_audio_is_not_blocked(tmp_path: Path) -> None:
    junk = tmp_path / "a.m4a"
    junk.write_bytes(b"fake")
    assert audio_file_has_speech(junk) is None


@pytest.mark.parametrize(
    "text",
    [
        "Gracias.",
        "¡Gracias!",
        "gracias por ver el video",
        "¡Suscríbete al canal!",
        "Subtítulos realizados por la comunidad de Amara.org",
        "...",
        "",
        "Thank you.",
    ],
)
def test_made_up_phrases_are_noise(text: str) -> None:
    assert is_noise_transcript(text)


@pytest.mark.parametrize(
    "text", ["Gracias, ahora mandale el presupuesto a Mariano.", "Sí, mandalo", "Listo"]
)
def test_real_requests_pass(text: str) -> None:
    assert not is_noise_transcript(text)


def test_stream_with_only_engine_noise_sends_nothing() -> None:
    calls: list[Path] = []

    def transcribe(path, **_):
        calls.append(path)
        return "Gracias."

    service = VoiceStreamService(
        transcribe=transcribe,
        run_in_background=lambda fn: fn(),
        speech_detector=pcm_has_speech,
    )
    sid = service.open()
    with pytest.raises(NoSpeechError) as error:
        service.finish(sid, _pcm("engine"))
    assert str(error.value) == "no_speech"
    assert calls == [], "noise is not even transcribed"


def test_stream_drops_a_made_up_phrase_and_partials_hide_it() -> None:
    service = VoiceStreamService(
        transcribe=lambda path, **_: "¡Suscríbete al canal!",
        run_in_background=lambda fn: fn(),
        speech_detector=lambda pcm: True,
    )
    sid = service.open()
    view = service.append(sid, b"\x01\x00" * 16000)
    assert view["partial"] is None
    assert service.append(sid, b"\x01\x00" * 16000)["partial"] is None
    with pytest.raises(NoSpeechError):
        service.finish(sid, b"")


def test_stream_with_voice_returns_the_transcript() -> None:
    service = VoiceStreamService(
        transcribe=lambda path, **_: "Fijate si quedó publicada la app",
        run_in_background=lambda fn: fn(),
        speech_detector=pcm_has_speech,
    )
    sid = service.open()
    assert service.finish(sid, _pcm("speech_engine")) == "Fijate si quedó publicada la app"


class _Messages:
    def __init__(self) -> None:
        self.submitted: list = []

    def __getattr__(self, name):  # pragma: no cover - must never be reached
        raise AssertionError(f"the role was contacted ({name})")


def _voice(tmp_path: Path, transcript: str, detector) -> VoiceModeService:
    return VoiceModeService(
        message_service=_Messages(),
        transcribe=lambda path, **_: transcript,
        state_path=str(tmp_path / "voice.json"),
        now=lambda: datetime(2026, 12, 20, tzinfo=timezone.utc),
        speech_detector=detector,
    )


def test_audio_turn_without_voice_never_reaches_the_role(tmp_path: Path) -> None:
    service = _voice(tmp_path, "Gracias.", audio_file_has_speech)
    with pytest.raises(NoSpeechError):
        service.submit_audio(str(FIXTURES / "engine.wav"))


def test_audio_turn_with_a_made_up_phrase_never_reaches_the_role(tmp_path: Path) -> None:
    service = _voice(tmp_path, "Gracias.", lambda path: True)
    with pytest.raises(NoSpeechError):
        service.submit_audio(str(FIXTURES / "speech_silence.wav"))


def test_typed_thanks_still_goes(tmp_path: Path) -> None:
    # Only spoken turns are filtered: «gracias» typed by hand is a message.
    from tests.test_voice_mode import _FakeMessageService

    messages = _FakeMessageService()
    service = VoiceModeService(
        message_service=messages,
        transcribe=lambda path, **_: "",
        state_path=str(tmp_path / "voice.json"),
        now=lambda: datetime(2026, 12, 20, tzinfo=timezone.utc),
        speech_detector=lambda path: False,
    )
    turn = service.submit_text("Gracias")
    assert turn.job_id and messages.submitted


def test_stream_route_answers_no_speech(tmp_path: Path) -> None:
    from backend.app.api import routes

    settings = Settings(
        codex_command=f"python3 {Path('tests/fixtures/fake_codex.py').resolve()}",
        codex_use_exec=False,
        projects_root="..",
        chat_store_backend="memory",
        bridge_environment="dev",
        execution_timeout_seconds=10,
        poll_interval_seconds=0,
        audio_transcription_backend="disabled",
        voice_mode_state_path=str(tmp_path / "voice.json"),
        voice_mode_delegation_enabled=False,
        voice_mode_summary_model=None,
    )
    client = TestClient(create_app(settings))
    sid = client.post("/voice/stream").json()["stream_id"]
    response = client.post(f"/voice/stream/{sid}/finish", content=_pcm("ambient"))
    assert response.status_code == 422
    assert response.json()["detail"] == "no_speech"
    routes._VOICE_STREAMS.clear()
