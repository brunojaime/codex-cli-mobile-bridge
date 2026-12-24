from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


class AudioTranscriptionError(RuntimeError):
    pass


class AudioTranscriptionUnavailableError(AudioTranscriptionError):
    pass


@dataclass(slots=True)
class AudioTranscriberStatus:
    backend: str
    ready: bool
    detail: str | None = None


class TranscribedText(str):
    """A transcript that remembers how sure the model was of it.

    Still a plain ``str`` for every caller; string methods return plain text,
    so read the confidence before stripping. ``temperature`` 0 means the first
    try was good; 1.0 with a low ``avg_logprob`` means every try failed and the
    words are close to random.
    """

    avg_logprob: float | None
    temperature: float | None

    def __new__(
        cls,
        text: str,
        *,
        avg_logprob: float | None = None,
        temperature: float | None = None,
    ) -> "TranscribedText":
        value = super().__new__(cls, text)
        value.avg_logprob = avg_logprob
        value.temperature = temperature
        return value


class AudioTranscriber(ABC):
    @abstractmethod
    def status(self) -> AudioTranscriberStatus:
        raise NotImplementedError

    @abstractmethod
    def transcribe(
        self,
        audio_path: Path,
        *,
        filename: str | None = None,
        content_type: str | None = None,
        language: str | None = None,
    ) -> str:
        raise NotImplementedError
