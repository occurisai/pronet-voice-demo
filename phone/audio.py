"""Phone audio: 8 kHz, 16-bit, one channel, in 20 ms frames, as Asterisk's AudioSocket sends it."""
from __future__ import annotations

import io
import wave
from collections import deque
from dataclasses import dataclass, field

import numpy as np

RATE = 8000
FRAME_MS = 20
FRAME_BYTES = RATE * FRAME_MS // 1000 * 2  # 320


def level(frame: bytes) -> float:
    """How loud a frame is (root mean square, on the 16-bit scale)."""
    samples = np.frombuffer(frame, dtype="<i2").astype(np.float32)
    return float(np.sqrt(np.mean(samples ** 2))) if samples.size else 0.0


def to_wav(pcm: bytes, rate: int = RATE) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm)
    return out.getvalue()


def _low_pass(samples: np.ndarray, cutoff: float, taps: int = 63) -> np.ndarray:
    """A windowed-sinc filter, so nothing above the new rate's limit folds back as noise."""
    n = np.arange(taps) - (taps - 1) / 2
    kernel = np.sinc(2 * cutoff * n) * np.hamming(taps)
    return np.convolve(samples, kernel / kernel.sum(), mode="same")


def wav_to_phone(wav_bytes: bytes) -> bytes:
    """Any 16-bit mono WAV, such as the agent's voice, as 8 kHz phone audio."""
    with wave.open(io.BytesIO(wav_bytes)) as f:
        rate, width, channels = f.getframerate(), f.getsampwidth(), f.getnchannels()
        raw = f.readframes(f.getnframes())
    if width != 2:
        raise ValueError("only 16-bit audio")
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32)
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if rate != RATE:
        if rate > RATE:
            samples = _low_pass(samples, RATE / 2 / rate)
        times = np.arange(0, len(samples) / rate, 1 / RATE)
        samples = np.interp(times, np.arange(len(samples)) / rate, samples)
    return np.clip(samples, -32768, 32767).astype("<i2").tobytes()


def frames(pcm: bytes) -> list[bytes]:
    """20 ms frames, the last one padded with silence."""
    pcm += b"\0" * (-len(pcm) % FRAME_BYTES)
    return [pcm[i:i + FRAME_BYTES] for i in range(0, len(pcm), FRAME_BYTES)]


@dataclass
class Endpointer:
    """Finds where the caller starts and stops talking, by loudness against the line's own background noise."""
    silence_ms: int = 700  # this much quiet ends what they said
    min_speech_ms: int = 250  # shorter sounds, such as a click or a cough, are ignored
    max_speech_ms: int = 15000
    min_level: float = 500  # never treat anything quieter than this as speech
    lead_ms: int = 200  # keep this much from before the start, so the first sound isn't cut
    steady_ms: int = 2000  # a sound this long that hardly changes is a hum, not a voice
    _noise: float = 0.0
    _speech: list[bytes] = field(default_factory=list)
    _levels: list[float] = field(default_factory=list)
    _lead: deque = field(default_factory=deque)
    _loud_ms: int = 0
    _quiet_ms: int = 0
    talking: bool = False  # the caller is talking right now
    talked_ms: int = 0  # how long the current speech has lasted, for barge-in

    def threshold(self) -> float:
        return max(self.min_level, self._noise * 3)

    def feed(self, frame: bytes) -> bytes | None:
        """The whole utterance as PCM when the caller stops talking, otherwise None."""
        loud = level(frame) >= self.threshold()
        if not self.talking:
            if not loud:  # the background, learnt slowly
                self._noise = level(frame) if not self._noise else 0.95 * self._noise + 0.05 * level(frame)
            self._lead.append(frame)
            while len(self._lead) > self.lead_ms // FRAME_MS:
                self._lead.popleft()
            self._loud_ms = self._loud_ms + FRAME_MS if loud else 0
            if self._loud_ms >= min(self.min_speech_ms, FRAME_MS * 3):
                self.talking, self._speech, self._quiet_ms = True, list(self._lead), 0
                self.talked_ms = self._loud_ms
            return None
        self._speech.append(frame)
        self._levels.append(level(frame))
        self.talked_ms += FRAME_MS
        if self.talked_ms >= self.steady_ms:
            recent = np.array(self._levels[-self.steady_ms // FRAME_MS:])
            if recent.std() < 0.25 * recent.mean():  # a voice rises and falls with every syllable; a hum doesn't
                self._noise = float(recent.mean())
                self.reset()
                return None
        self._quiet_ms = 0 if loud else self._quiet_ms + FRAME_MS
        if self._quiet_ms >= self.silence_ms or self.talked_ms >= self.max_speech_ms:
            said = b"".join(self._speech)
            heard_ms = self.talked_ms - self._quiet_ms
            self.reset()
            return said if heard_ms >= self.min_speech_ms else None
        return None

    def reset(self) -> None:
        self.talking, self._speech, self._levels, self._loud_ms, self._quiet_ms, self.talked_ms = False, [], [], 0, 0, 0
        self._lead.clear()
