"""Pronet voice agent demo: the call page and its API.

    python server.py      # http://localhost:8000
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from auth import COOKIE, Logins
from bank.guard import GuardedBank
from bank.mock import MockBank
from desk import add_desk
from phone.bridge import PhoneBridge, PhoneSettings
from voice.azure import AzureVoice, load_env
from voice.engines import Barrier, IntentEngine, make_engine
from voice.care import Sound, measure
from voice.features import Features, load_features
from voice.meaning import MeaningEngine
from voice.orchestrator import Call, CallBusy, CallEnded, Event, Orchestrator, Step
from voice.redactor import Redactor
from voice.replies import Segment, Speaker, plain
from voice.store import make_store
from voice.speech import URDU_EARS, MmsVoice, SpeechToText, TextToSpeech, Whisper, as_wav, decode

MAX_RECORDING = 2_000_000  # bytes, over a minute of speech
PAGE = Path(__file__).with_name("static") / "index.html"
log = logging.getLogger("server")


@dataclass(frozen=True)
class Voice:
    stt: SpeechToText
    tts: TextToSpeech


class Start(BaseModel):
    caller_number: str = Field(pattern=r"^03[0-9]{9}$")
    speak: bool = False  # include audio in the answer
    elderly: bool = False  # slower speech and more patience
    save: bool = False  # keep the recordings and the masked trace, if this server allows it


class Turn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    speak: bool = False


class Keypad(BaseModel):
    digits: str = Field(max_length=16)
    speak: bool = False


def make_bank():
    """BANK=http calls a real core banking API (bank/http.py); anything else is the made-up demo bank."""
    if os.getenv("BANK") == "http":
        from bank.http import HttpBank
        return HttpBank.from_env()
    return MockBank(outage=os.getenv("MOCK_BANK_DOWN") == "1")


def build_orchestrator(bank: MockBank, engine: IntentEngine | None = None,
                       features: Features | None = None) -> Orchestrator:
    features = features or load_features()
    speaker = Speaker(bank_name=os.getenv("BANK_NAME") or "Demo Bank",
                      agent_name=os.getenv("AGENT_NAME") or "Ayesha",
                      number_style=os.getenv("NUMBER_STYLE") or "lakh")
    return Orchestrator(GuardedBank.from_env(bank), Barrier(Redactor(bank.customer_names()), engine or make_engine(), features.several_requests),
                        speaker, features)


def view(call: Call, event: Event, voice: Voice | None = None) -> dict:
    out = {"type": event.kind, "call_id": call.call_id, "text": plain(event.segments),
           "text_roman": plain(event.segments, roman=True), "segments": [asdict(s) for s in event.segments],
           "language": call.language, "step": call.step.value, "ended": call.step is Step.ended}
    if voice and event.segments:
        out["audio"] = say_aloud(call, event.segments, voice.tts)
    return out


def say_aloud(call: Call, segments: list[Segment], tts: TextToSpeech) -> str | None:
    """A WAV file in base64. Without it the page still shows the text."""
    started = time.perf_counter()
    try:
        audio, details = tts.speak(segments, call.slow)
    except Exception as e:  # noqa: BLE001 - a broken voice must not end the call
        call.log("error", error=f"text_to_speech:{type(e).__name__}")
        return None
    call.log("text_to_speech", ms=round((time.perf_counter() - started) * 1000), **details)
    return base64.b64encode(audio).decode()


def listen(call: Call, recording: bytes, stt: SpeechToText) -> list[str]:
    if call.step is Step.pin:
        return []  # anything said here may be a PIN, so it isn't even transcribed
    started = time.perf_counter()
    try:
        readings = stt.transcribe(recording, answer=call.step is Step.confirm_block)
    except Exception as e:  # noqa: BLE001 - treated like a caller who wasn't understood
        call.log("error", error=f"speech_to_text:{type(e).__name__}")
        return []
    call.log("speech_to_text", ms=round((time.perf_counter() - started) * 1000))
    return [text[:500] for text in readings]


def sound_of(recording: bytes) -> Sound | None:
    try:
        return measure(decode(recording))
    except Exception:  # noqa: BLE001 - only a hint, so the call goes on without it
        return None


def stream(call: Call, events: Iterator[Event], voice: Voice | None, heard: str | None = None,
           done: Callable[[Call], None] = lambda call: None, after: Callable[[], None] = lambda: None) -> StreamingResponse:
    """One JSON object per line, sent as it happens, so a filler can play while the bank is asked.
    `after` runs once the answer is over, however it ends, to free the call for its next turn."""
    try:
        first = next(events)  # raises CallEnded or CallBusy while a proper status code is still possible
    except BaseException:
        after()
        raise

    def lines() -> Iterator[str]:
        if heard is not None:
            yield json.dumps({"type": "heard", "text": heard}, ensure_ascii=False) + "\n"
        try:
            yield json.dumps(view(call, first, voice), ensure_ascii=False) + "\n"
            for event in events:
                yield json.dumps(view(call, event, voice), ensure_ascii=False) + "\n"
            done(call)
        finally:
            after()
    return StreamingResponse(lines(), media_type="application/x-ndjson")


def create_app(bank: MockBank | None = None, voice: Voice | None = None,
               engine: IntentEngine | None = None, save_in: Path | None = None, logins: Logins | None = None,
               phone: PhoneSettings | None = None, store=None) -> FastAPI:
    """With `save_in`, a caller who ticks the box has their recordings kept there. Only evals.record passes it."""
    app = FastAPI(title="Pronet voice agent demo")
    logins = logins or Logins.from_env()
    # Once logins are set (a server others can reach), the call page needs one too, unless OPEN_CALL_PAGE=1.
    call_page_login = logins.on and os.getenv("OPEN_CALL_PAGE") != "1"

    def caller_signed_in(request: Request) -> None:
        if call_page_login and logins.who(request.cookies.get(COOKIE)) is None:
            raise HTTPException(401, "please sign in")
    guard = [Depends(caller_signed_in)]
    app.state.call_page_login = call_page_login
    agent = build_orchestrator(bank or make_bank(), engine)
    # In this process by default; in Redis with REDIS_URL, so several copies can run (voice/store.py).
    calls = store or make_store()
    app.state.store = calls
    folders: dict[str, Path] = {}  # calls being saved

    def save_recording(call: Call, recording: bytes) -> None:
        if not (folder := folders.get(call.call_id)):
            return
        name = f"turn-{len(list(folder.glob('*.wav'))) + 1:02}.wav"
        try:
            (folder / name).write_bytes(as_wav(decode(recording)))
            call.log("recording_saved", file=name)
        except Exception as e:  # noqa: BLE001 - saving must never break the call
            call.log("error", error=f"save_recording:{type(e).__name__}")

    def save_trace(call: Call) -> None:
        if folder := folders.get(call.call_id):
            try:
                (folder / "trace.json").write_text(json.dumps(call.trace, ensure_ascii=False, indent=1), encoding="utf8")
            except OSError as e:
                log.warning("The trace of a saved call couldn't be written: %s", type(e).__name__)

    def find(call_id: str) -> Call:
        call = calls.get(call_id)
        if call is None:
            raise HTTPException(404, "no such call")
        return call

    def turn_with(call_id: str, act: Callable[[Call], Iterator[Event]], speak: Voice | None,
                  heard: Callable[[Call], str | None] = lambda call: None, before: Callable[[Call], None] = lambda call: None):
        """One turn: the call held across every copy, loaded fresh, answered, saved, then let go."""
        held = ExitStack()
        held.enter_context(calls.hold(call_id))
        try:
            call = find(call_id)
            before(call)
            events = act(call)
            said = heard(call)
        except BaseException:
            held.close()
            raise

        def finished(call: Call) -> None:
            save_trace(call)
            calls.put(call)
        return stream(call, events, speak, heard=said, done=finished, after=held.close)

    def voice_if(wanted: bool) -> Voice | None:
        return voice if wanted else None

    @app.exception_handler(RequestValidationError)
    def invalid(_, exc: RequestValidationError):
        # FastAPI's default echoes the input, which could be a PIN.
        return JSONResponse({"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]}, 422)

    @app.exception_handler(CallEnded)
    def ended(_, exc: CallEnded):
        return JSONResponse({"detail": "this call has ended"}, 409)

    @app.exception_handler(CallBusy)
    def busy(_, exc: CallBusy):
        return JSONResponse({"detail": "still answering the previous turn"}, 409)

    @app.get("/", include_in_schema=False)
    def page(request: Request) -> Response:
        if call_page_login and logins.who(request.cookies.get(COOKIE)) is None:
            return RedirectResponse("/login?next=/", 303)
        return FileResponse(PAGE)

    @app.get("/health")
    def health():
        return {"ok": True, "voice": voice is not None, "ready": agent.features.ready,
                "accessibility": agent.features.accessibility, "can_save": save_in is not None}

    @app.post("/calls", status_code=201, dependencies=guard)
    def start(body: Start):
        call, reply = agent.start(body.caller_number, body.elderly)
        calls.put(call)
        if body.save and save_in:
            folder = save_in / f"{datetime.now():%Y-%m-%d_%H-%M-%S}_{call.call_id[:4]}"
            folder.mkdir(parents=True)
            folders[call.call_id] = folder
        return view(call, Event("reply", reply), voice_if(body.speak))

    @app.post("/calls/{call_id}/turns", dependencies=guard)
    def turn(call_id: str, body: Turn):
        return turn_with(call_id, lambda call: agent.turn(call, body.text), voice_if(body.speak))

    @app.post("/calls/{call_id}/audio", dependencies=guard)
    async def audio(call_id: str, request: Request):
        """The body is the recording itself, in any common audio format. The answer is always spoken."""
        call = find(call_id)
        if voice is None:
            raise HTTPException(503, "voice is switched off")
        recording = bytearray()
        async for chunk in request.stream():
            recording += chunk
            if len(recording) > MAX_RECORDING:
                raise HTTPException(413, "recording is too long")

        def answer() -> StreamingResponse:
            readings: list[str] = []

            def first(call: Call) -> None:
                if call.step is Step.ended:
                    raise CallEnded
                if call.step is not Step.pin:  # a PIN said aloud is never kept
                    save_recording(call, bytes(recording))
                readings.extend(listen(call, bytes(recording), voice.stt))
                if readings:
                    agent.hear(call, sound_of(bytes(recording)))
            return turn_with(call_id, lambda call: agent.turn(call, *readings), voice,
                             heard=lambda call: readings[0] if readings else "", before=first)
        return await run_in_threadpool(answer)

    @app.post("/calls/{call_id}/keypad", dependencies=guard)
    def keypad(call_id: str, body: Keypad):
        return turn_with(call_id, lambda call: agent.keypad(call, body.digits), voice_if(body.speak))

    @app.get("/calls/{call_id}/trace", dependencies=guard)
    def trace(call_id: str):
        return find(call_id).trace

    add_desk(app, agent, calls, find, lambda call, event: view(call, event, voice), logins)
    add_phone(app, agent, calls, voice, phone)
    return app


def add_phone(app: FastAPI, agent: Orchestrator, calls, voice: Voice | None, settings: PhoneSettings | None) -> None:
    """Real phone calls through Asterisk (phone/bridge.py). Off unless PHONE_PORT is set, or a test passes settings."""
    port = os.getenv("PHONE_PORT")
    if settings is None and not port:
        return
    settings = settings or PhoneSettings.from_env()

    def speak(call: Call, segments) -> bytes:
        if voice is None:
            raise RuntimeError("a phone line needs the voice switched on")
        audio, details = voice.tts.speak(segments, call.slow)
        call.log("text_to_speech", **details)
        return audio

    def hear(call: Call, recording: bytes):
        readings = listen(call, recording, voice.stt)  # nothing is transcribed while the PIN is asked
        if readings:
            agent.hear(call, sound_of(recording))
        return agent.turn(call, *readings)

    bridge = PhoneBridge(agent, calls, speak, hear, agent.keypad, settings)
    app.state.phone = bridge
    app.state.phone_calls = calls.all

    def from_asterisk(request: Request) -> None:
        if (request.client and request.client.host) not in settings.allowed_hosts:
            raise HTTPException(403, "only the phone system may call this")

    @app.post("/phone/calls", include_in_schema=False, dependencies=[Depends(from_asterisk)])
    def expect(uuid: str = Form(max_length=36), caller: str = Form(max_length=32)):
        return PlainTextResponse("ok" if bridge.expect(uuid, caller) else "ivr")

    @app.get("/phone/calls/{call_id}/next", include_in_schema=False, dependencies=[Depends(from_asterisk)])
    def next_step(call_id: str):
        return PlainTextResponse(bridge.next_step(call_id))

    @app.get("/phone/calls/{call_id}/summary", include_in_schema=False, dependencies=[Depends(from_asterisk)])
    def call_summary(call_id: str):
        """A masked line for the bank's agent, to show when the call reaches them from the queue."""
        return PlainTextResponse(bridge.summary(call_id))

    if port:
        host = os.getenv("PHONE_HOST") or "127.0.0.1"
        threading.Thread(target=lambda: asyncio.run(bridge.serve(host, int(port))), daemon=True, name="phone").start()
        log.info("Phone line listening on %s:%s for Asterisk AudioSocket", host, port)


