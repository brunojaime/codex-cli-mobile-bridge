"""Genera los audios de prueba del detector de voz (16 kHz, PCM16 mono).

Voz: síntesis de macOS (`say`, voces es_MX). Ruido de motor y ambiente:
sintetizados con semilla fija. Los WAV quedan en test/fixtures/voice_vad/ y se
versionan (en Linux no hay `say`). Uso: python3 tool/make_vad_fixtures.py
"""
from __future__ import annotations

import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

SR = 16_000
OUT = Path(__file__).resolve().parent.parent / "test" / "fixtures" / "voice_vad"
RNG = np.random.default_rng(20261220)


def db_to_amp(db: float) -> float:
    return 10 ** (db / 20)


def rms_db(x: np.ndarray) -> float:
    return 20 * np.log10(np.sqrt(np.mean(x**2)) + 1e-12)


def normalize(x: np.ndarray, target_db: float) -> np.ndarray:
    return x * db_to_amp(target_db - rms_db(x))


def say(text: str, voice: str) -> np.ndarray:
    with tempfile.TemporaryDirectory() as tmp:
        aiff = Path(tmp) / "s.aiff"
        wav = Path(tmp) / "s.wav"
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True)
        subprocess.run(
            ["afconvert", "-f", "WAVE", "-d", f"LEI16@{SR}", "-c", "1", str(aiff), str(wav)],
            check=True,
        )
        with wave.open(str(wav)) as w:
            data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    x = data.astype(np.float64) / 32768
    # Trim the synthesizer's leading/trailing silence.
    idx = np.nonzero(np.abs(x) > 0.01)[0]
    return x[idx[0] : idx[-1] + 1]


def lowpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1 / SR)
    spec[freqs > cutoff] = 0
    return np.fft.irfft(spec, len(x))


def engine(seconds: float) -> np.ndarray:
    """Idling/cruising engine: firing harmonics with wobble + road rumble."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    rpm_hz = 28 + 3 * np.sin(2 * np.pi * 0.3 * t)  # ~1700 rpm, 4 cylinders
    phase = 2 * np.pi * np.cumsum(rpm_hz) / SR
    tone = sum((0.9 / k) * np.sin(k * phase + k) for k in range(1, 14))
    tone *= 1 + 0.25 * np.sin(2 * np.pi * 7 * t)
    brown = np.cumsum(RNG.standard_normal(n))
    brown = lowpass(brown - np.mean(brown), 400)
    brown /= np.max(np.abs(brown)) + 1e-9
    hiss = lowpass(RNG.standard_normal(n), 3000) * 0.15
    return normalize(tone / np.max(np.abs(tone)) + 0.8 * brown + hiss, -24)


def ambient(seconds: float) -> np.ndarray:
    """Room/street ambience: pink noise, a fan hum and a few clicks."""
    n = int(seconds * SR)
    white = np.fft.rfft(RNG.standard_normal(n))
    freqs = np.fft.rfftfreq(n, 1 / SR)
    freqs[0] = 1
    pink = np.fft.irfft(white / np.sqrt(freqs), n)
    t = np.arange(n) / SR
    hum = 0.3 * np.sin(2 * np.pi * 120 * t) + 0.15 * np.sin(2 * np.pi * 240 * t)
    x = pink / np.max(np.abs(pink)) + hum
    for start in RNG.integers(0, n - 400, size=6):
        x[start : start + 400] += RNG.standard_normal(400) * np.exp(-np.arange(400) / 60) * 2
    return normalize(x, -30)


def silence(seconds: float) -> np.ndarray:
    return RNG.standard_normal(int(seconds * SR)) * db_to_amp(-75)


def mix(*parts: np.ndarray) -> np.ndarray:
    return np.concatenate(parts)


def write(name: str, x: np.ndarray) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(np.round(x * 32767), -32768, 32767).astype("<i2")
    with wave.open(str(OUT / name), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(f"{name}: {len(x) / SR:.2f} s, {rms_db(x):.1f} dBFS rms")


def main() -> None:
    speech_a = normalize(say("Che, fijate si quedó publicada la versión nueva de la app.", "Eddy (Español (México))"), -20)
    speech_b = normalize(say("Mandale el presupuesto a Mariano y avisame cuando lo vea.", "Paulina (Español (México))"), -20)

    write("silence.wav", silence(4))
    write("engine.wav", engine(6))
    write("ambient.wav", ambient(6))

    # Speech over noise: the noise keeps going after Bruno stops talking.
    for name, noise_fn, speech in (
        ("speech_engine.wav", engine, speech_a),
        ("speech_ambient.wav", ambient, speech_b),
    ):
        lead, tail = 1.0, 3.0
        bed = noise_fn(lead + len(speech) / SR + tail)
        x = bed.copy()
        start = int(lead * SR)
        x[start : start + len(speech)] += speech
        write(name, x)
        (OUT / (name.replace(".wav", ".json"))).write_text(
            '{"speech_start": %.3f, "speech_end": %.3f}\n'
            % (lead, lead + len(speech) / SR)
        )

    lead, tail = 0.8, 2.5
    x = mix(silence(lead), speech_a, silence(tail))
    write("speech_silence.wav", x)
    (OUT / "speech_silence.json").write_text(
        '{"speech_start": %.3f, "speech_end": %.3f}\n' % (lead, lead + len(speech_a) / SR)
    )


if __name__ == "__main__":
    main()
