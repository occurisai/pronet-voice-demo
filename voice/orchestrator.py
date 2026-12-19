"""The call flow. Code decides every step; the engine only suggests an intent.

greeting -> request -> keypad PIN -> answer -> anything else? -> goodbye
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum

from bank.base import BankAdapter, BankUnavailable, Grant, PinLocked, SessionExpired, WrongPin

from .engines import Barrier, yes_or_no
from .replies import amount, say, transaction_rows

audit = logging.getLogger("audit")
MIN_CONFIDENCE = 0.6


class Step(str, Enum):
    request = "request"
    pin = "pin"
    confirm_block = "confirm_block"
    anything_else = "anything_else"
    ended = "ended"


class CallEnded(Exception):
    pass


@dataclass
class Call:
    """Everything about one call. Never shared between calls."""
    caller_number: str = field(repr=False)
    call_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    step: Step = Step.request
    language: str = "en"
    intent: str | None = None
    grant: Grant | None = field(default=None, repr=False)
    unclear: int = 0
    trace: list[dict] = field(default_factory=list, repr=False)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def log(self, event: str, **details: object) -> None:
        """Pass labels and masked values only: no PINs, amounts, names or full numbers."""
        entry = {"call_id": self.call_id, "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                 "event": event, **details}
        self.trace.append(entry)
        audit.info(json.dumps(entry, ensure_ascii=False))


class Orchestrator:
    def __init__(self, bank: BankAdapter, barrier: Barrier):
        self._bank, self._barrier = bank, barrier

    def start(self, caller_number: str) -> tuple[Call, str]:
        call = Call(caller_number)
        call.log("call_started", caller=f"***{caller_number[-4:]}")
        return call, self._reply(call, "greeting")

    def turn(self, call: Call, text: str) -> str:
        return self._guarded(call, self._turn, text)

    def keypad(self, call: Call, digits: str) -> str:
        return self._guarded(call, self._keypad, digits)

    # ---- steps

    def _turn(self, call: Call, text: str) -> str:
        if call.step is Step.pin:
            # Anything said here may be a PIN, so it goes nowhere.
            call.log("speech_ignored", reason="waiting_for_keypad_pin")
            return self._reply(call, "ask_pin")
        if call.step is Step.confirm_block:
            answer = yes_or_no(text)
            call.log("confirmation", answer=answer)
            if answer == "yes":
                call.unclear = 0
                return self._block_card(call)
            if answer == "no":
                call.unclear = 0
                return self._then_anything_else(call, self._reply(call, "not_blocked"))
            return self._not_understood(call, "confirm_block")

        heard = self._barrier.understand(text)
        result = heard.result
        call.log("understood", engine=heard.engine, sent_to_engine=heard.sent, **result.model_dump(),
                 **({"problem": heard.problem} if heard.problem else {}))
        if result.intent != "unknown" and result.confidence >= MIN_CONFIDENCE:
            call.intent, call.unclear = result.intent, 0
            if result.language != "en" or len(text.split()) > 2:  # Urdu speakers also say just "balance"
                call.language = result.language
            return self._serve(call)
        if call.step is Step.anything_else:
            answer = yes_or_no(text)
            call.log("anything_else", answer=answer)
            if answer == "no":
                return self._end(call, "goodbye", "completed")
            if answer == "yes":
                call.step = Step.request
                return self._reply(call, "ask_request")
        elif result.language != "en":
            call.language = result.language
        return self._not_understood(call, "unclear")

    def _keypad(self, call: Call, digits: str) -> str:
        if call.step is not Step.pin:
            call.log("keypad_ignored")
            return self._reply(call, "keypad_not_needed")
        if not (len(digits) == 4 and digits.isascii() and digits.isdigit()):
            call.log("pin_check", result="not_4_digits")
            return self._reply(call, "ask_pin")
        try:
            call.grant = self._bank.verify_pin(call.caller_number, digits)
        except WrongPin as e:
            call.log("pin_check", result="wrong", tries_left=e.tries_left)
            return self._reply(call, "wrong_pin", tries=e.tries_left)
        except PinLocked:
            call.log("pin_check", result="locked")
            call.log("alert", kind="pin_lockout", caller=f"***{call.caller_number[-4:]}")
            return self._end(call, "locked", "locked")
        call.log("pin_check", result="verified", account=f"***{call.grant.account[-4:]}")
        return self._serve(call)

    def _serve(self, call: Call) -> str:
        """Answer the pending request, asking for the PIN first if the caller isn't verified."""
        if call.grant is None:
            call.step = Step.pin
            return self._reply(call, "ask_pin")
        if call.intent == "card_block":
            call.step = Step.confirm_block
            return self._reply(call, "confirm_block")
        token, account = call.grant.token, call.grant.account
        if call.intent == "balance":
            balance = self._bank.get_balance(token, account)
            call.log("bank", operation="get_balance", result="ok")
            answer = self._reply(call, "balance", amount=amount(balance))
        else:
            rows = self._bank.list_transactions(token, account)
            call.log("bank", operation="list_transactions", result="ok", count=len(rows))
            answer = (self._reply(call, "transactions", rows=transaction_rows(rows, call.language)) if rows
                      else self._reply(call, "no_transactions"))
        return self._then_anything_else(call, answer)

    def _block_card(self, call: Call) -> str:
        grant = call.grant
        key = hashlib.sha256(f"card_block|{grant.account}|{call.call_id}".encode()).hexdigest()[:16]
        try:
            done = self._bank.block_card(grant.token, grant.account, key)
        except SessionExpired:
            raise
        except Exception as e:  # noqa: BLE001 - the caller must not believe an unconfirmed block
            call.log("bank", operation="block_card", result="failed", error=type(e).__name__)
            return self._end(call, "block_not_confirmed", "handoff")
        call.log("bank", operation="block_card", result="ok", card=f"***{done.card_last4}", reference=done.reference)
        return self._then_anything_else(
            call, self._reply(call, "card_blocked", last4=done.card_last4, reference=done.reference))

    # ---- helpers

    def _guarded(self, call: Call, step: Callable[[Call, str], str], value: str) -> str:
        with call.lock:
            if call.step is Step.ended:
                raise CallEnded
            try:
                return step(call, value)
            except SessionExpired:
                call.log("session_expired")
                call.grant, call.step = None, Step.pin
                return self._reply(call, "session_expired")
            except BankUnavailable:
                call.log("bank", result="unavailable")
                return self._end(call, "bank_down", "handoff")
            except Exception as e:  # noqa: BLE001 - never a guess, never a dead line
                call.log("error", error=type(e).__name__)
                return self._end(call, "handoff", "handoff")

    def _not_understood(self, call: Call, reprompt: str) -> str:
        call.unclear += 1
        if call.unclear >= 2:
            return self._end(call, "handoff", "handoff")
        return self._reply(call, reprompt)

    def _then_anything_else(self, call: Call, answer: str) -> str:
        call.step, call.intent = Step.anything_else, None
        return f"{answer} {self._reply(call, 'anything_else')}"

    def _end(self, call: Call, key: str, outcome: str) -> str:
        reply = self._reply(call, key)
        call.step, call.grant, call.intent, call.caller_number = Step.ended, None, None, ""
        call.log("call_ended", outcome=outcome)
        return reply

    def _reply(self, call: Call, key: str, **values: object) -> str:
        call.log("reply", template=key, language=call.language)  # the template only, never the filled-in text
        return say(key, call.language, **values)
