"""The clean-up of a recording before its voice is copied."""
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
sys.path.insert(0, str(Path(__file__).parents[1] / "voice_server"))
from cleaning import clean, trim  # noqa: E402

RATE = 24000


def recording() -> np.ndarray:
    """Two silent seconds with a click, a second and a half of "voice", a sharp hiss in it, and silence."""
    rng = np.random.default_rng(0)
    t = np.arange(int(RATE * 1.5)) / RATE
    voice = sum(np.sin(2 * np.pi * 200 * k * t) / k for k in range(1, 8)) * 0.3 * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))
    hiss = np.diff(rng.normal(0, 0.4, RATE // 5 + 1))
    voice[RATE // 2:RATE // 2 + len(hiss)] += hiss
    out = np.concatenate([np.zeros(RATE * 2), voice, np.zeros(RATE)]) + rng.normal(0, 0.004, RATE * 3 + len(voice))
    out[RATE // 2] = 0.9
    return out


def test_silence_and_clicks_around_the_voice_are_cut():
    for out in (trim(recording(), RATE), clean(recording(), RATE)):
        assert 1.4 < len(out) / RATE < 2.0


def test_background_noise_and_sharp_sounds_are_reduced():
    def high(x):
        power, freqs = np.abs(np.fft.rfft(x)) ** 2, np.fft.rfftfreq(len(x), 1 / RATE)
        return power[freqs > 4500].sum() / power.sum()
    before, after = recording(), clean(recording(), RATE)
    assert high(after) < high(before) / 3
    assert np.abs(after).max() == pytest.approx(0.8, abs=0.01)


def test_silence_doesnt_break_it():
    assert np.isfinite(clean(np.zeros(RATE * 4), RATE)).all()
