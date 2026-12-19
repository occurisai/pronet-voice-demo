"""The two voice slots, both running on this machine's CPU.

Recordings and replies are never written to disk. Only the agent's fixed sentences are, which hold
no customer data.

The MMS voices are licensed CC-BY-NC 4.0: fine for this demo, not for a paid product.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import threading
import wave
from collections.abc import Iterable
from pathlib import Path
from typing import Protocol

import numpy as np

from .replies import REPLIES, Segment, Speaker, join

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
MODELS_DIR = os.getenv("MODELS_DIR") or str(Path(__file__).parents[1] / "models")
RATE = 16000
# Exact model versions, so a changed upload can't slip in.
REVISIONS = {
    "facebook/mms-tts-urd-script_arabic": "4c4f53d52e4f0b40cb8e7f36dcef66a2a73619c5",
    "facebook/mms-tts-eng": "c71de0fe7204c83f1c10820a7d696d0b450048ba",
    "Systran/faster-whisper-tiny": "d90ca5fe260221311c53c58e660288d3deb8d356",
    "Systran/faster-whisper-base": "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66",
    "Systran/faster-whisper-small": "536b0662742c02347bc0e980a01041f333bce120",
    "Systran/faster-whisper-medium": "08e178d48790749d25932bbc082711ddcfdfbc4f",
}


class SpeechToText(Protocol):
    def transcribe(self, audio: bytes) -> str:
        """Take a recording in any common format and return the words, or "" if nothing was said."""


class TextToSpeech(Protocol):
    def speak(self, segments: list[Segment]) -> bytes:
        """Return one WAV with every segment in the voice for its language."""


# ---- text to speech

_LETTERS = dict(zip("ABCDEFGHJKLMNOPQRSTUVWXYZ", """ay bee see dee ee eff jee aitch jay kay ell em en oh pee cue
are ess tee you vee double-you ex why zed""".split()))
_INITIALS = re.compile(r"\b(?:ATM|PTCL|SSGC|SNGPL|IBFT|[A-HJ-Z])\b")


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.?!۔؟])\s+", text.strip()) if s]


def fixed_parts() -> list[tuple[str, str]]:
    """Every (language, sentence) that never holds a customer's value."""
    found: dict[tuple[str, str], None] = {("en", s.spoken): None for s in Speaker().greeting() if s.own_line}
    for texts in REPLIES.values():
        for sentence in sentences(texts.get("en", "")):
            if "{" not in sentence:
                found["en", sentence] = None
        # In Urdu replies the values are said by the English voice, so the Urdu around them is fixed too.
        pieces = re.split(r"\{\w+\}", texts["ur"])
        for segment in (s for piece in pieces for s in join([Segment("ur", piece)])):
            for sentence in sentences(segment.spoken):
                found["ur", sentence] = None
    return list(found)


def pronounceable(text: str) -> str:
    """The English voice only knows words, so initials are written out: "C B" -> "see bee"."""
    return _INITIALS.sub(lambda m: " ".join(_LETTERS[ch] for ch in m[0]), text)


def stitch(clips: Iterable[tuple[str, np.ndarray]]) -> bytes:
    """Join (language, samples) clips into one 16-bit WAV, with a short pause when the voice changes
    and a longer one between sentences in the same voice."""
    parts: list[np.ndarray] = []
    previous = None
    for lang, samples in clips:
        if previous:
            parts.append(np.zeros(int(RATE * (0.22 if lang == previous else 0.08)), dtype=np.float32))
        loudest = float(np.abs(samples).max(initial=0))
        parts.append(samples * (0.8 / loudest) if loudest else samples)  # both voices equally loud
        previous = lang
    joined = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((joined * 32767).astype("<i2").tobytes())
    return out.getvalue()


