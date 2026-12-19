"""Microsoft's natural voices, over its REST API. The text of each reply leaves this machine, so use made-up data only.

If there is no key, or Azure fails, the MMS voice on this machine speaks instead and the trace says why.
"""
from __future__ import annotations

import http.client
import os
import re
import threading
import time
from collections.abc import Callable
from functools import cache
from pathlib import Path
from xml.sax.saxutils import escape

from .replies import Segment, join
from .speech import TextToSpeech, fixed_parts, sentences

URDU, ENGLISH = "ur-PK-UzmaNeural", "en-IN-NeerjaNeural"
NUMBERS = ("words", "digits", "english voice")  # how an Urdu reply says its English values
REST = 60  # seconds without Azure after a failure, so a caller doesn't wait for it on every reply
SMALL_NUMBERS = {("en", text) for text in ("one", "two", "three", "four digits")}  # menus, not customer data


class AzureFailed(Exception):
    """The message goes in the trace, so it never holds the key or the text."""


def load_env(file: Path = Path(__file__).parents[1] / ".env") -> None:
    """Docker reads .env itself. Settings that already exist win."""
    if file.exists():
        for line in file.read_text(encoding="utf-8-sig").splitlines():
            name, found, value = line.partition("=")
            if found and not name.lstrip().startswith("#"):
                os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


def ssml(segments: list[Segment], numbers: str = "words") -> str:
    """One request for the whole reply, so it sounds like one person. Uzma also reads the English inside Urdu."""
    if all(s.lang == "en" for s in segments):
        parts = [(ENGLISH, " ".join(s.spoken for s in segments))]
    elif numbers == "english voice":
        parts = [(URDU if s.lang == "ur" else ENGLISH, s.spoken) for s in segments]
    else:
        parts = [(URDU, " ".join(s.display if numbers == "digits" else s.spoken for s in segments))]
    voices = "".join(f'<voice name="{name}">{escape(text)}</voice>' for name, text in parts)
    return ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
            f'xml:lang="{parts[0][0][:5]}">{voices}</speak>')


def ask_azure(key: str, region: str, body: str) -> bytes:
    if not re.fullmatch(r"[a-z0-9]+", region):
        raise AzureFailed("bad_region")
    connection = http.client.HTTPSConnection(f"{region}.tts.speech.microsoft.com", timeout=6)
    try:
        connection.request("POST", "/cognitiveservices/v1", body.encode(), {
            "Ocp-Apim-Subscription-Key": key, "Content-Type": "application/ssml+xml", "User-Agent": "tts-client",
            "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm"})
        response = connection.getresponse()
        audio = response.read()
    except (OSError, http.client.HTTPException, ValueError) as e:  # ValueError: a key with odd characters in it
        raise AzureFailed(type(e).__name__) from None
    finally:
        connection.close()
    if response.status != 200:
        raise AzureFailed(f"http_{response.status}")
    if not audio.startswith(b"RIFF"):
        raise AzureFailed("no_audio")
    return audio


@cache
def _fixed() -> frozenset[tuple[str, str]]:
    return frozenset(fixed_parts()) | SMALL_NUMBERS


def holds_no_customer_data(segments: list[Segment]) -> bool:
    return all((s.lang, sentence) in _fixed() for s in segments for sentence in sentences(s.spoken))


class AzureVoice:
    """Speaks with Azure, or with `backup` if that fails."""

    def __init__(self, key: str, region: str, backup: TextToSpeech, numbers: str = "words",
                 ask: Callable[[str, str, str], bytes] = ask_azure) -> None:
        if numbers not in NUMBERS:
            raise ValueError(f"AZURE_NUMBERS must be one of {', '.join(NUMBERS)}")
        self._key, self._region, self._backup, self._numbers, self._ask = key, region, backup, numbers, ask
        self._kept: dict[str, bytes] = {}  # fixed sentences only, so nothing about a customer is kept
        self._used, self._lock = 0, threading.Lock()
        self._rest_until, self._problem = 0.0, ""

    def speak(self, segments: list[Segment]) -> tuple[bytes, dict]:
        segments = join(segments)
        body = ssml(segments, self._numbers)
        if body in self._kept:
            return self._kept[body], {"voice": "azure", "characters": 0, "characters_since_start": self._used}
        problem = "" if self._key and self._region else "no_key"
        if not problem and time.monotonic() < self._rest_until:
            problem = self._problem
        if not problem:
            try:
                audio = self._ask(self._key, self._region, body)
            except AzureFailed as e:
                self._problem = problem = str(e)
                self._rest_until = time.monotonic() + REST
        if problem:
            audio, details = self._backup.speak(segments)
            return audio, {**details, "fallback": f"azure_{problem}"}
        characters = len(re.sub(r"<[^>]*>", "", body))
        with self._lock:
            self._used += characters
        if holds_no_customer_data(segments):
            self._kept[body] = audio
        return audio, {"voice": "azure", "characters": characters, "characters_since_start": self._used}
