"""The agent on a real phone line, through Asterisk's AudioSocket.

Asterisk answers, asks this server who is calling (POST /phone/calls), hands the audio over with AudioSocket(), and
when that returns asks what to do next (GET /phone/calls/{id}/next): "queue" for the bank's agents, "ivr" for the old
menu if the agent failed, or "hangup". phone/asterisk/extensions.conf shows the dialplan.

AudioSocket frames are one byte for the kind, two for the length (big-endian), then the payload:
0x00 hang up, 0x01 the call's id (16 bytes), 0x03 a keypad digit, 0x10 audio (8 kHz 16-bit), 0xff an error.

What this file promises, and tests/test_phone.py checks:
- While the agent waits for the PIN, the caller's audio is dropped as it arrives: never kept, never transcribed.
  The PIN only comes as keypad digits.
- The caller can talk over the agent, which then stops (barge-in), unless PHONE_BARGE_IN=0.
- Anything that goes wrong sends the caller to the old IVR instead of leaving a dead line.

Settings, all optional: PHONE_PORT (switches this on), PHONE_SILENCE_MS (700), PHONE_MIN_SPEECH_MS (250),
PHONE_MAX_SPEECH_SECONDS (15), PHONE_MIN_LEVEL (500), PHONE_BARGE_IN (1), PHONE_BARGE_MS (300),
PHONE_PIN_WAIT_SECONDS (5, after the last digit), PHONE_ALLOWED_HOSTS (127.0.0.1, the Asterisk servers).
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import struct
import threading
import time
import uuid as uuidlib
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from voice.orchestrator import PIN_LENGTH, Call, Orchestrator, Step

from .audio import FRAME_MS, Endpointer, frames, to_wav, wav_to_phone

log = logging.getLogger("phone")

HANGUP, ID, DIGIT, AUDIO, ERROR = 0x00, 0x01, 0x03, 0x10, 0xFF
KEEP = 1000  # answers to "what next" kept for Asterisk to collect


def _number(name: str, default: float) -> float:
    value = os.getenv(name)
    return float(value) if value else default


@dataclass(frozen=True)
class PhoneSettings:
    silence_ms: int = 700
    min_speech_ms: int = 250
    max_speech_ms: int = 15000
    min_level: float = 500
    barge_in: bool = True
    barge_ms: int = 300
    pin_wait: float = 5
    allowed_hosts: frozenset[str] = frozenset({"127.0.0.1", "::1"})
    pace: float = 1.0  # 1 sends the agent's voice in real time; tests use 0

    @classmethod
    def from_env(cls) -> PhoneSettings:
        hosts = frozenset(h.strip() for h in (os.getenv("PHONE_ALLOWED_HOSTS") or "127.0.0.1,::1").split(",") if h.strip())
        return cls(int(_number("PHONE_SILENCE_MS", 700)), int(_number("PHONE_MIN_SPEECH_MS", 250)),
                   int(_number("PHONE_MAX_SPEECH_SECONDS", 15) * 1000), _number("PHONE_MIN_LEVEL", 500),
                   os.getenv("PHONE_BARGE_IN", "1") != "0", int(_number("PHONE_BARGE_MS", 300)),
                   _number("PHONE_PIN_WAIT_SECONDS", 5), hosts)


def caller_number(raw: str) -> str | None:
    """A Pakistani mobile number in the form the bank uses, 03XXXXXXXXX, from what the phone network sends."""
    digits = re.sub(r"[\s\-()]", "", raw or "")
    digits = digits.removeprefix("+").removeprefix("0092")
    if re.fullmatch(r"923\d{9}", digits):
        digits = "0" + digits[2:]
    elif re.fullmatch(r"3\d{9}", digits):
        digits = "0" + digits
    return digits if re.fullmatch(r"03\d{9}", digits) else None


def frame(kind: int, payload: bytes = b"") -> bytes:
    return struct.pack(">BH", kind, len(payload)) + payload


async def read_frame(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    head = await reader.readexactly(3)
    kind, size = struct.unpack(">BH", head)
    return kind, await reader.readexactly(size) if size else b""


Speak = Callable[[Call, list], bytes]  # segments as a WAV
Hear = Callable[[Call, bytes], Iterable]  # a WAV of what the caller said -> the agent's events
Digits = Callable[[Call, str], Iterable]


class PhoneBridge:
    def __init__(self, agent: Orchestrator, store, speak: Speak, hear: Hear,
                 digits: Digits, settings: PhoneSettings | None = None):
        """`store` keeps calls where the supervisor page sees them (voice/store.py)."""
        self.agent, self.store, self.speak, self.hear, self.digits = agent, store, speak, hear, digits
        self.settings = settings or PhoneSettings.from_env()
        self._waiting: dict[str, tuple[str, float]] = {}  # AudioSocket id -> caller number, before the audio starts
        self._next: OrderedDict[str, str] = OrderedDict()
        self._calls: OrderedDict[str, Call] = OrderedDict()  # AudioSocket id -> the agent's call, for the summary
        self._lock = threading.Lock()
        self._server: asyncio.AbstractServer | None = None

    # ---- called by Asterisk over HTTP

    def expect(self, call_id: str, raw_number: str) -> bool:
        number = caller_number(raw_number)
        try:
            key = str(uuidlib.UUID(call_id))
        except ValueError:
            return False
        with self._lock:
            if number is None:
                self._done(key, "ivr")  # not a number the bank can look up, so the old menu
                return False
            now = time.time()
            self._waiting = {k: v for k, v in self._waiting.items() if v[1] > now - 60}
            self._waiting[key] = (number, now)
        return True

    def next_step(self, call_id: str) -> str:
        with self._lock:
            return self._next.get(call_id, "hangup")

    def summary(self, call_id: str) -> str:
        """One masked line for the person who takes the call from the queue: why, what for, which language, verified."""
        from voice.insights import summary
        with self._lock:
            call = self._calls.get(call_id)
        if call is not None:
            call = self.store.get(call.call_id) or call  # the saved call, which another copy may have changed
        if call is None or not call.trace:
            return ""
        row = summary(call.trace)
        verified = any(e["event"] == "pin_check" and e.get("result") == "verified" for e in call.trace)
        language = {"en": "English", "ur": "Urdu", "roman_ur": "Urdu"}.get(row["language"], row["language"])
        wanted = ", ".join(r.replace("_", " ") for r in row["requests"]) or "nothing clear"
        return f"{row['why_a_person'] or 'Sent to a person'}. Wanted: {wanted}. {language}. PIN {'checked' if verified else 'not checked'}."

    def _done(self, key: str, step: str) -> None:
        self._next[key] = step
        while len(self._next) > KEEP:
            self._next.popitem(last=False)

    # ---- the audio

    async def serve(self, host: str, port: int) -> None:
        self._server = await asyncio.start_server(self._line, host, port)
        async with self._server:
            await self._server.serve_forever()

    async def _line(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = (writer.get_extra_info("peername") or ("",))[0]
        if peer not in self.settings.allowed_hosts:
            log.warning("AudioSocket refused from a host that isn't allowed")
            writer.close()
            return
        key, call = "", None
        try:
            kind, payload = await asyncio.wait_for(read_frame(reader), 5)
            if kind != ID or len(payload) != 16:
                raise ValueError("no call id")
            key = str(uuidlib.UUID(bytes=payload))
            with self._lock:
                number = self._waiting.pop(key, (None, 0))[0]
            if number is None:
                raise ValueError("a call Asterisk didn't announce")
            await Line(self, key, number, reader, writer).run()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass  # Asterisk hung up; the line has already ended the call
        except Exception as e:  # noqa: BLE001 - a dead line is the worst outcome, so the old IVR takes over
            log.warning("Phone line failed: %s", type(e).__name__)
            with self._lock:
                if key and self._next.get(key) is None:
                    self._done(key, "ivr")
        finally:
            try:
                writer.write(frame(HANGUP))
                await writer.drain()
            except (ConnectionError, RuntimeError):
                pass
            writer.close()


class Line:
    """One phone call."""

    def __init__(self, bridge: PhoneBridge, key: str, number: str, reader, writer) -> None:
        self.bridge, self.key, self.number, self.reader, self.writer = bridge, key, number, reader, writer
        s = bridge.settings
        self.ears = Endpointer(s.silence_ms, s.min_speech_ms, s.max_speech_ms, s.min_level)
        self.typed = ""  # keypad digits for the PIN so far
        self.last_digit = 0.0
        self.talking_task: asyncio.Task | None = None
        self.told = 0  # supervisor messages already spoken
        self.call: Call | None = None

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        call, reply = await loop.run_in_executor(None, self.bridge.agent.start, self.number)
        self.call = call
        with self.bridge._lock:
            self.bridge._calls[self.key] = call
            while len(self.bridge._calls) > KEEP:
                self.bridge._calls.popitem(last=False)
        call.log("phone", what="answered")
        self.bridge.store.put(call)
        await self.say([reply])
        try:
            while True:
                await self.supervisor_words()
                if self.typed and time.monotonic() - self.last_digit > self.bridge.settings.pin_wait:
                    await self.answer(self.bridge.digits, self.typed)
                try:
                    kind, payload = await asyncio.wait_for(read_frame(self.reader), 0.2)
                except asyncio.TimeoutError:
                    continue
                if kind == HANGUP:
                    break
                if kind == ERROR:
                    raise ConnectionError("Asterisk reported an error")
                if kind == DIGIT:
                    await self.digit(payload.decode("ascii", "replace"))
                elif kind == AUDIO:
                    await self.audio(payload)
                if await self.finished():
                    return
        finally:
            await self.stop_talking()
            call = self.call
            if call.step not in (Step.ended,):
                self.bridge.agent.hang_up(call)
                self.bridge.store.put(call)
                with self.bridge._lock:
                    self.bridge._done(self.key, "hangup")

    async def finished(self) -> bool:
        """After the agent answers: a goodbye, a lockout or a handoff ends the audio here."""
        call = self.call
        if call.step is Step.waiting:  # sent to a person, which on a phone means the bank's own queue
            await self.wait_talking()
            self.bridge.agent.transferred(call, "queue")
            self.bridge.store.put(call)
            with self.bridge._lock:
                self.bridge._done(self.key, "queue")
            return True
        if call.step is Step.ended:
            await self.wait_talking()
            with self.bridge._lock:
                self.bridge._done(self.key, "hangup")
            return True
        return False

    async def digit(self, key: str) -> None:
        if self.call.step is Step.pin:
            await self.stop_talking()
            if key == "#":
                await self.answer(self.bridge.digits, self.typed)
                return
            if key.isdigit():
                self.typed += key
                self.last_digit = time.monotonic()
                if len(self.typed) == PIN_LENGTH:
                    await self.answer(self.bridge.digits, self.typed)
            return
        if key.isdigit():
            await self.stop_talking()
            await self.answer(self.bridge.digits, key)

    async def audio(self, payload: bytes) -> None:
        if self.call.step is Step.pin:
            self.ears.reset()  # anything said now may be the PIN: dropped as it arrives
            return
        said = self.ears.feed(payload)
        s = self.bridge.settings
        if s.barge_in and self.ears.talking and self.ears.talked_ms >= s.barge_ms and self.is_talking():
            await self.stop_talking()
            await self.note("barge_in")
        if said is not None:
            await self.answer(self.bridge.hear, to_wav(said))

    async def answer(self, handler, value) -> None:
        self.typed = "" if handler is self.bridge.digits else self.typed
        await self.wait_talking()
        loop = asyncio.get_running_loop()
        store = self.bridge.store

        def run() -> list:
            # Held and loaded fresh, so a supervisor on another copy of the server is seen, then saved for them.
            with store.hold(self.call.call_id):
                if store.shared:
                    self.call = store.get(self.call.call_id) or self.call
                events = list(handler(self.call, value))
                store.put(self.call)
                return events
        events = await loop.run_in_executor(None, run)
        # One stretch of speech for the whole answer, so the caller can talk over any part of it.
        await self.say([e.segments for e in events if getattr(e, "segments", None)])

    async def note(self, what: str) -> None:
        """Add a line to the trace, and save it so it isn't lost when the call is next loaded from the store."""
        store = self.bridge.store

        def write() -> None:
            with store.hold(self.call.call_id):
                if store.shared:
                    self.call = store.get(self.call.call_id) or self.call
                self.call.log("phone", what=what)
                store.put(self.call)
        await asyncio.get_running_loop().run_in_executor(None, write)

    async def supervisor_words(self) -> None:
        if self.bridge.store.shared:
            loop = asyncio.get_running_loop()
            self.call = await loop.run_in_executor(None, self.bridge.store.get, self.call.call_id) or self.call
        news = self.call.outbox[self.told:]
        self.told += len(news)
        for message in news:
            if message.get("segments"):
                from voice.replies import Segment
                await self.say([[Segment(**s) for s in message["segments"]]])

    # ---- speaking

    def is_talking(self) -> bool:
        return self.talking_task is not None and not self.talking_task.done()

    async def say(self, replies: list) -> None:
        """Speak each reply's segments, one after another, while the line keeps listening."""
        await self.wait_talking()
        loop = asyncio.get_running_loop()
        pcm = b""
        for segments in replies:
            wav = await loop.run_in_executor(None, self.bridge.speak, self.call, segments)
            pcm += wav_to_phone(wav) if wav else b""
        if pcm:
            self.talking_task = asyncio.create_task(self._send(frames(pcm)))
            await asyncio.sleep(0)

    async def _send(self, chunks: list[bytes]) -> None:
        pace = self.bridge.settings.pace * FRAME_MS / 1000
        for chunk in chunks:
            self.writer.write(frame(AUDIO, chunk))
            await self.writer.drain()
            await asyncio.sleep(pace)

    async def wait_talking(self) -> None:
        if self.is_talking():
            try:
                await self.talking_task
            except asyncio.CancelledError:
                pass

    async def stop_talking(self) -> None:
        if self.is_talking():
            self.talking_task.cancel()
            try:
                await self.talking_task
            except asyncio.CancelledError:
                pass
