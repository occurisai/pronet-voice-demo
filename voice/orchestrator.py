"""The call flow. Code decides every step; the engine only suggests an intent.

greeting -> request -> keypad PIN -> answer -> suggest next step -> anything else? -> goodbye

A turn is a stream of events: a "filler" line first if the bank has to be asked, so the caller
isn't left in silence while the lookup runs, then exactly one "reply".
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import uuid
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from bank.base import BankAdapter, BankUnavailable, Grant, PinLocked, SessionExpired, WrongPin

from .engines import Barrier, heard_yes_or_no, is_goodbye, is_urgent
from .replies import Segment, Speaker, code, join, number

audit = logging.getLogger("audit")
MIN_CONFIDENCE = 0.6
MENU = {"1": "balance", "2": "transactions", "3": "card_block"}
NEXT_STEP = {"balance": "transactions", "transactions": "balance", "card_block": "replacement_card"}


class Step(str, Enum):
    request = "request"
    menu = "menu"  # like request, but keypad 1 to 3 also works
    pin = "pin"
    confirm_block = "confirm_block"
    anything_else = "anything_else"
    ended = "ended"


class CallEnded(Exception):
    pass


class CallBusy(Exception):
    """The previous turn is still being answered."""


@dataclass(frozen=True)
class Event:
    kind: str  # "filler" or "reply"
    segments: list[Segment]


Reply = list[Segment]
Steps = Generator[Event, None, Reply]


@dataclass
class Call:
    """Everything about one call. Never shared between calls."""
    caller_number: str = field(repr=False)
    call_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    step: Step = Step.request
    language: str = "en"
    intent: str | None = None
    offer: str | None = None  # the next step just suggested, which a plain "yes" accepts
    done: set[str] = field(default_factory=set)
    grant: Grant | None = field(default=None, repr=False)
    unclear: int = 0
    filler_said: bool = False  # once per turn
    trace: list[dict] = field(default_factory=list, repr=False)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def log(self, event: str, **details: object) -> None:
        """Pass labels and masked values only: no PINs, amounts, names or full numbers."""
        entry = {"call_id": self.call_id, "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                 "event": event, **details}
        self.trace.append(entry)
        audit.info(json.dumps(entry, ensure_ascii=False))


class Orchestrator:
    def __init__(self, bank: BankAdapter, barrier: Barrier, speaker: Speaker = Speaker()):
        self._bank, self._barrier, self._speaker = bank, barrier, speaker

    def start(self, caller_number: str) -> tuple[Call, Reply]:
        call = Call(caller_number)
        call.log("call_started", caller=f"***{caller_number[-4:]}")
        call.log("reply", template="greeting")
        return call, self._speaker.greeting()

    def turn(self, call: Call, *readings: str) -> Iterator[Event]:
        """What the caller said. Speech can have several possible transcripts, most likely first."""
        return self._guarded(call, self._turn, list(readings) or [""])

    def keypad(self, call: Call, digits: str) -> Iterator[Event]:
        return self._guarded(call, self._keypad, digits)

    # ---- steps

    def _turn(self, call: Call, readings: list[str]) -> Steps:
        if call.step is Step.pin:
            # Anything said here may be a PIN, so it goes nowhere.
            call.log("speech_ignored", reason="waiting_for_keypad_pin")
            return self._reply(call, "ask_pin")
        if call.step is Step.confirm_block:
            return (yield from self._confirmed(call, heard_yes_or_no(readings)))

        heard = self._barrier.understand_any(readings)
        text = readings[0]
        result = heard.result
        call.log("understood", engine=heard.engine, sent_to_engine=heard.sent, **result.model_dump(),
                 **({"problem": heard.problem} if heard.problem else {}))
        if result.intent != "unknown" and result.confidence >= MIN_CONFIDENCE:
            if result.language != "en" or len(text.split()) > 2:  # Urdu speakers also say just "balance"
                call.language = result.language
            urgent = result.intent == "card_block" and is_urgent(heard.sent)
            return (yield from self._serve(call, result.intent, urgent))
        if any(map(is_goodbye, readings)):
            return self._end(call, "goodbye", "completed")
        if call.step is Step.anything_else:
            answer = heard_yes_or_no(readings, strict=False)
            offer = call.offer
            if answer != "unclear":
                call.offer = None
            call.log("answer", to=offer or "anything_else", answer=answer)
            if answer == "yes" and offer:
                return (yield from self._serve(call, offer))
            if answer == "yes":
                call.step = Step.request
                return self._reply(call, "ask_request")
            if answer == "no":
                return self._reply(call, "anything_else") if offer else self._end(call, "goodbye", "completed")
        elif result.language != "en":
            call.language = result.language
        return self._not_understood(call)

    def _keypad(self, call: Call, digits: str) -> Steps:
        if call.step is Step.menu:
            call.log("menu", choice=MENU.get(digits, "invalid"))
            if digits in MENU:
                return (yield from self._serve(call, MENU[digits]))
            return self._not_understood(call)
        if call.step is Step.confirm_block:
            return (yield from self._confirmed(call, {"1": "yes", "2": "no"}.get(digits, "unclear")))
        if call.step is not Step.pin:
            call.log("keypad_ignored")
            return self._reply(call, "keypad_not_needed")
        if not (len(digits) == 4 and digits.isascii() and digits.isdigit()):
            call.log("pin_check", result="not_4_digits")
            return self._reply(call, "pin_wrong_length" if digits else "no_pin", digits=number(4, "digits"))
        yield from self._filler(call)
        try:
            call.grant = self._bank.verify_pin(call.caller_number, digits)
        except WrongPin as e:
            call.log("pin_check", result="wrong", tries_left=e.tries_left)
            key = "wrong_pin" if e.tries_left > 1 else "wrong_pin_last_try"
            return self._reply(call, key, tries=number(e.tries_left))
        except PinLocked:
            call.log("pin_check", result="locked")
            call.log("alert", kind="pin_lockout", caller=f"***{call.caller_number[-4:]}")
            return self._end(call, "locked", "locked")
        call.log("pin_check", result="verified", account=f"***{call.grant.account[-4:]}")
        return (yield from self._serve(call, call.intent))

    def _serve(self, call: Call, intent: str, urgent: bool = False) -> Steps:
        """Do what was asked, getting the PIN first if the caller isn't verified."""
        call.intent, call.offer, call.unclear = intent, None, 0
        calm = self._reply(call, "reassure") if urgent else []
        if call.grant is None:
            call.step = Step.pin
            return calm + self._reply(call, "ask_pin")
        if intent == "card_block":
            return calm + self._confirm_block(call)
        token, account = call.grant.token, call.grant.account
        yield from self._filler(call)
        if intent == "balance":
            answer = []
            for a in call.grant.accounts:
                amount = self._speaker.money(self._bank.get_balance(token, a.number))
                call.log("bank", operation="get_balance", result="ok", account=f"***{a.number[-4:]}")
                if len(call.grant.accounts) == 1:
                    answer += self._reply(call, "balance", amount=amount)
                else:
                    answer += self._reply(call, "balance_of", kind=Segment("en", a.kind), last4=code(a.number[-4:]),
                                          amount=amount)
                if a.dormant:
                    answer += self._reply(call, "dormant")
        elif intent == "transactions":
            rows = self._bank.list_transactions(token, account)
            call.log("bank", operation="list_transactions", result="ok", count=len(rows))
            if rows:
                answer = self._reply(call, "transactions", rows=self._speaker.transactions(rows, call.language),
                                     count=number(len(rows), "transactions" if len(rows) > 1 else "transaction"))
            else:
                answer = self._reply(call, "no_transactions")
        else:
            reference = self._bank.create_ticket(token, account, "replacement card")
            call.log("bank", operation="create_ticket", result="ok", reference=reference)
            answer = self._reply(call, "replacement_card", reference=code(reference))
        return self._answered(call, answer)

    def _confirmed(self, call: Call, answer: str) -> Steps:
        call.log("confirmation", answer=answer)
        if answer == "unclear":
            call.unclear += 1
            return self._end(call, "handoff", "handoff") if call.unclear >= 3 else self._confirm_block(call)
        call.unclear = 0
        if answer == "yes":
            return (yield from self._block_card(call))
        call.step, call.intent = Step.anything_else, None
        return self._reply(call, "not_blocked") + self._reply(call, "anything_else")

    def _confirm_block(self, call: Call) -> Reply:
        call.step = Step.confirm_block
        return self._reply(call, "confirm_block", last4=code(call.grant.card_last4), one=number(1), two=number(2))

    def _block_card(self, call: Call) -> Steps:
        grant = call.grant
        key = hashlib.sha256(f"card_block|{grant.account}|{call.call_id}".encode()).hexdigest()[:16]
        yield from self._filler(call)
        try:
            done = self._bank.block_card(grant.token, grant.account, key)
        except SessionExpired:
            raise
        except Exception as e:  # noqa: BLE001 - the caller must not believe an unconfirmed block
            call.log("bank", operation="block_card", result="failed", error=type(e).__name__)
            return self._end(call, "block_not_confirmed", "handoff")
        call.log("bank", operation="block_card", result="ok", card=f"***{done.card_last4}", reference=done.reference)
        return self._answered(call, self._reply(call, "card_blocked", last4=code(done.card_last4),
                                                reference=code(done.reference)))

    # ---- helpers

    def _guarded(self, call: Call, step: Callable[[Call, Any], Steps], value: str | list[str]) -> Iterator[Event]:
        # Never wait for the lock: a stalled client would tie up server threads.
        if not call.lock.acquire(blocking=False):
            raise CallBusy
        try:
            if call.step is Step.ended:
                raise CallEnded
            call.filler_said = False
            try:
                reply = yield from step(call, value)
            except SessionExpired:
                call.log("session_expired")
                call.grant, call.step = None, Step.pin
                reply = self._reply(call, "session_expired")
            except BankUnavailable:
                call.log("bank", result="unavailable")
                reply = self._end(call, "bank_down", "handoff")
            except Exception as e:  # noqa: BLE001 - never a guess, never a dead line
                call.log("error", error=type(e).__name__)
                reply = self._end(call, "handoff", "handoff")
        finally:
            call.lock.release()
        yield Event("reply", join(reply))

    def _filler(self, call: Call) -> Iterator[Event]:
        if not call.filler_said:
            call.filler_said = True
            call.log("filler", language=call.language)
            yield Event("filler", self._speaker.say("filler", call.language))

    def _not_understood(self, call: Call) -> Reply:
        """Ask again, then rephrase and offer the keypad, then hand over to a person."""
        call.unclear += 1
        if call.unclear == 1:
            return self._reply(call, "say_again")
        if call.unclear == 2:
            call.step = Step.menu
            return self._reply(call, "menu", one=number(1), two=number(2), three=number(3))
        return self._end(call, "handoff", "handoff")

    def _answered(self, call: Call, answer: Reply) -> Reply:
        """Suggest one useful next step that this call hasn't covered, or ask what else."""
        call.done.add(call.intent)
        suggestion = NEXT_STEP.get(call.intent)
        call.step, call.intent = Step.anything_else, None
        call.offer = suggestion if suggestion not in call.done else None
        return answer + self._reply(call, f"offer_{call.offer}" if call.offer else "anything_else")

    def _end(self, call: Call, key: str, outcome: str) -> Reply:
        reply = self._reply(call, key)
        call.step, call.grant, call.intent, call.offer, call.caller_number = Step.ended, None, None, None, ""
        call.log("call_ended", outcome=outcome)
        return reply

    def _reply(self, call: Call, key: str, **values: Segment | Reply) -> Reply:
        call.log("reply", template=key, language=call.language)  # the template only, never the filled-in text
        return self._speaker.say(key, call.language, **values)
