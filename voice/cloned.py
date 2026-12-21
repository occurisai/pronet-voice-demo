"""A real person's voice, cloned with their consent by voice_server/server.py on this machine.

If that service isn't running, `backup` speaks instead and the trace says why.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable

from .azure import holds_no_customer_data
from .replies import Segment, join
from .speech import TextToSpeech

REST = 30  # seconds without the service after a failure, so a caller doesn't wait for it on every reply


def spoken(segments: list[Segment], slow: bool) -> tuple[str, str, bool]:
    """The whole reply as one request, so it sounds like one person. An English line by itself is English."""
    segments = join(segments)
    return " ".join(s.spoken for s in segments), "ur" if any(s.lang == "ur" for s in segments) else "en", slow


def ask_service(text: str, language: str, slow: bool, timeout: float = 12, **more: int) -> bytes:
    port = int(os.getenv("CLONED_VOICE_PORT") or 8030)
    request = urllib.request.Request(f"http://127.0.0.1:{port}/speak", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"text": text, "language": language, "slow": slow, **more}).encode())
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


class ClonedVoice:
    def __init__(self, backup: TextToSpeech, ask: Callable[[str, str, bool], bytes] = ask_service) -> None:
        self._backup, self._ask = backup, ask
        self._kept: dict[tuple[str, str, bool], bytes] = {}  # fixed sentences only, so nothing about a customer is kept
        self._rest_until, self._lock = 0.0, threading.Lock()

    def warm_up(self, replies: list[list[Segment]]) -> int:
        """Load whole fixed replies, so they play at once. `python -m evals.prepare_voice` makes them beforehand."""
        for segments in replies:
            if holds_no_customer_data(join(segments)) and self.speak(segments)[1]["voice"] != "cloned":
                break  # not running, or the lines weren't made beforehand
        return len(self._kept)

    def speak(self, segments: list[Segment], slow: bool = False) -> tuple[bytes, dict]:
        segments = join(segments)
        what = spoken(segments, slow)
        if what in self._kept:
            return self._kept[what], {"voice": "cloned"}
        problem = "resting" if time.monotonic() < self._rest_until else ""
        if not problem:
            try:
                audio = self._ask(*what)
                if not audio.startswith(b"RIFF"):
                    problem = "no_audio"
            except urllib.error.HTTPError as e:
                problem = f"http_{e.code}"
            except OSError as e:
                problem = type(e).__name__
        if problem:
            if problem != "resting":
                self._rest_until = time.monotonic() + REST
            audio, details = self._backup.speak(segments, slow)
            return audio, {**details, "fallback": ", ".join(filter(None, [f"cloned_{problem}", details.get("fallback")]))}
        if holds_no_customer_data(segments):
            with self._lock:
                self._kept[what] = audio
        return audio, {"voice": "cloned"}
