"""Clean a recording before its voice is copied, because the copy repeats hiss, harsh "s" sounds and clicks too."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import uniform_filter
from scipy.signal import butter, istft, sosfilt, stft

WIN, HOP = 1024, 256


def _loudness(samples: np.ndarray, size: int) -> np.ndarray:
    """In dB, for each stretch of `size` samples."""
    whole = samples[:len(samples) // size * size].reshape(-1, size)
    return 20 * np.log10(np.sqrt((whole ** 2).mean(axis=1)) + 1e-6)


def trim(samples: np.ndarray, rate: int, quiet: float = 28, margin: float = 0.12) -> np.ndarray:
    """Cut the silence, breath and clicks before the first word and after the last one."""
    size = int(rate * 0.02)
    level = _loudness(samples, size)
    if not level.size:
        return samples
    loud = level > np.percentile(level, 95) - quiet  # `hush` before this leaves only words
    runs = np.flatnonzero(np.convolve(loud, np.ones(4), "valid") == 4)  # 80 ms in a row: a click is shorter
    if not runs.size:
        return samples
    edge = int(rate * margin)
    out = samples[max(0, runs[0] * size - edge):(runs[-1] + 4) * size + edge].copy()
    fade = min(int(rate * 0.02), len(out) // 2)
    out[:fade] *= np.linspace(0, 1, fade)
    out[len(out) - fade:] *= np.linspace(1, 0, fade)
    return out


def _spoken(level: np.ndarray, hold: int, below: float = 22) -> np.ndarray:
    """Which stretches are speech, with `hold` more on both sides so soft starts and endings stay."""
    loud = level > np.percentile(level, 95) - below
    loud = np.convolve(loud, np.ones(4), "valid") == 4  # a click is shorter
    out = np.zeros(len(level), dtype=bool)
    for i in np.flatnonzero(loud):
        out[max(0, i - hold):i + 4 + hold] = True
    return out


def hush(samples: np.ndarray, rate: int) -> np.ndarray:
    """Turn breath and background sound between words down to almost nothing. The words themselves aren't touched.

    A soft last word is as quiet as a breath, but it has a voice in it: sound between 100 and 900 Hz."""
    size = int(rate * 0.01)
    level = _loudness(samples, size)
    if len(level) < 10:
        return samples
    voice = _loudness(sosfilt(butter(4, (100, 900), "band", fs=rate, output="sos"), samples), size)
    gain = np.where(_spoken(level, hold=12) | _spoken(voice, hold=12, below=36), 1.0, 0.03)
    gain = uniform_filter(gain, size=5)  # fades, so nothing is heard switching on and off
    return samples * np.interp(np.arange(len(samples)), (np.arange(len(gain)) + 0.5) * size, gain)


def _without_noise(spec: np.ndarray) -> np.ndarray:
    """Learn a steady sound, such as a fan, from the pauses and take it out of the speech too (Wiener filter)."""
    power = np.abs(spec) ** 2
    level = 10 * np.log10(power.sum(axis=0) + 1e-12)
    pause = ~_spoken(level, hold=8)
    if pause.any():  # a microphone that is still turning itself up would make the noise look quieter than it is
        pause &= level > np.percentile(level[pause], 75) - 8
    if pause.sum() < 10:
        pause = level <= np.percentile(level, 12)
    noise = 1.5 * power[:, pause].mean(axis=1) + 1e-12
    before, gains = np.ones(len(noise)), np.empty_like(power)
    for i in range(power.shape[1]):
        ratio = power[:, i] / noise
        likely = 0.96 * before + 0.04 * np.maximum(ratio - 1, 0)  # follows the last frame: no watery sound
        gain = np.maximum(likely / (1 + likely), 0.06)
        gains[:, i], before = gain, gain ** 2 * ratio
    return spec * gains


def clean(samples: np.ndarray, rate: int) -> np.ndarray:
    """Remove rumble, fan noise and breath, soften sharp "s" sounds, trim, and set the loudness."""
    freqs, _, spec = stft(samples, rate, nperseg=WIN, noverlap=WIN - HOP)
    spec[freqs < 70] = 0
    spec = _without_noise(spec)
    size, high = np.abs(spec), freqs > 4500
    voice = np.sqrt((size[~high] ** 2).sum(axis=0))
    sharp = np.sqrt((size[high] ** 2).sum(axis=0))
    most = 0.3 * np.percentile(voice, 90)
    spec[high] *= uniform_filter(np.minimum(1, most / np.maximum(sharp, 1e-9)), size=3)
    out = istft(spec, rate, nperseg=WIN, noverlap=WIN - HOP)[1][:len(samples)]
    out = trim(hush(out, rate), rate)
    loudest = np.abs(out).max(initial=0)
    return (out * (0.8 / loudest) if loudest else out).astype(np.float32)
