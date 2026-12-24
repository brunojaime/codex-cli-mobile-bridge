"""Audio de Bruno en vivo: el teléfono manda el PCM mientras habla.

El teléfono abre una sesión al detectar voz y sube fragmentos PCM16 mono de
16 kHz a medida que graba (cada ~1 s). El Bridge transcribe en segundo plano lo
acumulado y devuelve el texto parcial para mostrarlo en pantalla. Al terminar de
hablar el teléfono manda sólo el último pedacito: el audio ya está en el Bridge,
así que el turno sale sin esperar la subida del archivo entero.

El texto parcial sólo se muestra; el agente recibe la transcripción final del
audio completo (mandarle frases a medias lo haría actuar sobre un pedido
incompleto).
"""
from __future__ import annotations

import logging
import tempfile
import threading
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from uuid import uuid4

from backend.app.application.services.voice_speech_guard import (
    BROKEN_CHARACTER,
    check_speech,
    check_transcript,
    doubled_pcm,
    is_noise_transcript,
)

SAMPLE_RATE = 16_000
BYTES_PER_SECOND = SAMPLE_RATE * 2  # PCM16 mono
PARTIAL_EVERY_SECONDS = 0.8
STREAM_TTL_SECONDS = 180.0
MAX_STREAMS = 8
MAX_STREAM_SECONDS = 120

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class _Stream:
    id: str
    language: str | None
    created: float = field(default_factory=time.monotonic)
    touched: float = field(default_factory=time.monotonic)
    audio: bytearray = field(default_factory=bytearray)
    partial: str | None = None
    partial_bytes: int = 0
    partial_running: bool = False
    closed: bool = False


def write_wav(path: Path, pcm: bytes) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm)


class VoiceStreamService:
    def __init__(
        self,
        *,
        transcribe: Callable[..., str],
        language: str | None = "es",
        run_in_background: Callable[[Callable[[], None]], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        speech_detector: Callable[[bytes], object] | None = None,
    ) -> None:
        self._transcribe = transcribe
        self._speech_detector = speech_detector
        self._language = language
        self._background = run_in_background or _start_daemon
        self._clock = clock
        self._streams: dict[str, _Stream] = {}
        self._lock = threading.Lock()

    def open(self) -> str:
        with self._lock:
            self._expire()
            if len(self._streams) >= MAX_STREAMS:
                oldest = min(self._streams.values(), key=lambda s: s.touched)
                self._streams.pop(oldest.id, None)
            stream = _Stream(id=uuid4().hex, language=self._language)
            stream.created = stream.touched = self._clock()
            self._streams[stream.id] = stream
            return stream.id

    def append(self, stream_id: str, pcm: bytes) -> dict:
        start_partial = False
        with self._lock:
            stream = self._get(stream_id)
            self._add(stream, pcm)
            new_audio = len(stream.audio) - stream.partial_bytes
            if (
                not stream.partial_running
                and new_audio >= PARTIAL_EVERY_SECONDS * BYTES_PER_SECOND
            ):
                stream.partial_running = True
                start_partial = True
            view = {
                "partial": stream.partial,
                "seconds": round(len(stream.audio) / BYTES_PER_SECOND, 2),
            }
        if start_partial:
            self._background(lambda: self._run_partial(stream))
        return view

    def finish(
        self, stream_id: str, pcm: bytes, *, client_voiced_ms: int | None = None
    ) -> str:
        """Close the stream and return the transcript of the whole utterance."""
        with self._lock:
            stream = self._get(stream_id)
            self._add(stream, pcm)
            stream.closed = True
            self._streams.pop(stream_id, None)
            audio = bytes(stream.audio)
        if not audio:
            raise ValueError("Empty voice stream.")
        report = check_speech(
            self._speech_detector, audio,
            client_voiced_ms=client_voiced_ms, route="stream",
        )
        return check_transcript(
            self._transcribe_pcm(audio), report=report, route="stream",
            listen_twice=lambda: self._transcribe_pcm(doubled_pcm(audio)),
        )

    def cancel(self, stream_id: str) -> None:
        with self._lock:
            stream = self._streams.pop(stream_id, None)
            if stream is not None:
                stream.closed = True

    # -- internals ------------------------------------------------------------
    def _get(self, stream_id: str) -> _Stream:
        stream = self._streams.get(stream_id)
        if stream is None or stream.closed:
            raise KeyError(stream_id)
        stream.touched = self._clock()
        return stream

    @staticmethod
    def _add(stream: _Stream, pcm: bytes) -> None:
        if len(pcm) % 2:
            pcm = pcm[:-1]
        if len(stream.audio) + len(pcm) > MAX_STREAM_SECONDS * BYTES_PER_SECOND:
            raise ValueError("Voice stream too long.")
        stream.audio.extend(pcm)

    def _expire(self) -> None:
        now = self._clock()
        for stream_id, stream in list(self._streams.items()):
            if now - stream.touched > STREAM_TTL_SECONDS:
                stream.closed = True
                self._streams.pop(stream_id, None)

    def _run_partial(self, stream: _Stream) -> None:
        try:
            with self._lock:
                if stream.closed:
                    return
                audio = bytes(stream.audio)
            try:
                text = self._transcribe_pcm(audio)
            except Exception as exc:  # partials are best effort
                logger.info("partial transcription failed: %s", type(exc).__name__)
                text = None
            with self._lock:
                if text and not is_noise_transcript(text):
                    stream.partial = text.replace(BROKEN_CHARACTER, "").strip()
                stream.partial_bytes = len(audio)
        finally:
            stream.partial_running = False

    def _transcribe_pcm(self, pcm: bytes) -> str:
        with tempfile.TemporaryDirectory(prefix="voice-stream-") as tmp:
            path = Path(tmp) / "voice-turn.wav"
            write_wav(path, pcm)
            return self._transcribe(
                path,
                filename="voice-turn.wav",
                content_type="audio/wav",
                language=self._language,
            )


def _start_daemon(target: Callable[[], None]) -> None:
    threading.Thread(target=target, name="voice-stream-partial", daemon=True).start()
