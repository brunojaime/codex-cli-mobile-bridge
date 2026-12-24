from __future__ import annotations

import logging
import threading
from pathlib import Path

from backend.app.infrastructure.transcription.base import (
    AudioTranscriberStatus,
    AudioTranscriptionError,
    TranscribedText,
)
from backend.app.infrastructure.transcription.faster_whisper_transcriber import (
    FasterWhisperAudioTranscriber,
)

logger = logging.getLogger(__name__)


class MlxWhisperAudioTranscriber(FasterWhisperAudioTranscriber):
    """Whisper on the Apple Silicon GPU (MLX).

    large-v3-turbo transcribes a short voice turn in ~0.35 s on the Mac, three
    times faster than faster-whisper small on CPU and more accurate. If MLX is
    missing or fails, falls back to faster-whisper so voice never breaks.
    """

    def __init__(
        self,
        *,
        mlx_model: str = "mlx-community/whisper-large-v3-turbo",
        model: str = "small",
        device: str = "auto",
        compute_type: str = "int8",
        warm_up: bool = True,
    ) -> None:
        super().__init__(model=model, device=device, compute_type=compute_type)
        self._mlx_model = mlx_model
        self._lock = threading.Lock()
        if warm_up and self._mlx_available():
            threading.Thread(target=self._warm_up, name="mlx-whisper-warmup", daemon=True).start()

    @staticmethod
    def _mlx_available() -> bool:
        try:
            import mlx_whisper  # noqa: F401
        except Exception:
            return False
        return True

    def _warm_up(self) -> None:
        try:
            import numpy as np
            import mlx_whisper

            with self._lock:
                mlx_whisper.transcribe(
                    np.zeros(16000, dtype=np.float32),
                    path_or_hf_repo=self._mlx_model,
                    language="es",
                )
        except Exception as exc:  # pragma: no cover - best effort
            logger.warning("mlx-whisper warm-up failed: %s", exc)

    def status(self) -> AudioTranscriberStatus:
        if not self._mlx_available():
            fallback = super().status()
            return AudioTranscriberStatus(
                backend="mlx_whisper",
                ready=fallback.ready,
                detail=f"mlx-whisper not installed; using {fallback.detail}",
            )
        return AudioTranscriberStatus(
            backend="mlx_whisper",
            ready=True,
            detail=f"Local MLX Whisper model: {self._mlx_model}",
        )

    def transcribe(
        self,
        audio_path: Path,
        *,
        filename: str | None = None,
        content_type: str | None = None,
        language: str | None = None,
    ) -> str:
        if not self._mlx_available():
            return super().transcribe(
                audio_path, filename=filename, content_type=content_type, language=language
            )
        try:
            import mlx_whisper

            # MLX shares one GPU stream: serialize concurrent turns.
            with self._lock:
                result = mlx_whisper.transcribe(
                    str(audio_path),
                    path_or_hf_repo=self._mlx_model,
                    language=language,
                    condition_on_previous_text=False,
                )
        except Exception as exc:
            logger.warning("mlx-whisper failed, falling back to faster-whisper: %s", exc)
            return super().transcribe(
                audio_path, filename=filename, content_type=content_type, language=language
            )
        transcript = str(result.get("text") or "").strip()
        if not transcript:
            raise AudioTranscriptionError("Local MLX Whisper returned an empty transcript.")
        return _with_confidence(transcript, result.get("segments") or [])


def _with_confidence(transcript: str, segments: list[dict]) -> str:
    """The best window decides: one bad stretch does not spoil a long turn."""
    try:
        return TranscribedText(
            transcript,
            avg_logprob=max(float(segment["avg_logprob"]) for segment in segments),
            temperature=min(float(segment["temperature"]) for segment in segments),
        )
    except (KeyError, TypeError, ValueError):
        return transcript
