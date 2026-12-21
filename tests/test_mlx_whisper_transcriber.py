import sys
import types
from pathlib import Path

from backend.app.infrastructure.transcription import mlx_whisper_transcriber as mod
from backend.app.infrastructure.transcription.faster_whisper_transcriber import (
    FasterWhisperAudioTranscriber,
)


def _fake_mlx(monkeypatch, fn):
    fake = types.SimpleNamespace(transcribe=fn)
    monkeypatch.setitem(sys.modules, "mlx_whisper", fake)


def test_uses_mlx_model(monkeypatch):
    calls = []

    def transcribe(path, **kw):
        calls.append((path, kw))
        return {"text": " Hola Bruno "}

    _fake_mlx(monkeypatch, transcribe)
    t = mod.MlxWhisperAudioTranscriber(mlx_model="m/x", warm_up=False)
    assert t.transcribe(Path("/tmp/a.m4a"), language="es") == "Hola Bruno"
    assert calls[0][1]["path_or_hf_repo"] == "m/x"
    assert calls[0][1]["language"] == "es"
    assert t.status().backend == "mlx_whisper"


def test_falls_back_to_faster_whisper_on_error(monkeypatch):
    def boom(path, **kw):
        raise RuntimeError("gpu")

    _fake_mlx(monkeypatch, boom)
    monkeypatch.setattr(
        FasterWhisperAudioTranscriber, "transcribe", lambda self, p, **kw: "respaldo"
    )
    t = mod.MlxWhisperAudioTranscriber(warm_up=False)
    assert t.transcribe(Path("/tmp/a.m4a"), language="es") == "respaldo"
