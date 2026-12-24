"""«A veces no me escucha»: registro de descartes, frases cortas reales y continuación."""
from __future__ import annotations

import json
import wave
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.application.services import voice_speech_guard as guard
from backend.app.application.services.voice_mode_service import VoiceModeService
from backend.app.application.services.voice_speech_guard import (
    NoSpeechError,
    SpeechReport,
    analyze_pcm,
    check_speech,
    check_transcript,
)
from backend.app.application.services.voice_stream_service import VoiceStreamService
from backend.app.infrastructure.config.settings import Settings
from backend.app.main import create_app
from tests.test_voice_mode import _FakeMessageService

FIXTURES = Path(__file__).resolve().parent.parent / "frontend/mobile_app/test/fixtures/voice_vad"


def _pcm(name: str) -> bytes:
    with wave.open(str(FIXTURES / f"{name}.wav")) as wav:
        return wav.readframes(wav.getnframes())


@pytest.fixture()
def drop_log(tmp_path: Path):
    previous = guard.drop_log_path()
    path = tmp_path / "logs" / "voice-drops.jsonl"
    guard.configure_drop_log(path)
    yield path
    guard.configure_drop_log(previous)


def _entries(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_metrics_of_voice_and_noise() -> None:
    voice = analyze_pcm(_pcm("speech_engine"))
    noise = analyze_pcm(_pcm("engine"))
    assert voice.has_speech is True and voice.speech_ms > 2000
    assert noise.has_speech is False and noise.speech_ms == 0
    assert noise.duration_ms == 6000 and noise.level_db > -60


@pytest.mark.parametrize("text", ["Gracias.", "Chau", "Nos vemos"])
def test_short_real_phrases_with_clear_voice_pass(text: str) -> None:
    report = SpeechReport(has_speech=True, speech_ms=600)
    assert check_transcript(text, report=report) == text


@pytest.mark.parametrize("text", ["Gracias.", "¡Suscríbete al canal!", "Mm"])
def test_made_up_phrases_without_voice_are_dropped_and_logged(text: str, drop_log: Path) -> None:
    with pytest.raises(NoSpeechError):
        check_transcript(text, report=SpeechReport(has_speech=True, speech_ms=220), route="stream")
    entry = _entries(drop_log)[-1]
    assert entry["reason"] == "transcript_noise" and entry["route"] == "stream"
    # Sólo métricas: nunca el texto ni el audio.
    assert text not in json.dumps(entry) and "Gracias" not in json.dumps(entry)


def test_subtitle_inventions_drop_even_with_voice() -> None:
    with pytest.raises(NoSpeechError):
        check_transcript("Suscríbete al canal", report=SpeechReport(True, speech_ms=1500))


def test_no_voice_is_logged_with_metrics(drop_log: Path) -> None:
    with pytest.raises(NoSpeechError):
        check_speech(analyze_pcm, _pcm("ambient"), route="stream", client_voiced_ms=120)
    entry = _entries(drop_log)[-1]
    assert entry["reason"] == "no_voice" and entry["dropped"] is True
    assert entry["duration_ms"] == 6000 and entry["speech_ms"] == 0
    assert entry["client_voiced_ms"] == 120 and "level_db" in entry


def test_phone_heard_clear_voice_so_it_is_transcribed(drop_log: Path) -> None:
    calls: list = []
    service = VoiceStreamService(
        transcribe=lambda path, **_: calls.append(path) or "Lo último que te pedí",
        run_in_background=lambda fn: fn(),
        speech_detector=lambda pcm: SpeechReport(has_speech=False, speech_ms=120),
    )
    sid = service.open()
    text = service.finish(sid, b"\x01\x00" * 16000, client_voiced_ms=900)
    assert text == "Lo último que te pedí" and calls
    entries = _entries(drop_log)
    assert [e["reason"] for e in entries] == ["audio_disagree_kept", "brief_kept"]
    assert not any(e["dropped"] for e in entries)


def test_phone_heard_clear_voice_but_whisper_made_it_up(drop_log: Path) -> None:
    service = VoiceStreamService(
        transcribe=lambda path, **_: "Gracias.",
        run_in_background=lambda fn: fn(),
        speech_detector=lambda pcm: SpeechReport(has_speech=False, speech_ms=0),
    )
    sid = service.open()
    with pytest.raises(NoSpeechError):
        service.finish(sid, b"\x01\x00" * 16000, client_voiced_ms=900)


class _CancellableMessages(_FakeMessageService):
    def __init__(self) -> None:
        super().__init__()
        self.cancelled: list[str] = []

    def cancel_job(self, job_id: str):
        self.cancelled.append(job_id)


def _voice(tmp_path: Path, messages) -> VoiceModeService:
    return VoiceModeService(
        message_service=messages,
        transcribe=lambda path, **_: "",
        state_path=str(tmp_path / "voice.json"),
        now=lambda: datetime(2026, 12, 21, tzinfo=timezone.utc),
    )


def test_a_cut_turn_and_its_continuation_go_as_one(tmp_path: Path) -> None:
    messages = _CancellableMessages()
    service = _voice(tmp_path, messages)
    first = service.submit_text("Lo último que", forced_role_id="ingeniera")
    second = service.submit_text(
        "quería saber es si sigue en segundo plano", continues=first.job_id
    )
    assert messages.cancelled == [first.job_id]
    assert second.replaces_job_id == first.job_id
    assert second.role.id == "ingeniera"
    assert second.transcript == "Lo último que quería saber es si sigue en segundo plano"
    assert messages.submitted[-1]["message"].endswith(
        "Lo último que quería saber es si sigue en segundo plano"
    )


def test_continuation_of_an_unknown_turn_is_a_normal_turn(tmp_path: Path) -> None:
    messages = _CancellableMessages()
    service = _voice(tmp_path, messages)
    turn = service.submit_text("Hola", continues="otro-job")
    assert turn.replaces_job_id is None and messages.cancelled == []
    assert turn.transcript == "Hola"


def test_continuation_still_goes_if_cancel_fails(tmp_path: Path) -> None:
    class Stubborn(_FakeMessageService):
        def cancel_job(self, job_id):
            raise RuntimeError("cannot cancel")

    service = _voice(tmp_path, Stubborn())
    first = service.submit_text("Prefiero que sea un ícono de", forced_role_id="ingeniera")
    second = service.submit_text("micrófono", continues=first.job_id)
    assert second.transcript == "Prefiero que sea un ícono de micrófono"


def test_drops_endpoint_and_continuation_over_the_api(tmp_path: Path, drop_log: Path) -> None:
    from tests.test_voice_mode import _client

    client = _client(tmp_path)
    response = client.post(
        "/voice/drops",
        json={"reason": "lost_network", "recorded_ms": 2300, "voiced_ms": 1400,
              "level_db": -31.5, "app_build": 213, "mode": "call"},
    )
    assert response.status_code == 204
    entry = _entries(drop_log)[-1]
    assert entry["source"] == "phone" and entry["reason"] == "lost_network"
    assert entry["voiced_ms"] == 1400 and entry["app_build"] == 213
    bad = client.post("/voice/drops", json={"reason": "x" * 80})
    assert bad.status_code == 422

    first = client.post("/voice/turn/text", json={"text": "Tesorero, lo último que"})
    assert first.status_code == 202, first.text
    job = first.json()["job_id"]
    second = client.post(
        "/voice/turn/text", json={"text": "te quería decir", "continues": job}
    )
    assert second.status_code == 202
    body = second.json()
    assert body["replaces_job_id"] == job
    assert body["transcript"] == "Tesorero, lo último que te quería decir"
    assert body["role_id"] == "tesorero"
