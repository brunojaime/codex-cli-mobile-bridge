"""Micrófono abierto y nadie habla: lo que Whisper inventa no es un mensaje de Bruno.

Los números son los medidos el 24/12/2026 con la transcripción de la Mac
(large-v3-turbo) sobre ruido de fondo real y frases reales.
"""
from __future__ import annotations

import json
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.app.application.services import voice_speech_guard as guard
from backend.app.application.services.voice_mode_service import VoiceModeService
from backend.app.application.services.voice_speech_guard import (
    NoSpeechError,
    SpeechReport,
    check_transcript,
)
from backend.app.application.services.voice_stream_service import VoiceStreamService, write_wav
from backend.app.infrastructure.transcription.base import (
    AudioTranscriptionError,
    AudioTranscriptionUnavailableError,
    TranscribedText,
)
from backend.app.infrastructure.transcription.mlx_whisper_transcriber import (
    MlxWhisperAudioTranscriber,
)

NO_VOICE = SpeechReport(has_speech=False, speech_ms=0, duration_ms=3380, level_db=-59.2)


def _said(text: str, logprob: float, temperature: float = 0.0) -> TranscribedText:
    return TranscribedText(text, avg_logprob=logprob, temperature=temperature)


@pytest.fixture()
def drop_log(tmp_path: Path):
    previous = guard.drop_log_path()
    path = tmp_path / "voice-drops.jsonl"
    guard.configure_drop_log(path)
    yield path
    guard.configure_drop_log(previous)


def _finish(text: str, report: SpeechReport, voiced_ms: int = 864) -> str:
    service = VoiceStreamService(
        transcribe=lambda path, **_: text,
        run_in_background=lambda fn: fn(),
        speech_detector=lambda pcm: report,
    )
    sid = service.open()
    return service.finish(sid, b"\x01\x00" * 16000, client_voiced_ms=voiced_ms)


@pytest.mark.parametrize(
    ("text", "logprob", "temperature"),
    [
        ("Y listo.", -2.05, 1.0),
        ("Y 19", -3.28, 1.0),
        ("M url.", -4.03, 1.0),
        ("Hace que se le quince a la data.", -3.39, 1.0),
        ("Un saludo.", -0.96, 0.6),
        ("y", -1.0, 0.0),
    ],
)
def test_phrases_invented_from_noise_are_not_sent(
    text: str, logprob: float, temperature: float, drop_log: Path
) -> None:
    # El teléfono creyó oír voz (864 ms) y el Bridge no encontró nada.
    with pytest.raises(NoSpeechError):
        _finish(_said(text, logprob, temperature), NO_VOICE)
    entry = json.loads(drop_log.read_text().splitlines()[-1])
    assert entry["reason"] == "transcript_unsure" and entry["dropped"] is True
    assert entry["avg_logprob"] == logprob and text not in json.dumps(entry)


@pytest.mark.parametrize("report", [NO_VOICE, SpeechReport(True, speech_ms=900)])
def test_broken_text_is_not_sent_even_without_confidence(report: SpeechReport) -> None:
    with pytest.raises(NoSpeechError):
        _finish("\ufffd\ufffdantically", report)


def test_a_broken_letter_does_not_lose_a_long_request() -> None:
    text = "Fijate si quedó publicada la app\ufffd y avisame"
    report = SpeechReport(True, speech_ms=3000)
    assert _finish(text, report) == "Fijate si quedó publicada la app y avisame"


@pytest.mark.parametrize(
    ("text", "logprob", "speech_ms"),
    [
        ("No.", -0.33, 0),
        ("para", -0.47, 0),
        ("Bueno.", -0.79, 0),
        ("Listo.", -0.41, 384),
        ("abajo", -0.79, 576),
        ("Bien sencillo.", -0.53, 608),
        ("agrícola material", -0.98, 1276),
    ],
)
def test_short_real_phrases_still_go(
    text: str, logprob: float, speech_ms: int, drop_log: Path
) -> None:
    report = SpeechReport(has_speech=speech_ms >= 200, speech_ms=speech_ms)
    assert _finish(_said(text, logprob), report) == text
    entries = [json.loads(line) for line in drop_log.read_text().splitlines()] if (
        drop_log.exists()
    ) else []
    kept = [e for e in entries if e["reason"] == "brief_kept"]
    assert len(kept) == (1 if speech_ms < 600 else 0)


def test_a_doubtful_phrase_passes_when_the_bridge_heard_a_voice() -> None:
    # «Ahí quedó.», dicha de verdad, se entendió al segundo intento.
    voice = SpeechReport(True, speech_ms=551)
    assert check_transcript(_said("Ahí queda.", -0.74, 0.6), report=voice) == "Ahí queda."


def test_with_clear_voice_only_a_total_failure_is_dropped() -> None:
    voice = SpeechReport(True, speech_ms=1500)
    assert check_transcript(_said("Mandalo a dev", -1.3, 0.4), report=voice)
    with pytest.raises(NoSpeechError):
        check_transcript(_said("Victorias en ese Tree", -6.94, 1.0), report=voice)


def test_guard_switched_off_keeps_short_phrases() -> None:
    assert check_transcript(_said("Dale", -0.95), report=None) == "Dale"


def test_invented_text_is_not_shown_while_listening() -> None:
    for text in ("\ufffd\ufffdantically", _said("Y 19", -3.28, 1.0)):
        service = VoiceStreamService(
            transcribe=lambda path, _text=text, **_: _text,
            run_in_background=lambda fn: fn(),
        )
        sid = service.open()
        service.append(sid, b"\x01\x00" * 16000)
        assert service.append(sid, b"")["partial"] is None


