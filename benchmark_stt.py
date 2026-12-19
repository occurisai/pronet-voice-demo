"""Compare speech-to-text models on twenty phrases a caller might say.

    python benchmark_stt.py base small              # phrases spoken by our own voices, at phone quality
    python benchmark_stt.py base --recordings DIR   # real people: DIR/01.wav to DIR/20.wav (or .m4a, .mp3)

"Understood" is what matters: did the call flow get the right request or yes/no from the transcript?
"""
from __future__ import annotations

import argparse
import io
import time
import wave
from pathlib import Path

import numpy as np

from voice.engines import RulesEngine, yes_or_no
from voice.redactor import normalize
from voice.replies import Segment
from voice.speech import MODELS_DIR, RATE, MmsVoice, Whisper

U, E = "ur", "en"
PHRASES: list[tuple[list[tuple[str, str]], str]] = [  # what is said, in which voice, and what it should mean
    ([(E, "What is my balance?")], "balance"),
    ([(E, "How much money do I have in my account?")], "balance"),
    ([(E, "Show me my recent transactions please.")], "transactions"),
    ([(E, "I want to hear my bank statement.")], "transactions"),
    ([(E, "Please block my card.")], "card_block"),
    ([(E, "My card has been stolen.")], "card_block"),
    ([(E, "Yes please.")], "yes"),
    ([(U, "میرا بیلنس بتا دیں۔")], "balance"),
    ([(U, "میرے اکاؤنٹ میں کتنے پیسے ہیں؟")], "balance"),
    ([(U, "مجھے اپنا بیلنس معلوم کرنا ہے۔")], "balance"),
    ([(U, "میری پچھلی ٹرانزیکشنز دکھائیں۔")], "transactions"),
    ([(U, "میرا کارڈ بلاک کر دیں۔")], "card_block"),
    ([(U, "میرا کارڈ چوری ہو گیا ہے۔")], "card_block"),
    ([(U, "میرا کارڈ گم ہو گیا ہے۔")], "card_block"),
    ([(U, "جی ہاں۔")], "yes"),
    ([(U, "نہیں شکریہ۔")], "no"),
    ([(U, "میرا"), (E, "account balance"), (U, "بتا دیں۔")], "balance"),
    ([(U, "مجھے"), (E, "recent transactions"), (U, "بتائیں۔")], "transactions"),
    ([(U, "میرا"), (E, "debit card block"), (U, "کر دیں۔")], "card_block"),
    ([(U, "میرا"), (E, "card"), (U, "چوری ہو گیا ہے، جلدی بلاک کریں۔")], "card_block"),
]


def phone_quality(wav: bytes) -> bytes:
    """The same audio at 8 kHz, with everything above 3.4 kHz removed as on a phone line."""
    with wave.open(io.BytesIO(wav)) as f:
        samples = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(np.float64)
    samples = samples[:len(samples) // 2 * 2]
    spectrum = np.fft.rfft(samples)
    spectrum[int(3400 * len(samples) / RATE):] = 0
    half = np.fft.irfft(spectrum[:len(samples) // 4 + 1], len(samples) // 2) / 2
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE // 2)
        f.writeframes(half.clip(-32768, 32767).astype("<i2").tobytes())
    return out.getvalue()


def load_audio(recordings: Path | None) -> list[bytes]:
    if recordings:
        return [next(recordings.glob(f"{i:02}.*")).read_bytes() for i in range(1, len(PHRASES) + 1)]
    saved = Path(MODELS_DIR) / "benchmark-phrases.npz"
    if saved.exists():
        with np.load(saved) as file:
            return [file[f"arr_{i}"].tobytes() for i in range(len(PHRASES))]
    voice = MmsVoice()
    audio = [phone_quality(voice.speak([Segment(lang, text) for lang, text in parts])) for parts, _ in PHRASES]
    np.savez(saved, *[np.frombuffer(clip, np.uint8) for clip in audio])
    return audio


def words(text: str) -> list[str]:
    return "".join(ch if ch.isalnum() else " " for ch in normalize(text)).split()


def wrong_words(expected: list[str], heard: list[str]) -> int:
    row = list(range(len(heard) + 1))
    for i, a in enumerate(expected, 1):
        previous, row[0] = row[0], i
        for j, b in enumerate(heard, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (a != b))
    return row[-1]


def main() -> None:
    args = argparse.ArgumentParser(description="Compare speech-to-text models.")
    args.add_argument("sizes", nargs="+", choices=["tiny", "base", "small", "medium"])
    args.add_argument("--recordings", type=Path)
    args.add_argument("--no-hint", action="store_true", help="don't tell the model which words to expect")
    options = args.parse_args()
    audio = load_audio(options.recordings)
    for size in options.sizes:
        model = Whisper(size, hint=not options.no_hint)
        model.transcribe(audio[0])  # the first run is slower
        wrong = total = understood = 0
        started = time.perf_counter()
        for (parts, meaning), clip in zip(PHRASES, audio):
            heard = model.transcribe(clip)
            got = yes_or_no(heard, strict=False) if meaning in ("yes", "no") else RulesEngine().classify(heard)["intent"]
            expected = words(" ".join(text for _, text in parts))
            wrong, total = wrong + wrong_words(expected, words(heard)), total + len(expected)
            understood += got == meaning
            print(f"  {'ok ' if got == meaning else 'NO '} {meaning:12} {heard}")
        seconds = (time.perf_counter() - started) / len(PHRASES)
        print(f"| {size} | {understood}/{len(PHRASES)} | {wrong / total:.0%} | {seconds:.1f} s |", flush=True)


if __name__ == "__main__":
    main()
