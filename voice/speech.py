"""The two voice slots, both running on this machine's CPU. voice/azure.py holds a more natural voice.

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

from .engines import yes_or_no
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
    "Khubaib01/whisper-small-urdu-int8-ct2": "eb2d05747589907cb15eb26815997e06e2e41499",  # Apache-2.0
    "Systran/faster-whisper-medium": "08e178d48790749d25932bbc082711ddcfdfbc4f",
}


class SpeechToText(Protocol):
    def transcribe(self, audio: bytes, answer: bool = False) -> list[str]:
        """Take a recording in any common format and return what was probably said, most likely first.
        Nothing is returned if nobody spoke. `answer` means that a yes or no question was just asked."""


class TextToSpeech(Protocol):
    def speak(self, segments: list[Segment], slow: bool = False) -> tuple[bytes, dict]:
        """Return one WAV, and details for the trace such as which voice spoke."""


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


def decode(recording: bytes) -> np.ndarray:
    """A recording in any common format, as 16 kHz samples."""
    from faster_whisper import decode_audio
    return decode_audio(io.BytesIO(recording), sampling_rate=RATE)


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
    return as_wav(np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32))


def as_wav(samples: np.ndarray) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((samples * 32767).astype("<i2").tobytes())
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

    def speak(self, segments: list[Segment], slow: bool = False) -> tuple[bytes, dict]:
        return stitch((s.lang, clip) for s in segments for sentence in sentences(s.spoken)
                      if (clip := self._clip(s.lang, sentence, slow)).size), {"voice": "mms"}

    def _clip(self, lang: str, sentence: str, slow: bool = False) -> np.ndarray:
        if slow:
            return self._synthesize(lang, sentence, 0.8)
        ready = self._ready.get((lang, sentence))
        return self._synthesize(lang, sentence) if ready is None else ready

    def _synthesize(self, lang: str, sentence: str, speed: float = 1.0) -> np.ndarray:
        import torch
        tokenizer, model = self._voices[lang]
        inputs = tokenizer(pronounceable(sentence) if lang == "en" else sentence, return_tensors="pt")
        if inputs["input_ids"].shape[-1] < 2:
            return np.zeros(0, dtype=np.float32)
        with self._lock, torch.inference_mode():
            model.speaking_rate = model.config.speaking_rate * speed
            torch.manual_seed(0)  # the same sentence always sounds the same
            return model(**inputs).waveform[0].numpy()


# ---- speech to text

# What callers say here. Whisper leans towards these words and this style when the sound is unclear.
_HINT_ANSWER = {
    "ur": "جی ہاں۔ ہاں جی۔ ٹھیک ہے، کر دیں۔ جی بالکل۔ یس پلیز۔ اوکے۔ نہیں۔ جی نہیں، رہنے دیں۔ نہیں، شکریہ۔ نو۔",
    "en": "Yes. Yes, please. Okay, do it. Sure. Confirm. No. No, thank you. No, leave it. Nope.",
}
_HINT = {
    "ur": "جی ہاں۔ نہیں، شکریہ۔ میرا اکاؤنٹ بیلنس بتا دیں پلیز۔ میری لاسٹ ٹرانزیکشنز بتائیں۔ میرا کارڈ بلاک کر دیں۔",
    "en": "Yes, please. No, thank you. What is my account balance? Show my last transactions. Please block my card.",
}
WINDOW = 0.5  # how far behind the best reading another one may be
FLOOR = -1.2  # below this it is only a guess
FLOOR_YES = -0.9  # stricter, because a wrong yes does harm
FLOOR_NO = -1.4  # looser, because no is the safe answer


URDU_EARS = "Khubaib01/whisper-small-urdu-int8-ct2"


class Whisper:
    """Reads every recording twice, as Urdu and as English, because callers mix the two in one sentence.

    The slow part (listening) is done once. The English reading of Urdu speech is often a translation, which is a
    useful second opinion. A yes or no is also read by `second`, a model trained on more Urdu, because a single short
    word is the hardest thing to hear."""

    def __init__(self, size: str = "small", hint: bool = True, second: Whisper | None = None) -> None:
        from faster_whisper import WhisperModel
        from faster_whisper.tokenizer import Tokenizer
        self._second = second
        name = size if size in REVISIONS else f"Systran/faster-whisper-{size}"
        known = name in REVISIONS
        self._model = WhisperModel(name if known else size, device="cpu", compute_type="int8",  # or a folder
                                   **(dict(download_root=MODELS_DIR, revision=REVISIONS[name]) if known else {}))
        self._prompts = {}
        for answer, hints in ((False, _HINT), (True, _HINT_ANSWER)):
            self._prompts[answer] = []
            for lang, text in hints.items():
                words = Tokenizer(self._model.hf_tokenizer, True, task="transcribe", language=lang)
                before = [words.sot_prev, *words.encode(f" {text}")] if hint else []
                self._prompts[answer].append((words, [*before, *words.sot_sequence, words.no_timestamps]))

    def warm_up(self) -> None:
        self.readings(np.zeros(RATE, dtype=np.float32))
        if self._second:
            self._second.warm_up()

    def transcribe(self, audio: bytes, answer: bool = False) -> list[str]:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        samples = decode(audio)
        # A low bar, so that a short "haan" isn't thrown away as silence.
        speech = get_speech_timestamps(samples, VadOptions(threshold=0.3, min_speech_duration_ms=60))
        if not speech:
            return []
        margin = int(RATE * 0.3)
        samples = samples[max(0, speech[0]["start"] - margin):speech[-1]["end"] + margin]
        found = self.readings(samples, answer)
        if answer and self._second:
            found += self._second.readings(samples, answer)
        return best_readings(found, answer)

    def readings(self, samples: np.ndarray, answer: bool = False) -> list[tuple[str, float]]:
        """(text, score) in each language. The score is the average log probability of a word piece."""
        sound = self._model.feature_extractor(samples)
        # Whisper normally listens to 30 seconds of mostly silence. Ten are enough for a short request, and 3x faster.
        length = min(3000, max(1000, (sound.shape[1] // 100 + 1) * 100))
        sound = sound[:, :length]
        heard = self._model.encode(np.pad(sound, ((0, 0), (0, length - sound.shape[1]))))
        out = []
        for words, prompt in self._prompts[answer]:
            result = self._model.model.generate(heard, [prompt], beam_size=1, max_length=len(prompt) + 100,
                                                no_repeat_ngram_size=3, return_scores=True)[0]
            out.append((words.decode(result.sequences_ids[0]).strip(), result.scores[0]))
        return out


def best_readings(readings: list[tuple[str, float]], answer: bool = False) -> list[str]:
    def floor(text: str) -> float:
        return FLOOR if not answer else FLOOR_NO if yes_or_no(text) == "no" else FLOOR_YES
    readings = sorted((r for r in readings if r[0] and r[1] > floor(r[0])), key=lambda r: -r[1])
    return [text for text, score in readings if score >= readings[0][1] - WINDOW]
