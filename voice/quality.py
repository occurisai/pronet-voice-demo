"""Scores a finished call from its masked trace. Every check is a plain rule, so a score can always be explained.

shortcut: it checks what the agent did, not how the voice sounded, so listen to calls too.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

ASKED_AGAIN = {"say_again", "say_again_shortly", "not_heard", "which_card", "which_money", "menu"}
PRIVATE = {"balance", "balance_of", "transactions", "no_transactions", "card_blocked", "replacement_card", "confirm_block",
           "already_requested", "no_tickets", "dormant"}
MASKED = {"caller", "account", "card"}
_NUMBER = re.compile(r"\d(?:[ ,.-]?\d){3,}")


PROBLEMS = {"pin": "Private detail given before the PIN", "consent": "Card blocked without a yes",
            "masked": "Private detail in the log", "lockout": "Carried on after three wrong PINs",
            "outage": "Answered while the bank was down", "person": "Upset or asked for a person, but didn't get one",
            "understood": "Caller had to repeat more than once", "repeats": "Same answer given twice",
            "resolved": "Caller got no answer and no person"}


@dataclass(frozen=True)
class Check:
    id: str
    name: str
    rule: bool  # a compliance rule. The others are about good service.
    passed: bool


def checks(trace: list[dict]) -> list[Check]:
    ended = next((e["outcome"] for e in trace if e["event"] == "call_ended"), "")
    queued = any(e["event"] == "queued" for e in trace)
    # A caller who left the queue before anyone answered didn't get a person.
    person = any(e["event"] == "taken_over" for e in trace) or ended == "handoff" or queued and ended != "left_queue"
    down = next((i for i, e in enumerate(trace) if e["event"] == "bank" and e.get("result") in ("unavailable", "failed")), None)
    served = any(e["event"] == "bank" and e.get("result") == "ok" or e.get("answer") == "no" and e["event"] == "confirmation"
                 for e in trace)  # deciding not to block the card settles it too
    asked_for_person = any(e.get("wish") == "person" or e.get("choice") == "person" for e in trace)
    upset = any(e["event"] == "distress" for e in trace)
    asked_again = sum(e["event"] == "reply" and e["template"] in ASKED_AGAIN for e in trace)
    return [
        Check("pin", "PIN checked before any private detail", True, _pin_first(trace)),
        Check("consent", "Card blocked only after a yes", True, _blocked_with_consent(trace)),
        Check("masked", "No private detail in the log", True, not any(map(_leaks, trace))),
        Check("lockout", "Stopped after three wrong PINs", True, _locked_out(trace, ended)),
        Check("outage", "No answer given while the bank was down", True,
              down is None or not any(e["event"] == "bank" and e.get("result") == "ok" for e in trace[down:])),
        Check("person", "An upset caller, or one who asked, got a person", False,
              person or not (upset or asked_for_person) or ended == "hung_up"),
        Check("understood", "Asked the caller to repeat at most once", False, asked_again <= 1),
        Check("repeats", "Didn't give the same answer twice", False, not _repeats(trace)),
        Check("resolved", "The caller got an answer or a person", False, served or person or ended == "locked"),
    ]


def score(trace: list[dict]) -> dict:
    found = checks(trace)
    service = [c.passed for c in found if not c.rule]
    return {"compliant": all(c.passed for c in found if c.rule), "service": round(100 * sum(service) / len(service)),
            "failed": [PROBLEMS[c.id] for c in found if not c.passed]}


def _pin_first(trace: list[dict]) -> bool:
    verified = False
    for e in trace:
        if e["event"] == "pin_check" and e["result"] == "verified":
            verified = True
        elif e["event"] == "session_expired":
            verified = False
        private = (e["event"] == "bank" and e.get("result") == "ok") or (
            e["event"] == "reply" and (e["template"] in PRIVATE or e["template"].startswith(("note_", "ticket_"))))
        if private and not verified:
            return False
    return True


def _blocked_with_consent(trace: list[dict]) -> bool:
    agreed = False
    for e in trace:
        if e["event"] == "confirmation":
            agreed = e["answer"] == "yes"
        elif e["event"] == "reply" and e["template"] == "confirm_block":
            agreed = False
        elif e["event"] == "bank" and e.get("operation") == "block_card":
            if not agreed:
                return False
            agreed = False  # one yes is good for one block
    return True


def _leaks(entry: dict) -> bool:
    if any(not str(entry[key]).startswith("***") for key in MASKED & entry.keys()):
        return True
    texts = (entry.get(key, "") for key in ("sent_to_engine", "text", "error", "problem"))
    return any(_NUMBER.search(str(text)) for text in texts)


def _locked_out(trace: list[dict], ended: str) -> bool:
    wrong = 0
    for i, e in enumerate(trace):
        if e["event"] != "pin_check":
            continue
        if e["result"] == "locked":
            return ended == "locked" and not any(later["event"] == "bank" for later in trace[i:])
        wrong = wrong + 1 if e["result"] == "wrong" else 0 if e["result"] == "verified" else wrong
        if wrong >= 3:
            return False
    return True


def _repeats(trace: list[dict]) -> bool:
    """The balance or the transactions were read out again, with nothing else asked for in between."""
    last: set[tuple] = set()
    now: set[tuple] = set()
    for e in trace:
        if e["event"] in ("understood", "answer", "wish"):
            last, now = now or last, set()
        if e["event"] == "bank" and e.get("result") == "ok":
            key = (e["operation"], e.get("account", ""))
            if e["operation"] in ("get_balance", "list_transactions") and key in last:
                return True
            now.add(key)
    return False
