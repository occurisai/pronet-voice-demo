"""Whole calls against a running server, the way a caller uses it: over HTTP on localhost.

    python -m evals.calls                  # every case, each on a fresh bank, served on localhost by this script
    python -m evals.calls --dev            # only the tuning half
    python -m evals.calls --bank http      # the same calls through bank/http.py, over mutual TLS to the demo gateway
    python -m evals.calls --copies 2       # two copies of the server sharing Redis, each request going to the other one
    python -m evals.calls --url http://localhost:8000   # against your own running server. Calls then share one bank,
                                                        # so a lockout or a new card from one case carries into the next

Checks read the masked trace, so a case never holds an amount, a reference or a PIN. #pin is filled in from the
made-up customers in bank/generate.py. Writes evals/calls/result.json, which evals.run reports.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import socket
import threading
import time

import httpx
import uvicorn

from bank.generate import PERSONAS
from bank.mock import MockBank

HERE = Path(__file__).parent / "calls"
RESULT = HERE / "result.json"
PASS_MARK = 0.95


@dataclass(frozen=True)
class CallCase:
    group: str
    customer: int
    steps: tuple[str, ...]
    checks: tuple[str, ...]
    held_out: bool
    line: int


def load(path: Path = HERE / "cases.txt", held_out: bool = False) -> list[CallCase]:
    """cases.txt is all for tuning now, because its failures were used to fix things. fresh.txt is all held out."""
    seen: dict[str, int] = defaultdict(int)
    cases = []
    for number, line in enumerate(path.read_text(encoding="utf8").splitlines(), 1):
        if line.startswith("#") or not line.strip():
            continue
        group, customer, steps, checks = (part.strip() for part in line.split("|", 3))
        cases.append(CallCase(group, int(customer), tuple(s.strip() for s in steps.split(";") if s.strip()),
                              tuple(checks.split()), held_out, number))
        seen[group] += 1
    return cases


def pin_of(customer: int) -> str:
    return PERSONAS[customer - 1]["pin"]


def wrong_pin(customer: int) -> str:
    """A four-digit PIN that is certainly not this customer's."""
    right = pin_of(customer)
    return next(p for p in (f"{n:04}" for n in range(10000)) if p != right)


def caller(customer: int) -> str:
    return f"03{customer:09}"


def run_call(client: httpx.Client, case: CallCase) -> tuple[list[dict], list[list[dict]]]:
    """Returns the trace and, for each step, the answers the caller got."""
    started = client.post("/calls", json={"caller_number": caller(case.customer)})
    started.raise_for_status()
    call_id = started.json()["call_id"]
    answers = []
    for step in case.steps:
        if step.startswith("#"):
            key = step[1:]
            digits = pin_of(case.customer) if key == "pin" else wrong_pin(case.customer) if key == "wrong" else key
            response = client.post(f"/calls/{call_id}/keypad", json={"digits": digits})
        else:
            response = client.post(f"/calls/{call_id}/turns", json={"text": step.replace("{pin}", pin_of(case.customer))})
        if response.status_code == 409:  # the call has ended
            break
        response.raise_for_status()
        answers.append([json.loads(line) for line in response.text.splitlines() if line.strip()])
        if answers[-1] and answers[-1][-1].get("ended"):
            break
    trace = client.get(f"/calls/{call_id}/trace").json()
    return trace, answers


def last_turn(trace: list[dict]) -> list[dict]:
    """Trace entries since the caller last spoke or pressed keys."""
    starts = [i for i, e in enumerate(trace) if e["event"] in ("understood", "pin_check", "speech_ignored", "confirmation",
                                                               "menu", "keypad_ignored", "answer")]
    return trace[starts[-1]:] if starts else trace


