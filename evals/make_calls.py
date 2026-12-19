"""Makes bank/past_calls.jsonl: 500 made-up calls for the supervisor page.

    python -m evals.make_calls      # about a minute

The agent really answers each call, so the masked traces are genuine. The callers, what they ask, how often and when are
all INVENTED, so charts made from them show what the page can do and say nothing about a real bank.
"""
from __future__ import annotations

import json
import random
import re
from datetime import datetime, timedelta, timezone

import bank.mock
from desk import PAST
from server import build_orchestrator
from voice.features import Features
from voice.meaning import read_examples
from voice.orchestrator import Step

from .run import engine

CALLS, SEED = 500, 2026
LAST_DAY = datetime(2026, 12, 18, tzinfo=timezone.utc)
# What callers do, and how many in 100 do it. Invented.
MIX = {"balance": 33, "transactions": 15, "card_block": 11, "replacement_card": 7, "ticket": 4, "several": 8, "wrong pin": 5,
       "locked": 2, "upset": 4, "person": 4, "unknown": 5, "outage": 1, "hung up": 1}
# The customers in demo-accounts.md
CALLERS = [(f"03{n:09}", pin) for n, pin in enumerate(
    ["4821", "7305", "1968", "6240", "3517", "5182", "2746", "8093", "6471", "9356"], 1)]
YES, NO, BYE = ["yes", "haan ji", "ہاں جی"], ["no", "nahi", "جی نہیں"], ["no, thank you", "nahi shukriya", "نہیں شکریہ"]
SAID = {
    "ticket": ["what is the status of my complaint", "meri complaint ka kya hua", "میری شکایت کا کیا بنا"],
    "several": ["tell me my balance and recent transactions", "mera balance aur transactions batao",
                "block my card and tell me my balance"],
    "upset": ["this is ridiculous, I am so angry with this bank", "main bohat pareshan hoon, meri madad karein"],
    "person": ["I want to talk to a person", "mujhe kisi insaan se baat karni hai"],
    "unknown": ["how do I get a car loan", "mujhe ghar ka qarza chahiye", "what are your branch timings"],
}


def main() -> None:
    dice = random.Random(SEED)
    phrases: dict[str, list[str]] = {}
    for label, text in read_examples():
        phrases.setdefault(label, []).append(text)
    with open(PAST, "w", encoding="utf8", newline="\n") as f:
        for n in range(CALLS):
            kind = dice.choices(list(MIX), list(MIX.values()))[0]
            trace = one_call(dice, kind, phrases, *dice.choice(CALLERS))
            f.write(json.dumps({"id": f"past{n + 1:03}", "trace": trace}, ensure_ascii=False) + "\n")
    print(f"{CALLS} made-up calls in {PAST}")


def one_call(dice: random.Random, kind: str, phrases: dict[str, list[str]], number: str, pin: str) -> list[dict]:
    """The caller answers whatever the agent asks for, until the call ends."""
    bank_ = bank.mock.MockBank(outage=kind == "outage")
    agent = build_orchestrator(bank_, engine(), Features())
    call, _ = agent.start(number)
    asked = {"wrong pin": "balance", "locked": "balance", "outage": "balance", "hung up": "balance"}.get(kind, kind)
    pins = {"wrong pin": ["0000", pin], "locked": ["0000", "1111", "2222"]}.get(kind, [pin])
    list(agent.turn(call, dice.choice(SAID.get(asked) or phrases[asked])))
    for _ in range(12):
        if call.step is Step.ended:
            break
        if call.step is Step.pin:
            if kind == "hung up":
                agent.hang_up(call)
                break
            list(agent.keypad(call, pins.pop(0) if pins else pin))
        elif call.step is Step.confirm_block:
            list(agent.turn(call, dice.choice(YES if dice.random() < 0.85 else NO)))
        elif call.step is Step.anything_else:
            list(agent.turn(call, dice.choice(YES if call.offer and dice.random() < 0.35 else BYE)))
        else:
            list(agent.turn(call, dice.choice(SAID.get(asked) or phrases[asked])))
    if call.step is not Step.ended:
        agent.hang_up(call)
    return timed(dice, call.trace)


def timed(dice: random.Random, trace: list[dict]) -> list[dict]:
    """Put the call on an invented day, with invented pauses, and give it repeatable reference numbers."""
    day = LAST_DAY - timedelta(days=dice.choices(range(30), [2 if (LAST_DAY - timedelta(days=d)).weekday() < 5 else 1 for d in range(30)])[0])
    now = day + timedelta(hours=dice.triangular(3, 17, 6), seconds=dice.randrange(60))  # 8 am to 10 pm in Pakistan
    out = []
    for e in trace:
        if e["event"] in ("understood", "pin_check", "confirmation"):
            now += timedelta(seconds=dice.uniform(6, 16))  # the agent speaks, then the caller does
        elif e["event"] in ("bank", "filler"):
            now += timedelta(seconds=dice.uniform(0.3, 1.5))
        e = {k: v for k, v in e.items() if k != "call_id"} | {"at": now.isoformat(timespec="milliseconds")}
        if "reference" in e:
            e["reference"] = re.sub(r"[0-9A-F]{2}-[0-9A-F]{4}", lambda _: f"{dice.randrange(256):02X}-{dice.randrange(65536):04X}", e["reference"])
        out.append(e)
    return out


if __name__ == "__main__":
    main()
