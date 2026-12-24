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

3. Con ruido Whisper también inventa frases sueltas que no están en ninguna lista
   («Y listo.», «Y 19», «��antically»). Se reconocen porque él mismo informa que
   no está seguro (ver :func:`_unsure`): si el Bridge no
   encontró voz tiene que estar seguro; si la encontró, sólo se descarta cuando
   falló en todos los intentos. Los
   umbrales salen de ruido y frases reales (docs/llamada-fin-de-habla.md).

4. «Gracias.» es lo que Whisper escribe hasta con silencio total, y lo informa muy
   seguro. Un murmullo que parece voz también termina así. Por eso, si el turno es
   sólo una de esas frases cortas, se vuelve a transcribir el audio repetido dos
   veces, con una pausa: si Bruno la dijo sale dos veces; si es inventada, no.

En todos los casos se levanta :class:`NoSpeechError` (``ValueError`` con el texto
``no_speech``): las rutas responden 422 ``{"detail": "no_speech"}`` y la app
muestra «No escuché nada» y sigue escuchando, sin turno para el rol.

Cada descarte queda registrado sin audio ni texto (sólo métricas: duración,
voz detectada, nivel, motivo y cantidad de palabras) en el log del Bridge y en
``.data/logs/voice-drops.jsonl``, junto con los descartes que informa el
teléfono (``POST /voice/drops``). Así se puede revisar «a veces no me escucha».

Frases cortas reales: «Gracias», «Chau», «Nos vemos» dichas con voz clara
(``AMBIGUOUS_MIN_SPEECH_MS`` de voz o más) pasan si salen también al repetir el
audio; se descartan cuando casi no hubo voz o no se repiten. Si el teléfono midió
voz clara y el Bridge no la encuentra (por ejemplo voz baja con ganancia
automática), se transcribe igual y sólo se descarta si el texto es ruido o el
transcriptor no está seguro.
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
import unicodedata
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from backend.app.infrastructure.transcription.base import (
    AudioTranscriptionError,
    AudioTranscriptionUnavailableError,
)

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
MIN_SPEECH_MS = 200
# «Gracias», «Chau»… con menos voz que ésta son inventadas; con más, se comprueban.
AMBIGUOUS_MIN_SPEECH_MS = 300
# Silencio entre las dos copias: pegadas, Whisper junta «Muchas gracias» en una.
TWICE_PAUSE_MS = 1000
# Con menos voz que esto se anotan los números aunque el turno pase.
BRIEF_SPEECH_MS = 600
# Sin voz encontrada, el transcriptor tiene que estar seguro de lo que oyó.
SURE_MIN_LOGPROB = -0.9
SURE_MAX_TEMPERATURE = 0.4
# Whisper repite con más azar cuando no le cierra: 1.0 es el último intento.
FAILED_TEMPERATURE = 1.0
FAILED_LOGPROB = -1.0
# Lo que queda cuando el modelo escribe bytes que no forman una letra.
BROKEN_CHARACTER = "\ufffd"
BROKEN_MAX_WORDS = 3
# El teléfono midió al menos esta voz humana: no se descarta sin transcribir.
CLIENT_CLEAR_VOICE_MS = 500

