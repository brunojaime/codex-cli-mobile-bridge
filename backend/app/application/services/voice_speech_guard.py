"""Que al rol no le llegue silencio, ruido ni frases inventadas.

Whisper, con audio que es sólo silencio o ruido (motor, ambiente), inventa
frases típicas de subtítulos: «Gracias.», «¡Suscríbete al canal!», «Subtítulos
realizados por la comunidad de Amara.org». En la llamada con el auto eso le
llegaba al rol como si Bruno lo hubiera dicho.

Dos filtros, sólo para turnos hablados (lo escrito a mano pasa siempre):

1. Antes de transcribir, un detector de voz humana (Silero VAD, el mismo modelo
   que trae faster-whisper, en CPU, unos milisegundos) mira si en el audio hay
   voz. Si no hay, no se transcribe ni se manda nada.
2. Después de transcribir, si el texto es sólo una de esas frases, se descarta.

En ambos casos se levanta :class:`NoSpeechError` (``ValueError`` con el texto
``no_speech``): las rutas responden 422 ``{"detail": "no_speech"}`` y la app
muestra «No escuché nada» y sigue escuchando, sin turno para el rol.
"""
from __future__ import annotations

import logging
import re
import unicodedata
import wave
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
MIN_SPEECH_MS = 200

# Mantener igual que la app (frontend voice_activity.dart, noiseTranscripts).
NOISE_TRANSCRIPTS = frozenset(
    {
        "gracias",
        "muchas gracias",
        "gracias gracias",
        "gracias por ver",
        "gracias por ver el video",
        "gracias por mirar",
        "gracias por su atencion",
        "suscribete",
        "suscribete al canal",
        "suscribanse",
        "suscribete y dale like",
        "no olvides suscribirte",
        "dale like y suscribete",
        "subtitulos realizados por la comunidad de amara org",
        "subtitulos por la comunidad de amara org",
        "subtitulado por la comunidad de amara org",
        "amara org",
        "musica",
        "musica de fondo",
        "aplausos",
        "risas",
        "silencio",
        "chau",
        "adios",
        "hasta la proxima",
        "nos vemos",
        "nos vemos en el proximo video",
        "thank you",
        "thanks for watching",
        "thank you for watching",
        "you",
        "bye",
        "music",
        "amen",
        "mm",
        "mmm",
        "eh",
        "ah",
        "oh",
        "um",
        "uh",
    }
)


class NoSpeechError(ValueError):
    """El audio era silencio/ruido: no se manda ningún turno al rol."""

    def __init__(self, reason: str = "") -> None:
        super().__init__("no_speech")
        self.reason = reason


def normalize_transcript(text: str) -> str:
    folded = unicodedata.normalize("NFKD", (text or "").lower())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", folded)).strip()


def is_noise_transcript(text: str) -> bool:
    key = normalize_transcript(text)
    return not key or key in NOISE_TRANSCRIPTS


def check_transcript(text: str) -> str:
    """Return the transcript, or raise :class:`NoSpeechError` if it is noise."""
    if is_noise_transcript(text):
        logger.info("voice turn dropped: transcript is only noise (%r)", text[:60])
        raise NoSpeechError("transcript")
    return text


SpeechDetector = Callable[[Path], "bool | None"]


def _silero_has_speech(audio, min_speech_ms: int = MIN_SPEECH_MS) -> bool | None:
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
    except Exception:  # pragma: no cover - faster-whisper missing
        return None
    spans = get_speech_timestamps(
        audio,
        VadOptions(
            threshold=0.5,
            min_speech_duration_ms=min_speech_ms,
            min_silence_duration_ms=300,
            speech_pad_ms=0,
        ),
        sampling_rate=SAMPLE_RATE,
    )
    total = sum(span["end"] - span["start"] for span in spans)
    return total * 1000 / SAMPLE_RATE >= min_speech_ms


def pcm_has_speech(pcm: bytes) -> bool | None:
    """Human voice in PCM16 mono 16 kHz? None when it cannot be told."""
    try:
        import numpy as np

        if len(pcm) < 2:
            return False
        audio = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
        return _silero_has_speech(audio)
    except Exception:
        logger.exception("speech check failed; the turn goes through")
        return None


def audio_file_has_speech(path: Path) -> bool | None:
    """Human voice in an uploaded recording (wav, m4a…)? None if unknown."""
    try:
        try:
            with wave.open(str(path)) as wav:
                if (
                    wav.getframerate() == SAMPLE_RATE
                    and wav.getnchannels() == 1
                    and wav.getsampwidth() == 2
                ):
                    return pcm_has_speech(wav.readframes(wav.getnframes()))
        except (wave.Error, EOFError):
            pass
        from faster_whisper.audio import decode_audio

        return _silero_has_speech(decode_audio(str(path), sampling_rate=SAMPLE_RATE))
    except Exception:
        logger.exception("speech check failed; the turn goes through")
        return None


def check_speech(detector: SpeechDetector | None, path: Path) -> None:
    """Raise :class:`NoSpeechError` when the detector is sure there is no voice."""
    if detector is None:
        return
    if detector(path) is False:
        logger.info("voice turn dropped: no human voice in the audio")
        raise NoSpeechError("audio")