def check(case: CallCase, trace: list[dict]) -> str:
    """"" if every check holds, otherwise what didn't."""
    ops = {e.get("operation") for e in trace if e["event"] == "bank" and e.get("result") == "ok"}
    if any(e["event"] == "bank" and e.get("operation") == "list_tickets" for e in trace):
        ops.add("list_tickets")
    templates = [e["template"] for e in trace if e["event"] == "reply"]
    last = [e for e in last_turn(trace) if e["event"] == "reply"]
    ended = next((e["outcome"] for e in trace if e["event"] == "call_ended"), "open")
    if ended == "open" and any(e["event"] == "queued" for e in trace):
        ended = "handoff"  # waiting in the queue for a person

    def said(names: list[str], pattern: str) -> bool:
        return any(re.fullmatch(pattern.replace("*", ".*"), n) for n in names)

    problems = []
    for c in case.checks:
        kind, _, value = c.lstrip("!").partition(":")
        if kind == "op":
            ok = value in ops
        elif kind == "t":
            ok = said(templates, value)
        elif kind == "last":
            ok = said([e["template"] for e in last], value)
        elif kind == "end":
            ok = ended == value
        elif kind == "lang":
            ok = bool(last) and (last[-1].get("language") == value or value == "ur" and last[-1].get("language") == "roman_ur")
        else:
            raise ValueError(f"line {case.line}: unknown check {c}")
        if ok == c.startswith("!"):
            problems.append(c)
    if problems:
        return f"failed {' '.join(problems)}; said {', '.join(templates[1:])}; ended {ended}"
    return ""


class FreshServer:
    """A real server on localhost whose bank is made new before each call, so cases don't change each other."""

    def __init__(self, engine=None, bank: str = "mock", copies: int = 1) -> None:
        from server import create_app
        self._copies, self._turn = copies, 0
        if copies > 1:
            from evals.redis_server import start_redis
            from voice.store import RedisStore
            url = start_redis()
            if url is None:
                raise SystemExit("--copies needs redis-server installed")

            def several():
                shared_bank, store = MockBank(), RedisStore(url)
                store._redis.flushdb()
                return [create_app(shared_bank, engine=engine, store=store) for _ in range(copies)]
            self._make = several
        elif bank == "http":
            from evals.http_gateway import TlsGateway
            self._gateway = TlsGateway()
            self._make = lambda: create_app(self._gateway.fresh(), engine=engine)
        else:
            self._make = lambda: create_app(MockBank(), engine=engine)
        self._app = self._make()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        config = uvicorn.Config(self._asgi, host="127.0.0.1", port=self.port, log_level="warning", interface="asgi3")
        self._server = uvicorn.Server(config)
        threading.Thread(target=self._server.run, daemon=True).start()
        while not self._server.started:
            time.sleep(0.05)

    async def _asgi(self, scope, receive, send):
        if self._copies > 1:  # each request goes to the next copy, like a load balancer with no stickiness
            app = self._app[self._turn % self._copies]
            self._turn += 1
            await app(scope, receive, send)
        else:
            await self._app(scope, receive, send)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def reset(self) -> None:
        self._app = self._make()

    def stop(self) -> None:
        self._server.should_exit = True


def score(cases: list[CallCase], url: str | None = None, engine=None, bank: str = "mock", copies: int = 1) -> dict:
    failures = []
    fresh = None if url else FreshServer(engine, bank, copies)
    with httpx.Client(base_url=url or fresh.url, timeout=30) as client:
        for case in cases:
            if fresh:
                fresh.reset()
            trace, _ = run_call(client, case)
            if problem := check(case, trace):
                failures.append(dict(line=case.line, group=case.group, held_out=case.held_out,
                                     steps=" ; ".join(case.steps), problem=problem))
    if fresh:
        fresh.stop()
    held = [c for c in cases if c.held_out]
    held_failed = sum(f["held_out"] for f in failures)
    return dict(total=len(cases), passed=len(cases) - len(failures), held_out=len(held),
                held_out_passed=len(held) - held_failed, pass_mark=PASS_MARK, failures=failures)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", help="a server you started yourself, such as http://localhost:8000")
    parser.add_argument("--dev", action="store_true", help="only the tuning half, and nothing is written")
    parser.add_argument("--bank", choices=("mock", "http"), default="mock")
    parser.add_argument("--copies", type=int, default=1)
    args = parser.parse_args()
    cases = load() + ([] if args.dev else load(HERE / "fresh.txt", held_out=True))
    result = score(cases, args.url, bank=args.bank, copies=args.copies)
    for f in result["failures"]:
        print(f"{'HELD OUT ' if f['held_out'] else ''}line {f['line']} [{f['group']}] {f['steps']}\n    {f['problem']}")
    print(f"{result['passed']}/{result['total']} passed, held out {result['held_out_passed']}/{result['held_out']}")
    if not args.dev:
        name = "result.json" if args.bank == "mock" and args.copies == 1 else \
            "result_http.json" if args.copies == 1 else f"result_{args.copies}_copies.json"
        RESULT.with_name(name).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf8")
    sys.exit(0 if not result["failures"] else 1)


if __name__ == "__main__":
    main()
