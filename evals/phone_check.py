"""Plays one case from evals/phone/cases.txt: a pretend Asterisk calls the phone bridge over a real TCP connection.

The pretend caller's voice is a tone (loud) or quiet noise, and a pretend speech-to-text returns the words the case
says, in order, so the case can tell whether audio was transcribed. The agent's voice is a tone as long as its words.
The caller is customer 1 of bank/generate.py, and #pin is their PIN from there.
"""
from __future__ import annotations

import asyncio
import io
import socket
import threading
import uuid
import wave
from collections import deque

import numpy as np
from fastapi.testclient import TestClient

from bank.generate import PERSONAS
from bank.mock import MockBank
from evals.calls import caller
from phone.audio import FRAME_BYTES
from phone.bridge import AUDIO, DIGIT, HANGUP, ID, PhoneSettings, frame, read_frame

CUSTOMER = PERSONAS[0]
LOUD, QUIET = 6000, 60


def tone(ms: int, amplitude: float, rate: int = 8000) -> bytes:
    t = np.arange(int(rate * ms / 1000)) / rate
    wave_ = amplitude * np.sin(2 * np.pi * 220 * t) + np.random.default_rng(0).normal(0, amplitude * 0.05, t.size)
    return np.clip(wave_, -32768, 32767).astype("<i2").tobytes()


class FakeEars:
    def __init__(self) -> None:
        self.script: deque[str] = deque()
        self.calls = 0

    def transcribe(self, audio: bytes, answer: bool = False) -> list[str]:
        self.calls += 1
        return [self.script.popleft()] if self.script else []


class FakeMouth:
    """A 16 kHz WAV as long as the words, 60 ms a word, so the bridge has to resample it."""

    def speak(self, segments, slow: bool = False):
        words = sum(len(s.spoken.split()) for s in segments)
        samples = (tone(max(words, 1) * 60, 3000, 16000))
        out = io.BytesIO()
        with wave.open(out, "wb") as f:
            f.setnchannels(1), f.setsampwidth(2), f.setframerate(16000)
            f.writeframes(samples)
        return out.getvalue(), {"engine": "fake"}


class Broken(FakeMouth):
    def speak(self, segments, slow: bool = False):
        raise RuntimeError("voice down")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def phone_case(kind: str, steps: str, expected: str) -> str:
    from server import Voice, create_app
    ears = FakeEars()
    parts = [s.strip() for s in steps.split(";")]
    settings = PhoneSettings(silence_ms=700, min_speech_ms=250, barge_in="nobarge" not in parts, barge_ms=300,
                             pin_wait=0.4, pace=1.0 if "slowvoice" in parts else 0,
                             allowed_hosts=frozenset() if "stranger" in parts else frozenset({"127.0.0.1"}))
    voice = Voice(ears, Broken() if "brokenvoice" in parts else FakeMouth())
    app = create_app(MockBank(), voice=voice, phone=settings)
    web = TestClient(app, client=("127.0.0.1", 50000))
    bridge = app.state.phone
    port = free_port()
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    serving = asyncio.run_coroutine_threadsafe(bridge.serve("127.0.0.1", port), loop)

    call_id = str(uuid.uuid4())
    number = next((p[7:] for p in parts if p.startswith("number:")), caller(1))
    if "unannounced" not in parts:
        web.post("/phone/calls", data={"uuid": call_id, "caller": number})
    heard = asyncio.run(asterisk(port, call_id, [p for p in parts if not p.startswith("number:")], ears, web))
    next_step = web.get(f"/phone/calls/{call_id}/next").text
    heard["summary"] = web.get(f"/phone/calls/{call_id}/summary").text
    # This case's own call, fresh from the store (which may be Redis, shared with earlier cases)
    mine = bridge._calls.get(call_id)
    fresh = app.state.store.get(mine.call_id) if mine else None
    trace = (fresh or mine).trace if mine else []
    serving.cancel()
    return check(expected, trace, heard, next_step, ears)