def test_a_voice_note_with_an_invented_phrase_never_reaches_the_role(tmp_path: Path) -> None:
    class Messages:
        def __getattr__(self, name):  # pragma: no cover - must never be reached
            raise AssertionError(f"the role was contacted ({name})")

    note = tmp_path / "nota.wav"
    note.write_bytes(b"x")
    service = VoiceModeService(
        message_service=Messages(),
        transcribe=lambda path, **_: _said("Y listo.", -2.05, 1.0),
        state_path=str(tmp_path / "voice.json"),
        speech_detector=lambda path: NO_VOICE,
    )
    with pytest.raises(NoSpeechError):
        service.submit_audio(str(note), client_voiced_ms=864)


def _mlx(monkeypatch, result: dict) -> str:
    fake = SimpleNamespace(transcribe=lambda *_a, **_k: result)
    monkeypatch.setitem(sys.modules, "mlx_whisper", fake)
    return MlxWhisperAudioTranscriber(warm_up=False).transcribe(Path("a.wav"), language="es")


def test_the_mac_transcriber_says_how_sure_it_is(monkeypatch) -> None:
    text = _mlx(monkeypatch, {
        "text": " Y listo.",
        "segments": [
            {"avg_logprob": -2.05, "temperature": 1.0},
            {"avg_logprob": -0.4, "temperature": 0.0},
        ],
    })
    assert text == "Y listo."
    assert (text.avg_logprob, text.temperature) == (-0.4, 0.0)


@pytest.mark.parametrize("segments", [None, [], [{"text": "Hola"}]])
def test_a_transcript_without_confidence_still_works(monkeypatch, segments) -> None:
    text = _mlx(monkeypatch, {"text": "Hola", "segments": segments})
    assert text == "Hola" and type(text) is str


# -- «Gracias.» que nadie dijo, aunque el Bridge crea oír una voz --------------------
MURMUR = SpeechReport(True, speech_ms=512, duration_ms=1900, level_db=-34.0)


def _stream_twice(first: str, again, report: SpeechReport = MURMUR) -> tuple[str, list[int]]:
    """El segundo pedido es el mismo audio dos veces."""
    sizes: list[int] = []

    def transcribe(path, **_):
        with wave.open(str(path)) as wav:
            sizes.append(wav.getnframes())
        if len(sizes) == 1:
            return _said(first, -0.3)
        if isinstance(again, Exception):
            raise again
        return again

    service = VoiceStreamService(transcribe=transcribe, speech_detector=lambda _pcm: report)
    return service.finish(service.open(), b"\x01\x00" * 16000, client_voiced_ms=704), sizes


@pytest.mark.parametrize("again", ["Gracias.", "¿No te lo da? ¿No te lo da?", "y y", ""])
def test_a_thank_you_nobody_said_is_not_sent(again: str, drop_log: Path) -> None:
    with pytest.raises(NoSpeechError):
        _stream_twice("Gracias.", again)
    entry = json.loads(drop_log.read_text().splitlines()[-1])
    assert entry["reason"] == "phrase_invented" and entry["dropped"] is True
    assert entry["speech_ms"] == 512 and "racias" not in json.dumps(entry)


def test_a_thank_you_that_leaves_nothing_the_second_time_is_not_sent() -> None:
    with pytest.raises(NoSpeechError):
        _stream_twice("Gracias.", AudioTranscriptionError("empty transcript"))


@pytest.mark.parametrize(
    ("said", "again"),
    [
        ("Gracias.", "Gracias. Gracias."),
        ("¡Gracias!", "Gracias, gracias."),
        ("Muchas gracias.", "Muchas gracias. Muchas gracias."),
        ("Chau", "Chau, chau."),
        ("Un saludo.", "Un saludo. Un saludo."),
    ],
)
def test_a_real_thank_you_goes_once(said: str, again: str, drop_log: Path) -> None:
    text, sizes = _stream_twice(said, again)
    assert text == said
    assert sizes == [16000, 16000 * 3]  # el audio, y dos copias con 1 s de pausa
    entry = json.loads(drop_log.read_text().splitlines()[-1])
    assert entry["reason"] == "phrase_confirmed" and entry["dropped"] is False


@pytest.mark.parametrize("error", [AudioTranscriptionUnavailableError("x"), OSError("disk")])
def test_a_check_that_cannot_run_does_not_lose_the_phrase(error: Exception, drop_log: Path) -> None:
    assert _stream_twice("Gracias.", error)[0] == "Gracias."
    assert "phrase_unchecked" in drop_log.read_text()


def test_other_turns_are_transcribed_only_once() -> None:
    text, sizes = _stream_twice("Gracias, mandalo a dev.", AssertionError("no hacía falta"))
    assert text == "Gracias, mandalo a dev." and len(sizes) == 1


@pytest.mark.parametrize(("again", "sent"), [("Gracias.", False), ("Gracias. Gracias.", True)])
def test_a_voice_note_is_checked_the_same_way(tmp_path: Path, again: str, sent: bool) -> None:
    note = tmp_path / "nota.wav"
    write_wav(note, b"\x01\x00" * 16000)
    heard: list[Path] = []

    def transcribe(path, **_):
        heard.append(Path(path))
        return "Gracias." if len(heard) == 1 else again

    service = VoiceModeService(
        message_service=SimpleNamespace(),
        transcribe=transcribe,
        state_path=str(tmp_path / "voice.json"),
        speech_detector=lambda path: MURMUR,
    )
    turns: list[str] = []
    service._submit_turn = lambda text, **_: turns.append(text)
    if sent:
        service.submit_audio(str(note), client_voiced_ms=704)
    else:
        with pytest.raises(NoSpeechError):
            service.submit_audio(str(note), client_voiced_ms=704)
    assert turns == (["Gracias."] if sent else [])
    assert len(heard) == 2 and not heard[1].exists()
