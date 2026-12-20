"""The supervisor page: live calls with one-click takeover, scored calls, analytics and savings.

Everything here needs a login (auth.py). Without logins in .env it answers only on this computer.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Form, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse, Response

from auth import COOKIE, Logins
from pydantic import BaseModel, Field

from voice.insights import WHY_A_PERSON, Costs, analytics, savings, summary
from voice.orchestrator import Call, Event, Orchestrator, Step
from voice.quality import checks
from voice.replies import REPLIES

PAGE = Path(__file__).with_name("static") / "supervisor.html"
LOGIN_PAGE = Path(__file__).with_name("static") / "login.html"
PAST = Path(__file__).with_name("bank") / "past_calls.jsonl"  # made up, see evals/make_calls.py
QUIET = timedelta(minutes=10)  # a call with no news for this long has been left


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=300)


@cache
def past_calls() -> list[dict]:
    if not PAST.exists():
        return []
    calls = [json.loads(line) for line in PAST.read_text(encoding="utf8").splitlines()]
    rows = [{"id": c["id"], "made_up": True, "trace": c["trace"], **summary(c["trace"])} for c in calls]
    return sorted(rows, key=lambda r: r["started"], reverse=True)


def describe(e: dict) -> tuple[str, str] | None:
    """(who, what they said or did). Amounts and names show as dots, because only the sentence is in the trace."""
    match e["event"]:
        case "reply":
            sentence = REPLIES[e["template"]]
            return "agent", re.sub(r"\{\w+\}", "•••", sentence.get("en") or sentence["roman"])  # the greeting has no English
        case "understood":
            return "caller", e["sent_to_engine"] or "(nothing heard)"
        case "confirmation":
            return "caller", {"yes": "Yes", "no": "No"}.get(e["answer"], "(unclear yes or no)")
        case "told_person":
            return "caller", e["text"] or "(nothing heard)"
        case "person_said":
            return "person", e["text"]
        case "pin_check":
            return "note", {"verified": "PIN correct", "wrong": f"Wrong PIN, {e.get('tries_left')} tries left",
                            "locked": "Locked after three wrong PINs"}.get(e["result"], "PIN not 4 digits")
        case "distress":
            return "alert", "The caller sounds upset"
        case "bank" if e.get("result") in ("unavailable", "failed"):
            return "alert", "The bank system didn't answer"
        case "queued":
            return "alert", "Waiting for a person"
        case "told_queue":
            return "caller", e["text"] or "(nothing heard)"
        case "taken_over":
            return "note", "A supervisor took the call"
        case "handed_back":
            return "note", "The agent has the call again"
        case "call_ended":
            return "note", f"Call ended: {e['outcome'].replace('_', ' ')}"
    return None


def attention(call: Call) -> list[str]:
    """Why a supervisor should look at this call."""
    why = ["Waiting for a person"] if call.step is Step.waiting else []
    why += ["Upset"] if call.distressed else []
    why += ["Not understood"] if call.unclear >= 2 else []
    if any(e["event"] == "pin_check" and e["result"] == "wrong" for e in call.trace) and call.step is Step.pin:
        why.append("Wrong PIN")
    return why


def card(call: Call) -> dict:
    trace = list(call.trace)
    lines = [{"at": e["at"], "who": said[0], "text": said[1]} for e in trace if (said := describe(e))]
    reason = next((e["reason"] for e in reversed(trace) if e["event"] == "queued"), None)
    return {"call_id": call.call_id, "caller": trace[0]["caller"], "started": trace[0]["at"], "step": call.step.value,
            "language": call.language, "attention": attention(call), "lines": lines,
            "waiting_since": call.waiting_since if call.step is Step.waiting else None,
            "why": WHY_A_PERSON.get(reason) if call.step is Step.waiting else None}


def queue_first(cards: list[dict]) -> list[dict]:
    """Callers waiting for a person come first, longest wait first. Then the other calls, newest first."""
    waiting = sorted((c for c in cards if c["waiting_since"]), key=lambda c: c["waiting_since"])
    return waiting + sorted((c for c in cards if not c["waiting_since"]), key=lambda c: c["started"], reverse=True)


def add_desk(app: FastAPI, agent: Orchestrator, calls, find: Callable[[str], Call],
             show: Callable[[Call, Event], dict], logins: Logins | None = None) -> None:
    """`calls` is the call store (voice/store.py): this process, or Redis shared by several copies."""
    on = agent.features
    logins = logins or Logins.from_env()

    def signed_in(request: Request) -> None:
        if not logins.allowed(request.cookies.get(COOKIE), request.client and request.client.host):
            raise HTTPException(401, "please sign in" if logins.on else "the supervisor page only opens on this computer")
    guard = [Depends(signed_in)]

    @app.get("/login", include_in_schema=False)
    def login_page():
        return FileResponse(LOGIN_PAGE)

    @app.post("/login", include_in_schema=False)
    def login(request: Request, name: str = Form(max_length=64), password: str = Form(max_length=256),
              next: str = Form("/supervisor", max_length=20)):
        cookie = logins.check(name, password) if logins.on else None
        if cookie is None:
            return RedirectResponse("/login?failed=1", 303)
        # Only our own two pages, so a link can't send someone elsewhere after they sign in.
        answer = RedirectResponse(next if next in ("/", "/supervisor") else "/supervisor", 303)
        # Behind Caddy the app sees plain HTTP, so a public DEMO_DOMAIN also means a secure cookie.
        secure = request.url.scheme == "https" or os.getenv("DEMO_DOMAIN", "localhost") not in ("", "localhost")
        answer.set_cookie(COOKIE, cookie, max_age=int(logins.hours * 3600), httponly=True, samesite="strict",
                          secure=secure)
        return answer

    @app.post("/logout", include_in_schema=False)
    def logout():
        answer = RedirectResponse("/login", 303)
        answer.delete_cookie(COOKIE)
        return answer

    def all_calls() -> list[Call]:
        return calls.all()

    async def follow(socket: WebSocket, news: Callable[[], object], supervisor: bool = False) -> bool:
        """Send `news()` whenever it changes, until the page closes. False if the page wasn't let in.

        shortcut: it looks 4 times a second, use a message queue for more than a few dozen calls at once."""
        # A page from another site could otherwise open this, because browsers allow that for WebSockets.
        if urlsplit(socket.headers.get("origin", "")).netloc != socket.headers.get("host"):
            await socket.close(1008)
            return False
        if supervisor and not logins.allowed(socket.cookies.get(COOKIE), socket.client and socket.client.host):
            await socket.close(1008)
            return False
        await socket.accept()
        sent = None
        listening = asyncio.create_task(socket.receive_text())
        try:
            while not listening.done():
                if (now := news()) and now != sent:
                    await socket.send_json(now)
                    sent = now
                await asyncio.wait({listening}, timeout=0.25)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            listening.cancel()
            await asyncio.gather(listening, return_exceptions=True)
        return True

    @app.websocket("/calls/{call_id}/live")
    async def caller_line(socket: WebSocket, call_id: str):
        """What a supervisor says reaches the caller's page here. Closing it hangs up."""
        call = calls.get(call_id)
        needs_login = logins.on and os.getenv("OPEN_CALL_PAGE") != "1"
        if call is None or needs_login and logins.who(socket.cookies.get(COOKIE)) is None:
            await socket.close(1008)
            return
        told = 0

        def new_lines() -> dict | None:
            nonlocal told, call
            if calls.shared:  # another copy may have added lines
                call = calls.get(call_id) or call
            lines = call.outbox[told:]
            told += len(lines)
            return {"upto": told, "lines": lines} if lines else None
        if await follow(socket, new_lines):
            def hang_up() -> None:
                with calls.hold(call_id):
                    fresh = calls.get(call_id) or call
                    agent.hang_up(fresh)
                    calls.put(fresh)
            await run_in_threadpool(hang_up)

    if on.takeover:
        def live() -> dict:
            since = (datetime.now(timezone.utc) - QUIET).isoformat()
            # A caller waiting for a person stays on the list however long they wait.
            return {"calls": queue_first([card(c) for c in all_calls() if c.step is Step.waiting
                                          or c.step is not Step.ended and c.trace[-1]["at"] > since])}

        @app.websocket("/supervisor/live")
        async def live_calls(socket: WebSocket):
            await follow(socket, live, supervisor=True)

        def tell(call_id: str, act: Callable[[Call], Event]) -> dict:
            """The call held across every copy, changed, and saved."""
            with calls.hold(call_id):
                call = find(call_id)
                call.outbox.append(show(call, act(call)))
                calls.put(call)
                return {"step": call.step.value}

        @app.post("/calls/{call_id}/takeover", dependencies=guard)
        def takeover(call_id: str):
            return tell(call_id, agent.take_over)

        @app.post("/calls/{call_id}/say", dependencies=guard)
        def say(call_id: str, body: Message):
            return tell(call_id, lambda call: agent.person_says(call, body.text))

        @app.post("/calls/{call_id}/handback", dependencies=guard)
        def handback(call_id: str):
            return tell(call_id, agent.hand_back)

    def finished() -> list[dict]:
        own = [{"id": c.call_id, "made_up": False, "trace": t, **summary(t)}
               for c in all_calls() if c.step is Step.ended and (t := list(c.trace))]
        return own[::-1] + past_calls()

    @app.get("/supervisor", include_in_schema=False)
    def page(request: Request) -> Response:
        if not logins.allowed(request.cookies.get(COOKIE), request.client and request.client.host):
            if logins.on:
                return RedirectResponse("/login", 303)
            raise HTTPException(403, "the supervisor page only opens on this computer until logins are set in .env")
        return FileResponse(PAGE)

    @app.get("/desk", dependencies=guard)
    def what_is_on():
        return {"takeover": on.takeover, "quality": on.quality, "analytics": on.analytics, "savings": on.savings,
                "ready": on.ready, "costs": Costs()}

    if on.quality:
        @app.get("/desk/calls", dependencies=guard)
        def scored(problems: bool = False, limit: int = 60):
            rows = [r for r in finished() if r["failed"] or not problems]
            return {"total": len(rows), "calls": [{k: v for k, v in r.items() if k != "trace"} for r in rows[:max(0, limit)]]}

        @app.get("/desk/calls/{call_id}", dependencies=guard)
        def one(call_id: str):
            row = next((r for r in finished() if r["id"] == call_id), None)
            if row is None:
                raise HTTPException(404, "no such call")
            return {"checks": [{"name": c.name, "rule": c.rule, "passed": c.passed} for c in checks(row["trace"])],
                    "lines": [{"at": e["at"], "who": said[0], "text": said[1]} for e in row["trace"] if (said := describe(e))]}

    if on.analytics:
        @app.get("/desk/analytics", dependencies=guard)
        def numbers():
            rows = finished()
            return {"made_up": sum(r["made_up"] for r in rows), "real": sum(not r["made_up"] for r in rows), **analytics(rows)}

    if on.savings:
        @app.post("/desk/savings", dependencies=guard)
        def money(costs: Costs):
            return savings(costs)
