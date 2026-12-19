"""Pronet voice agent demo, text in and text out.

    python server.py      # http://localhost:8000/docs
"""
from __future__ import annotations

import logging
import os
import threading

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from bank.mock import MockBank
from voice.engines import Barrier, make_engine
from voice.orchestrator import Call, CallEnded, Orchestrator, Step
from voice.redactor import Redactor

MAX_CALLS = 500


class Start(BaseModel):
    caller_number: str = Field(pattern=r"^03[0-9]{9}$")


class Turn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class Keypad(BaseModel):
    digits: str = Field(max_length=16)


def build_orchestrator(bank: MockBank) -> Orchestrator:
    return Orchestrator(bank, Barrier(Redactor(bank.customer_names()), make_engine()))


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

    def view(call: Call, reply: str) -> dict:
        return {"call_id": call.call_id, "reply": reply, "language": call.language,
                "step": call.step.value, "ended": call.step is Step.ended}

    @app.exception_handler(RequestValidationError)
    def invalid(_, exc: RequestValidationError):
        # FastAPI's default echoes the input, which could be a PIN.
        return JSONResponse({"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]}, 422)

    @app.exception_handler(CallEnded)
    def ended(_, exc: CallEnded):
        return JSONResponse({"detail": "this call has ended"}, 409)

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
        return view(call, reply)

    @app.post("/calls/{call_id}/turns")
    def turn(call_id: str, body: Turn):
        call = find(call_id)
        return view(call, agent.turn(call, body.text))

    @app.post("/calls/{call_id}/keypad")
    def keypad(call_id: str, body: Keypad):
        call = find(call_id)
        return view(call, agent.keypad(call, body.digits))

    @app.get("/calls/{call_id}/trace")
    def trace(call_id: str):
        return find(call_id).trace

    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    uvicorn.run(create_app(), host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))