class MmsVoice:
    MODELS = {"ur": "facebook/mms-tts-urd-script_arabic", "en": "facebook/mms-tts-eng"}

    def __init__(self) -> None:
        from transformers import AutoTokenizer, VitsModel
        self._voices = {}
        for lang, name in self.MODELS.items():
            where = dict(cache_dir=MODELS_DIR, revision=REVISIONS[name])
            model = VitsModel.from_pretrained(name, use_safetensors=True, **where).eval()
            if model.config.sampling_rate != RATE:
                raise ValueError(f"{name} doesn't run at {RATE} Hz")
            self._voices[lang] = AutoTokenizer.from_pretrained(name, **where), model
        self._lock = threading.Lock()  # the random seed is shared by the whole process
        # Only fixed sentences are kept. Anything with a customer's value in it is made fresh and forgotten.
        self._ready: dict[tuple[str, str], np.ndarray] = {}

    def warm_up(self) -> None:
        """Prepare the fixed parts of every reply, so only the caller's own values take time.

        This takes a minute or two the first time, then loads from a file next to the models."""
        wanted = fixed_parts()
        file = Path(MODELS_DIR) / "fixed-sentences.npz"
        saved = np.load(file) if file.exists() else {}
        for lang, sentence in wanted:
            key = self._key(lang, sentence)
            self._ready[lang, sentence] = saved[key] if key in saved else self._synthesize(lang, sentence)
        if set(saved) != {self._key(*part) for part in wanted}:
            np.savez(file, **{self._key(*part): clip for part, clip in self._ready.items()})

    def _key(self, lang: str, sentence: str) -> str:
        voice = REVISIONS[self.MODELS[lang]]
        return hashlib.sha256(f"{voice}|{lang}|{pronounceable(sentence)}".encode()).hexdigest()

    def speak(self, segments: list[Segment]) -> bytes:
        return stitch((s.lang, clip) for s in segments for sentence in sentences(s.spoken)
                      if (clip := self._clip(s.lang, sentence)).size)

    def _clip(self, lang: str, sentence: str) -> np.ndarray:
        ready = self._ready.get((lang, sentence))
        return self._synthesize(lang, sentence) if ready is None else ready

    def _synthesize(self, lang: str, sentence: str) -> np.ndarray:
        import torch
        tokenizer, model = self._voices[lang]
        inputs = tokenizer(pronounceable(sentence) if lang == "en" else sentence, return_tensors="pt")
        if inputs["input_ids"].shape[-1] < 2:
            return np.zeros(0, dtype=np.float32)
        with self._lock, torch.inference_mode():
            torch.manual_seed(0)  # the same sentence always sounds the same
            return model(**inputs).waveform[0].numpy()


# ---- speech to text

# The words callers use here. Whisper leans towards them when the sound is unclear.
_HINT = {"ur": "بیلنس، اکاؤنٹ، پیسے، ٹرانزیکشنز، کارڈ، بلاک، چوری، گم، جی ہاں، نہیں، شکریہ۔",
         "en": "Balance, account, transactions, statement, card, block, stolen, yes, no, thank you."}


class Whisper:
    def __init__(self, size: str = "small", hint: bool = True) -> None:
        self._hint = _HINT if hint else {}
        from faster_whisper import WhisperModel

        def load(size: str) -> WhisperModel:
            name = f"Systran/faster-whisper-{size}"
            return WhisperModel(name, device="cpu", compute_type="int8", download_root=MODELS_DIR,
                                revision=REVISIONS[name])
        self._model = load(size)
        self._language = self._model if size == "tiny" else load("tiny")  # as good at this, and far quicker

    def warm_up(self) -> None:
        self.transcribe(stitch([("en", np.zeros(RATE, dtype=np.float32))]))

    def transcribe(self, audio: bytes) -> str:
        from faster_whisper import decode_audio
        samples = decode_audio(io.BytesIO(audio), sampling_rate=RATE)
        _, _, odds = self._language.detect_language(samples)
        odds = dict(odds)
        # Spoken Urdu and Hindi sound alike, and Hindi would come out in the wrong script.
        language = "en" if odds.get("en", 0) > odds.get("ur", 0) + odds.get("hi", 0) else "ur"
        parts, _ = self._model.transcribe(samples, language=language, beam_size=1, vad_filter=True,
                                          temperature=0, no_repeat_ngram_size=3,  # never loops or retries
                                          initial_prompt=self._hint.get(language),
                                          condition_on_previous_text=False)
        return " ".join(p.text.strip() for p in parts).strip()