# Mantener igual que la app (frontend voice_activity.dart, noiseTranscripts).
# Frases que Bruno puede decir de verdad: sólo son ruido si casi no hubo voz.
AMBIGUOUS_TRANSCRIPTS = frozenset(
    {
        "gracias",
        "muchas gracias",
        "muchisimas gracias",
        "gracias gracias",
        "chau",
        "adios",
        "hasta la proxima",
        "nos vemos",
        "un saludo",
        "silencio",
        "thank you",
        "bye",
        "amen",
    }
)
# Inventos de subtítulos y muletillas: nunca son un pedido.
NOISE_TRANSCRIPTS = AMBIGUOUS_TRANSCRIPTS | frozenset(
    {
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
        "nos vemos en el proximo video",
        "thanks for watching",
        "thank you for watching",
        "you",
        "music",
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
    if not key or key in NOISE_TRANSCRIPTS or _unsure(text, None):
        return True
    return BROKEN_CHARACTER in text and len(key.split()) <= BROKEN_MAX_WORDS


def _unsure(text: str, report: "SpeechReport | None") -> bool:
    """The transcriber itself says it is guessing (noise, a murmur).

    Without its confidence (typed text, other transcribers) nothing is dropped.
    """
    logprob = getattr(text, "avg_logprob", None)
    temperature = getattr(text, "temperature", None)
    if logprob is None or temperature is None:
        return False
    if temperature >= FAILED_TEMPERATURE and logprob < FAILED_LOGPROB:
        return True
    if report is None or report.has_speech is not False:
        return False
    return logprob < SURE_MIN_LOGPROB or temperature > SURE_MAX_TEMPERATURE


def _said_twice(key: str, listen_twice: "Callable[[], str]") -> bool | None:
    """Does the phrase come out twice when the audio is played twice?

    None when it could not be checked.
    """
    try:
        again = normalize_transcript(listen_twice())
    except AudioTranscriptionUnavailableError:
        return None
    except AudioTranscriptionError:  # nothing came out: there was no phrase
        return False
    except Exception:
        logger.exception("could not listen to a short phrase again")
        return None
    return len(re.findall(rf"\b{re.escape(key)}\b", again)) >= 2


def _is_brief(report: "SpeechReport | None") -> bool:
    return (
        report is not None
        and report.has_speech is not None
        and report.speech_ms < BRIEF_SPEECH_MS
    )


def check_transcript(
    text: str,
    *,
    speech_ms: int | None = None,
    report: "SpeechReport | None" = None,
    route: str = "",
    listen_twice: Callable[[], str] | None = None,
) -> str:
    """Return the transcript, or raise :class:`NoSpeechError` if it is noise.

    A short real phrase («Gracias», «Chau») passes when the audio had clear
    voice ([speech_ms] ≥ ``AMBIGUOUS_MIN_SPEECH_MS``) and [listen_twice], the
    transcript of the same audio repeated, says it twice. A guess of the
    transcriber does not pass; pass its text as it came, with the confidence.
    """
    confidence = {
        "avg_logprob": getattr(text, "avg_logprob", None),
        "temperature": getattr(text, "temperature", None),
    }
    unsure = _unsure(text, report)
    broken = is_noise_transcript(text) and BROKEN_CHARACTER in text
    text = text.replace(BROKEN_CHARACTER, "").strip()
    if speech_ms is None and report is not None:
        speech_ms = report.speech_ms
    key = normalize_transcript(text)
    words = len(key.split())
    if unsure or broken:
        log_drop(
            "transcript_unsure" if unsure else "transcript_broken",
            route=route, report=report, words=words, **confidence,
        )
        raise NoSpeechError("transcript")
    if key and key in AMBIGUOUS_TRANSCRIPTS and (speech_ms or 0) >= AMBIGUOUS_MIN_SPEECH_MS:
        heard = _said_twice(key, listen_twice) if listen_twice is not None else None
        log_drop(
            {True: "phrase_confirmed", False: "phrase_invented"}.get(heard, "phrase_unchecked"),
            route=route, report=report, words=words, dropped=heard is False, **confidence,
        )
        if heard is False:
            raise NoSpeechError("transcript")
        return text
    if is_noise_transcript(text):
        log_drop("transcript_noise", route=route, report=report, words=words, **confidence)
        raise NoSpeechError("transcript")
    if _is_brief(report):
        # Pasó con poca voz: si resulta inventado, acá quedan sus números.
        log_drop(
            "brief_kept", route=route, report=report, words=words, dropped=False,
            **confidence,
        )
    return text


@dataclass(slots=True)
class SpeechReport:
    """What the guard measured in one recording (never the audio itself)."""

    has_speech: bool | None
    speech_ms: int = 0
    duration_ms: int = 0
    level_db: float = -160.0
    peak_db: float = -160.0

    def metrics(self) -> dict:
        return {
            "duration_ms": self.duration_ms,
            "speech_ms": self.speech_ms,
            "level_db": round(self.level_db, 1),
            "peak_db": round(self.peak_db, 1),
        }


SpeechDetector = Callable[[Path], "bool | SpeechReport | None"]


def as_report(value) -> SpeechReport:
    if isinstance(value, SpeechReport):
        return value
    return SpeechReport(has_speech=value)


def _db(value: float) -> float:
    return 20 * math.log10(value) if value > 1e-8 else -160.0


def _silero_speech_ms(audio) -> int | None:
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
    except Exception:  # pragma: no cover - faster-whisper missing
        return None
    spans = get_speech_timestamps(
        audio,
        VadOptions(
            threshold=0.5,
            min_speech_duration_ms=MIN_SPEECH_MS,
            min_silence_duration_ms=300,
            speech_pad_ms=0,
        ),
        sampling_rate=SAMPLE_RATE,
    )
    total = sum(span["end"] - span["start"] for span in spans)
    return int(total * 1000 / SAMPLE_RATE)


def _analyze(audio) -> SpeechReport:
    import numpy as np

    duration_ms = int(len(audio) * 1000 / SAMPLE_RATE)
    if len(audio) == 0:
        return SpeechReport(has_speech=False)
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    peak = float(np.max(np.abs(audio)))
    speech_ms = _silero_speech_ms(audio)
    return SpeechReport(
        has_speech=None if speech_ms is None else speech_ms >= MIN_SPEECH_MS,
        speech_ms=speech_ms or 0,
        duration_ms=duration_ms,
        level_db=_db(rms),
        peak_db=_db(peak),
    )


def analyze_pcm(pcm: bytes) -> SpeechReport:
    """Human voice in PCM16 mono 16 kHz, with its metrics."""
    try:
        import numpy as np

        if len(pcm) < 2:
            return SpeechReport(has_speech=False)
        audio = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
        return _analyze(audio)
    except Exception:
        logger.exception("speech check failed; the turn goes through")
        return SpeechReport(has_speech=None)


def doubled_pcm(pcm: bytes) -> bytes:
    """PCM16 mono 16 kHz, a pause, and the same again."""
    pcm = pcm[: len(pcm) // 2 * 2]
    return pcm + bytes(2 * SAMPLE_RATE * TWICE_PAUSE_MS // 1000) + pcm


def write_doubled_wav(source: Path, target: Path) -> None:
    """The same recording twice in a row (any format in, PCM16 16 kHz out)."""
    import numpy as np
    from faster_whisper.audio import decode_audio

    audio = decode_audio(str(source), sampling_rate=SAMPLE_RATE)
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    with wave.open(str(target), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(doubled_pcm(pcm))


def analyze_audio_file(path: Path) -> SpeechReport:
    """Human voice in an uploaded recording (wav, m4a…), with its metrics."""
    try:
        try:
            with wave.open(str(path)) as wav:
                if (
                    wav.getframerate() == SAMPLE_RATE
                    and wav.getnchannels() == 1
                    and wav.getsampwidth() == 2
                ):
                    return analyze_pcm(wav.readframes(wav.getnframes()))
        except (wave.Error, EOFError):
            pass
        from faster_whisper.audio import decode_audio

        return _analyze(decode_audio(str(path), sampling_rate=SAMPLE_RATE))
    except Exception:
        logger.exception("speech check failed; the turn goes through")
        return SpeechReport(has_speech=None)


def pcm_has_speech(pcm: bytes) -> bool | None:
    """Human voice in PCM16 mono 16 kHz? None when it cannot be told."""
    return analyze_pcm(pcm).has_speech


def audio_file_has_speech(path: Path) -> bool | None:
    """Human voice in an uploaded recording (wav, m4a…)? None if unknown."""
    return analyze_audio_file(path).has_speech


def check_speech(
    detector,
    audio,
    *,
    client_voiced_ms: int | None = None,
    route: str = "",
) -> SpeechReport | None:
    """Raise :class:`NoSpeechError` when the detector is sure there is no voice.

    If the phone measured clear human voice ([client_voiced_ms]) the audio is
    transcribed anyway: only a noise transcript drops it then.
    """
    if detector is None:
        return None
    report = as_report(detector(audio))
    if report.has_speech is False:
        if (client_voiced_ms or 0) >= CLIENT_CLEAR_VOICE_MS:
            log_drop(
                "audio_disagree_kept", route=route, report=report,
                client_voiced_ms=client_voiced_ms, dropped=False,
            )
            return report
        log_drop("no_voice", route=route, report=report, client_voiced_ms=client_voiced_ms)
        raise NoSpeechError("audio")
    return report


# -- registro de descartes (sólo métricas) -----------------------------------------
_DROP_LOG_PATH: Path | None = None
_DROP_LOCK = threading.Lock()
DROP_LOG_MAX_BYTES = 2_000_000
_ALLOWED_FIELDS = {
    "duration_ms", "speech_ms", "level_db", "peak_db", "words", "client_voiced_ms",
    "voiced_ms", "recorded_ms", "noise_floor_db", "app_build", "mode", "detail",
    "avg_logprob", "temperature",
}


def configure_drop_log(path: str | Path | None) -> None:
    """Where drops are appended as JSON lines (None: only the Bridge log)."""
    global _DROP_LOG_PATH
    _DROP_LOG_PATH = Path(path) if path else None


def drop_log_path() -> Path | None:
    return _DROP_LOG_PATH


def _clean_value(value):
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return round(float(value), 2) if isinstance(value, float) else value
    return str(value)[:40]


def log_drop(
    reason: str,
    *,
    source: str = "bridge",
    route: str = "",
    report: SpeechReport | None = None,
    dropped: bool = True,
    **fields,
) -> dict:
    """Record one discarded (or nearly discarded) utterance: metrics only."""
    entry: dict = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source": source,
        "reason": str(reason)[:40],
        "dropped": dropped,
    }
    if route:
        entry["route"] = route[:40]
    if report is not None:
        entry.update(report.metrics())
    for key, value in fields.items():
        if key in _ALLOWED_FIELDS and value is not None:
            entry[key] = _clean_value(value)
    logger.warning(
        "voice drop %s",
        " ".join(f"{key}={value}" for key, value in entry.items() if key != "at"),
    )
    path = _DROP_LOG_PATH
    if path is not None:
        try:
            with _DROP_LOCK:
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.exists() and path.stat().st_size > DROP_LOG_MAX_BYTES:
                    path.replace(path.with_suffix(".old.jsonl"))
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            logger.exception("could not write the voice drop log")
    return entry