async def asterisk(port: int, call_id: str, steps: list[str], ears: FakeEars, web) -> dict:
    for _ in range(50):
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            break
        except OSError:
            await asyncio.sleep(0.02)
    heard = {"frames": 0, "hung_up": False, "frames_before_barge": None}

    async def listen() -> None:
        try:
            while True:
                kind, payload = await read_frame(reader)
                if kind == AUDIO:
                    heard["frames"] += 1
                elif kind == HANGUP:
                    heard["hung_up"] = True
                    return
        except (asyncio.IncompleteReadError, ConnectionError):
            heard["hung_up"] = True

    listener = asyncio.create_task(listen())
    writer.write(frame(ID, uuid.UUID(call_id).bytes))
    await writer.drain()
    await asyncio.sleep(0.15)

    async def send(pcm: bytes) -> None:
        for i in range(0, len(pcm), FRAME_BYTES):
            if writer.is_closing() or heard["hung_up"]:
                return
            try:
                writer.write(frame(AUDIO, pcm[i:i + FRAME_BYTES].ljust(FRAME_BYTES, b"\0")))
                await writer.drain()
            except ConnectionError:  # the agent ended the call
                return
            await asyncio.sleep(0.001)

    for step in steps:
        if heard["hung_up"]:
            break
        what, _, value = step.partition(":")
        if what == "say":  # words the pretend speech-to-text will return for this stretch of sound
            ears.script.append(value.replace("{pin}", CUSTOMER["pin"]))
            await send(tone(900, LOUD) + tone(900, QUIET))
        elif what == "pause":  # "say" with a pause in the middle
            ears.script.append(value)
            await send(tone(500, LOUD) + tone(450, QUIET) + tone(500, LOUD) + tone(900, QUIET))
        elif what == "cough":
            await send(tone(100, LOUD) + tone(900, QUIET))
        elif what == "noise":
            await send(tone(3000, QUIET * 4))
        elif what == "talkover":  # talk while the agent is still speaking
            heard["frames_before_barge"] = heard["frames"]
            ears.script.append(value)
            await send(tone(900, LOUD) + tone(900, QUIET))
        elif what == "keys":
            for key in value.replace("#pin", CUSTOMER["pin"]):
                try:
                    writer.write(frame(DIGIT, key.encode()))
                    await writer.drain()
                except ConnectionError:
                    break
                await asyncio.sleep(0.05)
        elif what == "wait":
            await asyncio.sleep(float(value))
        elif what == "supervisor":  # a supervisor takes the call and types words for the agent's voice to say
            call = web.app.state.phone._calls[call_id].call_id
            web.post(f"/calls/{call}/takeover")
            heard["frames_before_supervisor"] = heard["frames"]
            web.post(f"/calls/{call}/say", json={"text": value})
            await asyncio.sleep(0.6)
            heard["supervisor_spoke"] = heard["frames"] > heard["frames_before_supervisor"]
        elif what == "hangup":
            try:
                writer.write(frame(HANGUP))
                await writer.drain()
            except ConnectionError:
                pass
            break
        await asyncio.sleep(0.4)
    try:
        await asyncio.wait_for(listener, 3)
    except asyncio.TimeoutError:
        listener.cancel()
    writer.close()
    return heard


def check(expected: str, trace: list[dict], heard: dict, next_step: str, ears: FakeEars) -> str:
    ops = {e.get("operation") for e in trace if e["event"] == "bank" and e.get("result") == "ok"}
    templates = [e["template"] for e in trace if e["event"] == "reply"]
    ended = next((e["outcome"] for e in trace if e["event"] == "call_ended"), "open")
    problems = []
    for c in expected.split():
        kind, _, value = c.lstrip("!").partition(":")
        match kind:
            case "op":
                ok = value in ops
            case "t":
                ok = value in templates
            case "end":
                ok = ended == value
            case "next":
                ok = next_step == value
            case "stt":
                ok = ears.calls == int(value)
            case "barge":
                ok = any(e["event"] == "phone" and e.get("what") == "barge_in" for e in trace)
            case "supervisor":
                ok = heard.get("supervisor_spoke", False)
            case "summary":  # summary:WORD, the summary for the queue holds WORD
                ok = value.replace("_", " ").lower() in heard.get("summary", "").lower()
            case "spoke":
                ok = heard["frames"] > 0
            case _:
                raise ValueError(f"unknown check {c}")
        if ok == c.startswith("!"):
            problems.append(c)
    if problems:
        return f"failed {' '.join(problems)}; said {', '.join(templates)}; ended {ended}; next {next_step}; stt {ears.calls}"
    return ""
