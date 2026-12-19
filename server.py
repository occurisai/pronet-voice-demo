"""Pronet voice agent demo, text in and text out.

    python server.py      # http://localhost:8000/docs
"""
from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Iterator
from dataclasses import asdict

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from bank.mock import MockBank
from voice.engines import Barrier, make_engine
from voice.orchestrator import Call, CallBusy, CallEnded, Event, Orchestrator, Step
from voice.redactor import Redactor
from voice.replies import Speaker, plain

MAX_CALLS = 500


class Start(BaseModel):
    caller_number: str = Field(pattern=r"^03[0-9]{9}$")


class Turn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class Keypad(BaseModel):
    digits: str = Field(max_length=16)


def build_orchestrator(bank: MockBank) -> Orchestrator:
    speaker = Speaker(bank_name=os.getenv("BANK_NAME") or "Demo Bank",
                      agent_name=os.getenv("AGENT_NAME") or "Ayesha",
                      number_style=os.getenv("NUMBER_STYLE") or "lakh")
    return Orchestrator(bank, Barrier(Redactor(bank.customer_names()), make_engine()), speaker)


def view(call: Call, event: Event) -> dict:
    return {"type": event.kind, "call_id": call.call_id, "text": plain(event.segments),
            "text_roman": plain(event.segments, roman=True), "segments": [asdict(s) for s in event.segments], "language": call.language,
            "step": call.step.value, "ended": call.step is Step.ended}


def stream(call: Call, events: Iterator[Event]) -> StreamingResponse:
    """One JSON object per line, sent as it happens, so a filler can play while the bank is asked."""
    first = next(events)  # raises CallEnded or CallBusy while a proper status code is still possible

    def lines() -> Iterator[str]:
        yield json.dumps(view(call, first), ensure_ascii=False) + "\n"
        for event in events:
            yield json.dumps(view(call, event), ensure_ascii=False) + "\n"
    return StreamingResponse(lines(), media_type="application/x-ndjson")


def create_app(bank: MockBank | None = None) -> FastAPI:
    app = FastAPI(title="Pronet voice agent demo")
    agent = build_orchestrator(bank or MockBank(outage=os.getenv("MOCK_BANK_DOWN") == "1"))
    # shortcut: calls live in this process and the oldest go first, use Redis before running two copies
    calls: dict[str, Call] = {}
    calls_lock = threading.Lock()

    def find(call_id: str) -> Call:
        call = calls.get(call_id)
        if call is None:
            raise HTTPException(404, "no such call")
        return call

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

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.post("/calls", status_code=201)
    def start(body: Start):
        call, reply = agent.start(body.caller_number)
        with calls_lock:
            while len(calls) >= MAX_CALLS:
                calls.pop(next(iter(calls)))
            calls[call.call_id] = call
        return view(call, Event("reply", reply))

    @app.post("/calls/{call_id}/turns")
    def turn(call_id: str, body: Turn):
        call = find(call_id)
        return stream(call, agent.turn(call, body.text))

    @app.post("/calls/{call_id}/keypad")
    def keypad(call_id: str, body: Keypad):
        call = find(call_id)
        return stream(call, agent.keypad(call, body.digits))

    @app.get("/calls/{call_id}/trace")
    def trace(call_id: str):
        return find(call_id).trace

    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    uvicorn.run(create_app(), host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))
