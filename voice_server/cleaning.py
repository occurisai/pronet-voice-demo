"""Clean a recording before its voice is copied, because the copy repeats hiss, harsh "s" sounds and clicks too."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import uniform_filter
from scipy.signal import istft, stft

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
    loud = level > np.percentile(level, 95) - quiet
    runs = np.flatnonzero(np.convolve(loud, np.ones(4), "valid") == 4)  # 80 ms in a row: a click is shorter
    if not runs.size:
        return samples
    edge = int(rate * margin)
    out = samples[max(0, runs[0] * size - edge):(runs[-1] + 4) * size + edge].copy()
    fade = min(int(rate * 0.02), len(out) // 2)
    out[:fade] *= np.linspace(0, 1, fade)
    out[len(out) - fade:] *= np.linspace(1, 0, fade)
    return out


def clean(samples: np.ndarray, rate: int) -> np.ndarray:
    """Remove rumble and steady background noise, soften sharp "s" sounds, trim, and set the loudness."""
    freqs, _, spec = stft(samples, rate, nperseg=WIN, noverlap=WIN - HOP)
    size = np.abs(spec)
    frames = size.sum(axis=0)
    noise = np.median(size[:, frames <= np.percentile(frames, 12)], axis=1, keepdims=True)
    gain = np.clip(1 - 1.6 * noise / np.maximum(size, 1e-9), 0.1, 1)
    spec *= uniform_filter(gain, size=(3, 5))
    spec[freqs < 70] = 0
    size, high = np.abs(spec), freqs > 4500
    voice = np.sqrt((size[~high] ** 2).sum(axis=0))
    sharp = np.sqrt((size[high] ** 2).sum(axis=0))
    most = 0.3 * np.percentile(voice, 90)
    spec[high] *= uniform_filter(np.minimum(1, most / np.maximum(sharp, 1e-9)), size=3)
    out = trim(istft(spec, rate, nperseg=WIN, noverlap=WIN - HOP)[1][:len(samples)], rate)
    loudest = np.abs(out).max(initial=0)
    return (out * (0.8 / loudest) if loudest else out).astype(np.float32)
