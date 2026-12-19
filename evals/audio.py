"""Test calls made with free computer voices: several speakers, speeds and noise levels, at phone quality.

These are not real callers, so every score made with them is labelled "computer voices only".
"""
from __future__ import annotations

import io
import wave
from pathlib import Path

import numpy as np

from voice.speech import MODELS_DIR, RATE

from .run import Case, load

VOICES_REPO = "rhasspy/piper-voices"  # MIT licence
VOICES_REVISION = "f91ed70ea42ea6cd64ed84e69e1d005dade0b9d7"
# The held-out half never uses a voice from the tuning half. Spoken Hindi and Urdu sound the same in these phrases.
URDU = {False: ["ur/ur_PK/fasih", "hi/hi_IN/pratham"],
        True: ["ur/ur_PK/aegis_female", "hi/hi_IN/rohan", "hi/hi_IN/priyamvada"]}
ENGLISH = {False: ["en/en_US/ryan"], True: ["en/en_GB/alba"]}
SPEEDS = (1.0, 0.85, 1.2)
NOISE = (None, 20, 10)  # decibels below the voice: none, a quiet room, a noisy street


def wav(samples: np.ndarray, rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes((samples.clip(-1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


def resample(samples: np.ndarray, old: int, new: int, top: float | None = None) -> np.ndarray:
    """Through the spectrum, optionally dropping everything above `top` Hz."""
    length = int(len(samples) * new / old)
    spectrum = np.fft.rfft(samples)
    if top:
        spectrum[int(top * len(samples) / old):] = 0
    fitted = np.zeros(length // 2 + 1, dtype=complex)
    keep = min(len(fitted), len(spectrum))
    fitted[:keep] = spectrum[:keep]
    return (np.fft.irfft(fitted, length) * length / len(samples)).astype(np.float32)


def phone_call(samples: np.ndarray, rate: int, noise: int | None, seed: int) -> bytes:
    """8 kHz, nothing above 3.4 kHz, half a second of room before and after, and background rumble."""
    quiet = np.zeros(rate // 2, dtype=np.float32)
    samples = np.concatenate([quiet, samples / max(np.abs(samples).max(), 1e-6) * 0.6, quiet])
    if noise is not None:
        rng = np.random.default_rng(seed)
        spectrum = np.fft.rfft(rng.standard_normal(len(samples)))
        spectrum[1:] /= np.sqrt(np.arange(1, len(spectrum)))  # like traffic or a fan: mostly low sounds
        rumble = np.fft.irfft(spectrum, len(samples))
        loudness = np.sqrt((samples[rate // 2:-rate // 2] ** 2).mean())
        samples = samples + rumble / rumble.std() * loudness * 10 ** (-noise / 20)
    return wav(resample(samples, rate, 8000, top=3400), 8000)


def make(cases: list[Case]) -> list[bytes]:
    from huggingface_hub import snapshot_download
    from piper import PiperVoice, SynthesisConfig
    folder = Path(snapshot_download(VOICES_REPO, revision=VOICES_REVISION, cache_dir=MODELS_DIR, allow_patterns=[
        f"{v}/medium/*.onnx*" for group in (*URDU.values(), *ENGLISH.values()) for v in group]))
    loaded: dict[str, PiperVoice] = {}
    clips = []
    for i, case in enumerate(cases):
        kind, _, text = case.fields
        names = (ENGLISH if "english" in kind else URDU)[case.held_out]
        name = names[i // 2 % len(names)]
        if name not in loaded:
            loaded[name] = PiperVoice.load(next((folder / name).glob("medium/*.onnx")))
            if "english" not in kind:
                loaded[name].config.espeak_voice = "ur"  # the Hindi voices read Urdu letters too
        voice = loaded[name]
        settings = SynthesisConfig(length_scale=1 / SPEEDS[i // 2 % 3], noise_scale=0.5, noise_w_scale=0.6)
        sound = np.concatenate([c.audio_float_array for c in voice.synthesize(text, settings)])
        clips.append(phone_call(sound, voice.config.sample_rate, NOISE[i // 6 % 3], seed=i))
    return clips


def spoken_cases() -> list[tuple[Case, bytes]]:
    """Every phrase with its recording. Kept next to the models, so all engines hear the same thing."""
    cases = load("speech")
    file = Path(MODELS_DIR) / "spoken-cases.npz"
    key = np.frombuffer(repr(cases).encode(), np.uint8)
    if file.exists():
        with np.load(file) as saved:
            if np.array_equal(saved["key"], key):
                return [(c, saved[f"c{i}"].tobytes()) for i, c in enumerate(cases)]
    clips = make(cases)
    np.savez(file, key=key, **{f"c{i}": np.frombuffer(c, np.uint8) for i, c in enumerate(clips)})
    return list(zip(cases, clips))


def decode(clip: bytes) -> np.ndarray:
    from faster_whisper import decode_audio
    return decode_audio(io.BytesIO(clip), sampling_rate=RATE)