def load_voice() -> Voice:
    log.info("Loading the voices. The first start downloads them and takes a few minutes.")
    tts = MmsVoice()
    tts.warm_up()
    if (provider := os.getenv("TTS_PROVIDER") or "azure") == "azure":
        key, region = os.getenv("AZURE_SPEECH_KEY") or "", os.getenv("AZURE_SPEECH_REGION") or ""
        if not (key and region):
            log.warning("No Azure key in .env, so the MMS voice speaks.")
        tts = AzureVoice(key, region, tts)
    elif provider != "mms":
        raise ValueError("TTS_PROVIDER must be azure or mms")
    stt = Whisper(os.getenv("WHISPER_SIZE") or "small", second=Whisper(URDU_EARS))
    stt.warm_up()
    return Voice(stt, tts)


if __name__ == "__main__":
    load_env()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    host, port = os.getenv("HOST", "127.0.0.1"), int(os.getenv("PORT", "8000"))
    if host not in ("127.0.0.1", "localhost", "::1") and not os.getenv("SUPERVISOR_LOGINS"):
        log.warning("HOST=%s lets other computers in, but there are no logins: the supervisor page stays closed to them "
                    "and the call page is open to anyone. Set SUPERVISOR_LOGINS in .env.", host)
    speech = os.getenv("VOICE", "1") == "1"  # both need requirements-voice.txt
    ready = create_app(voice=load_voice() if speech else None, engine=MeaningEngine() if speech else None)
    log.info("Ready: http://localhost:%s", port)
    uvicorn.run(ready, host=host, port=port)
