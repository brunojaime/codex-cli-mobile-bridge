from __future__ import annotations

import asyncio
import importlib.util
import re

from backend.app.infrastructure.speech.base import (
    SpeechSynthesisError,
    SpeechSynthesisUnavailableError,
    SpeechSynthesizer,
    SpeechSynthesizerStatus,
    SynthesizedSpeech,
)

# Microsoft neural voices through the Edge "read aloud" service (edge-tts).
# Free and keyless but unofficial: Azure Speech serves the same voices
# officially if this ever stops working.
_VOICE_PATTERN = re.compile(r"^[a-z]{2,3}-[A-Z]{2}-[A-Za-z]+Neural$")
_RATE_PATTERN = re.compile(r"^[+-]\d{1,3}%$")
_MAX_TEXT_CHARS = 4_000


def is_valid_edge_voice(voice: str) -> bool:
    return bool(_VOICE_PATTERN.match(voice or ""))


def is_valid_edge_rate(rate: str) -> bool:
    return bool(_RATE_PATTERN.match(rate or ""))


class EdgeSpeechSynthesizer(SpeechSynthesizer):
    def __init__(self, *, voice: str, rate: str, timeout_seconds: int = 60) -> None:
        self._voice = voice if is_valid_edge_voice(voice) else "es-AR-TomasNeural"
        self._rate = rate if is_valid_edge_rate(rate) else "+0%"
        self._timeout_seconds = timeout_seconds

    def status(self) -> SpeechSynthesizerStatus:
        ready = importlib.util.find_spec("edge_tts") is not None
        return SpeechSynthesizerStatus(
            backend="edge",
            ready=ready,
            detail=(
                f"Microsoft neural voices via edge-tts: rate={self._rate}"
                if ready
                else "edge-tts is not installed. Run `uv pip install edge-tts`."
            ),
            voice=self._voice,
            response_format="mp3",
        )

    def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        response_format: str | None = None,
        instructions: str | None = None,
        rate: str | None = None,
    ) -> SynthesizedSpeech:
        if importlib.util.find_spec("edge_tts") is None:
            raise SpeechSynthesisUnavailableError("edge-tts is not installed.")
        cleaned = (text or "").strip()
        if not cleaned:
            raise SpeechSynthesisError("Text to synthesize is empty.")
        if len(cleaned) > _MAX_TEXT_CHARS:
            cleaned = cleaned[:_MAX_TEXT_CHARS]
        resolved_voice = voice if voice and is_valid_edge_voice(voice) else self._voice
        resolved_rate = rate if rate and is_valid_edge_rate(rate) else self._rate
        try:
            audio = asyncio.run(
                asyncio.wait_for(
                    _synthesize(cleaned, resolved_voice, resolved_rate),
                    timeout=self._timeout_seconds,
                )
            )
        except SpeechSynthesisError:
            raise
        except Exception as exc:  # network/service failures
            raise SpeechSynthesisUnavailableError(
                f"Edge speech service failed: {exc.__class__.__name__}"
            ) from exc
        if not audio:
            raise SpeechSynthesisUnavailableError("Edge speech service returned no audio.")
        return SynthesizedSpeech(
            audio_bytes=audio, content_type="audio/mpeg", response_format="mp3"
        )


async def _synthesize(text: str, voice: str, rate: str) -> bytes:
    import edge_tts

    chunks: list[bytes] = []
    communicate = edge_tts.Communicate(text, voice, rate=rate)
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            chunks.append(chunk["data"])
    return b"".join(chunks)
