"""The call flow. Code decides every step; the engine only suggests an intent.

greeting -> request -> keypad PIN -> answer -> suggest next step -> anything else? -> goodbye

One sentence can hold several requests, which are answered in turn. After the first answer the agent may mention one thing
the bank already knows, such as a declined card. Upset callers and callers who ask for a person go to a person.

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
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from bank.base import Background, BankAdapter, BankUnavailable, Grant, PinLocked, SessionExpired, Ticket, WrongPin

from .care import Sound, about_someone_else, is_distressed, small_talk, sounds_raised, wants
from .engines import Barrier, RulesEngine, about, heard_yes_or_no, is_goodbye, is_urgent, language_of
from .features import Features
from .replies import Segment, Speaker, code, join, number

audit = logging.getLogger("audit")
MIN_CONFIDENCE = 0.6
MENU = {"1": "balance", "2": "transactions", "3": "card_block", "4": "replacement_card"}
PERSON_KEY = "5"
NEXT_STEP = {"balance": "transactions", "transactions": "balance", "card_block": "replacement_card"}


class Step(str, Enum):
    request = "request"
    menu = "menu"  # like request, but keypad 1 to 3 also works
    pin = "pin"
    confirm_block = "confirm_block"
    anything_else = "anything_else"
    person = "person"  # a supervisor took the call, and the agent stays quiet
    ended = "ended"


# Why a person is taking over, in words for that person.
HANDOFF_REASON = {
    "handoff_person": "The caller asked for a person",
    "handoff_care": "The caller sounds upset",
    "handoff": "The agent couldn't understand or finish the request",
    "bank_down": "The bank system didn't answer",
    "block_not_confirmed": "The card block could NOT be confirmed. Check the card first",
}


class CallEnded(Exception):
    pass


class CallBusy(Exception):
    """The previous turn is still being answered."""


@dataclass(frozen=True)
class Event:
    kind: str  # "filler", "reply" or "person" (typed by a supervisor)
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
    silent: int = 0  # recordings in a row with nothing to hear
    filler_said: bool = False  # once per turn
    queue: list[str] = field(default_factory=list)  # requests from the same sentence still to answer
    background: Background | None = field(default=None, repr=False)  # read once, after the PIN
    noted: bool = False  # the agent mentions what it knows once per call
    distressed: bool = False
    usual: Sound | None = None  # how the caller sounded at first
    slow: bool = False
    elderly: bool = False
    last: list[Segment] = field(default_factory=list, repr=False)  # to say again when asked
    outbox: list[dict] = field(default_factory=list, repr=False)  # what a supervisor said, for the caller's page
    trace: list[dict] = field(default_factory=list, repr=False)
    said: list[str] = field(default_factory=list, repr=False)  # cleaned sentences, for a person who takes over
    references: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def log(self, event: str, **details: object) -> None:
        """Pass labels and masked values only: no PINs, amounts, names or full numbers."""
        entry = {"call_id": self.call_id, "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                 "event": event, **details}
        self.trace.append(entry)
        audit.info(json.dumps(entry, ensure_ascii=False))


class Orchestrator:
    def __init__(self, bank: BankAdapter, barrier: Barrier, speaker: Speaker = Speaker(),
                 features: Features = Features()):
        self._bank, self._barrier, self._speaker, self.features = bank, barrier, speaker, features

    def start(self, caller_number: str, elderly: bool = False) -> tuple[Call, Reply]:
        elderly = elderly and self.features.accessibility
        call = Call(caller_number, elderly=elderly, slow=elderly)
        call.log("call_started", caller=f"***{caller_number[-4:]}", **({"elderly": True} if elderly else {}))
        call.log("reply", template="greeting")
        call.last = self._speaker.greeting()
        if elderly:
            call.language = "ur"
            call.last = join([*call.last[:-1], *self._reply(call, "can_repeat")]) + call.last[-1:]
            call.language = "en"
        return call, call.last

    def hear(self, call: Call, sound: Sound | None) -> None:
        """A rough guess from the sound of the voice. It only makes the agent hand over sooner."""
        if not self.features.voice_cues or sound is None:
            return
        if call.usual is None:
            call.usual = sound
        elif sounds_raised(sound, call.usual) and not call.distressed:
            call.distressed = True
            call.log("distress", heard_in="voice (heuristic)")

    def turn(self, call: Call, *readings: str) -> Iterator[Event]:
        """What the caller said. Speech can have several possible transcripts, most likely first."""
        return self._guarded(call, self._turn, list(readings) or [""])

    def safe_to_show(self, text: str) -> str:
        return self._barrier.safe_to_show(text)

    # ---- a supervisor on the line

    def take_over(self, call: Call) -> Event:
        """The agent stops and a person talks to the caller. Returns what the caller hears."""
        with self._quiet(call):
            if call.step is Step.person:
                raise CallBusy
            call.step, call.offer, call.queue = Step.person, None, []
            call.log("taken_over")
            return Event("reply", self._reply(call, "person_joined"))

    def person_says(self, call: Call, text: str) -> Event:
        with self._quiet(call):
            if call.step is not Step.person:
                raise CallBusy
            call.log("person_said", text=self._barrier.mask(text))
            language = "ur" if language_of(text) == "ur" else "en"
            return Event("person", [Segment(language, text, roman=text if language == "ur" else "")])

    def hand_back(self, call: Call) -> Event:
        with self._quiet(call):
            if call.step is not Step.person:
                raise CallBusy
            call.step = Step.anything_else if call.grant else Step.request
            call.intent, call.unclear, call.silent, call.distressed = None, 0, 0, False
            call.log("handed_back")
            return Event("reply", self._reply(call, "agent_back"))

    def hang_up(self, call: Call) -> None:
        try:
            with self._quiet(call):
                self._close(call, "hung_up")
        except (CallEnded, CallBusy):
            pass

    @contextmanager
    def _quiet(self, call: Call) -> Iterator[None]:
        """Wait for the agent to finish its turn, so two of them never change a call at once."""
        if not call.lock.acquire(timeout=10):
            raise CallBusy
        try:
            if call.step is Step.ended:
                raise CallEnded
            yield
        finally:
            call.lock.release()

    def keypad(self, call: Call, digits: str) -> Iterator[Event]:
        return self._guarded(call, self._keypad, digits)

    # ---- steps

    def _turn(self, call: Call, readings: list[str]) -> Steps:
        if call.step is Step.person:
            call.log("told_person", text=self._barrier.mask(readings[0]))
            return []
        if call.step is Step.pin:
            # Anything said here may be a PIN, so it goes nowhere.
            call.log("speech_ignored", reason="waiting_for_keypad_pin")
            return self._reply(call, "ask_pin")
        self._follow_language(call, readings[0])
        if call.step is Step.confirm_block:
            answer = heard_yes_or_no(readings)
            if answer == "unclear" and (care := self._care(call, readings, sure=False)):
                return care
            return (yield from self._confirmed(call, answer))

        if any(map(str.strip, readings)):
            call.silent = 0
        elif call.silent < 2:  # a quiet microphone isn't a request the agent failed to understand
            call.silent += 1
            return self._reply(call, "not_heard")

        heard = self._barrier.understand_any(readings)
        text = readings[0]
        result = heard.result
        call.log("understood", engine=heard.engine, sent_to_engine=heard.sent, **result.model_dump(),
                 **({"problem": heard.problem} if heard.problem else {}))
        if heard.sent:
            call.said.append(heard.sent[:120])
        if about_someone_else(text):
            call.offer, call.step = None, Step.request
            return self._reply(call, "only_own")
        known = result.intent != "unknown" and result.confidence >= MIN_CONFIDENCE
        if known and call.step is Step.anything_else and heard_yes_or_no(readings, strict=False) != "unclear":
            # "Yes, I would like to know" answers the question just asked. A guess from its meaning must not turn it into a new request.
            known = RulesEngine().classify(heard.sent)["intent"] != "unknown"
        if care := self._care(call, readings, sure=known and result.confidence >= 0.7,
                              blocking=known and result.intent == "card_block"):
            return care
        if known:
            urgent = result.intent == "card_block" and is_urgent(heard.sent)
            call.queue = list(heard.also)
            if heard.also:
                call.log("several_requests", requests=", ".join([result.intent, *heard.also]))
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
        return self._small_talk(call, readings) or self._not_understood(call, about(heard.sent))

    def _small_talk(self, call: Call, readings: list[str]) -> Reply | None:
        """A greeting, "are you a robot?", or something this agent doesn't do. None of these counts as a failure."""
        kind = next((k for k in map(small_talk, readings) if k), "")
        if not kind or (kind == "cannot" and any(about(text) == "card" for text in readings)):
            return None
        call.log("small_talk", kind=kind)
        call.offer = None
        if kind == "salaam" and call.language == "en":
            call.language = "ur"
        return self._reply(call, kind)

    @staticmethod
    def _follow_language(call: Call, text: str) -> None:
        """Answer in the language of the caller's last words. Urdu speakers also say just "balance" or "yes please"."""
        language = language_of(text)
        if text.strip() and (language != "en" or len(text.split()) > 2):
            call.language = language

    def _keypad(self, call: Call, digits: str) -> Steps:
        if call.step is Step.person:
            call.log("keypad_ignored")
            return []
        if call.step is Step.menu:
            call.log("menu", choice="person" if digits == PERSON_KEY else MENU.get(digits, "invalid"))
            if digits == PERSON_KEY:
                return self._end(call, "handoff_person", "handoff")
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
        if call.background is None and (self.features.memory or self.features.proactive):
            call.background = self._bank.get_background(token, account)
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
        elif intent == "ticket_status":
            call.background = self._bank.get_background(token, account)  # this call may have added one
            call.log("bank", operation="list_tickets", result="ok", count=len(call.background.tickets))
            call.noted = True
            answer = [part for t in call.background.tickets for part in self._ticket(call, t)]
            answer = answer or self._reply(call, "no_tickets")
        elif waiting := self._waiting_for_card(token, account):
            call.log("bank", operation="list_tickets", result="ok")
            answer = self._reply(call, "already_requested", reference=code(waiting))
        else:
            key = hashlib.sha256(f"replacement_card|{account}|{call.call_id}".encode()).hexdigest()[:16]
            reference = self._bank.create_ticket(token, account, "replacement card", key)
            call.log("bank", operation="create_ticket", result="ok", reference=reference)
            call.references.append(f"new card {reference}")
            answer = self._reply(call, "replacement_card", reference=code(reference))
        return (yield from self._answered(call, answer))

    def _waiting_for_card(self, token: str, account: str) -> str | None:
        """The ticket of a new card that was already asked for, in this call or an earlier one."""
        tickets = self._bank.get_background(token, account).tickets
        return next((t.reference for t in tickets if t.summary == "replacement card" and t.status == "open"), None)

    def _confirmed(self, call: Call, answer: str) -> Steps:
        call.log("confirmation", answer=answer)
        if answer == "unclear":
            call.unclear += 1
            return self._end(call, "handoff", "handoff") if call.unclear >= 3 else self._confirm_block(call)
        call.unclear = 0
        if answer == "yes":
            return (yield from self._block_card(call))
        answer = self._reply(call, "not_blocked")
        if call.queue:
            return answer + (yield from self._serve(call, call.queue.pop(0)))
        call.step, call.intent = Step.anything_else, None
        return answer + self._reply(call, "anything_else")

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
        call.references.append(f"card block {done.reference}")
        return (yield from self._answered(call, self._reply(call, "card_blocked", last4=code(done.card_last4),
                                                            reference=code(done.reference))))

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
        call.last = [] if call.step is Step.ended else join(reply)
        yield Event("reply", join(reply))

    def _filler(self, call: Call) -> Iterator[Event]:
        if not call.filler_said:
            call.filler_said = True
            call.log("filler", language=call.language)
            yield Event("filler", self._speaker.say("filler", call.language))

    def _not_understood(self, call: Call, topic: str = "") -> Reply:
        """Ask again about the nearest thing, then rephrase and offer the keypad, then hand over to a person."""
        call.unclear += 1
        if call.distressed and call.unclear == 2:
            return self._end(call, "handoff_care", "handoff")
        if call.unclear == 1:
            return self._reply(call, f"which_{topic}" if topic else "say_again")
        if call.elderly and call.unclear == 2:
            return self._reply(call, "say_again_shortly")
        if call.unclear == 2 + call.elderly:
            call.step = Step.menu
            return self._reply(call, "menu", one=number(1), two=number(2), three=number(3),
                               four=number(4), five=number(5))
        return self._end(call, "handoff", "handoff")

    def _care(self, call: Call, readings: list[str], sure: bool, blocking: bool = False) -> Reply | None:
        """A caller who is upset or wants a person, or wants something again or slower. None if it's neither."""
        if self.features.distress and any(map(is_distressed, readings)):
            if not call.distressed:
                call.log("distress", heard_in="words")
            call.distressed = True
            if not blocking and call.step is not Step.confirm_block:  # a lost card is blocked first, then a person takes over
                return self._end(call, "handoff_care", "handoff")
        if not self.features.accessibility or sure:
            return None
        wish = next((w for w in map(wants, readings) if w), "")
        if not wish:
            return None
        call.log("wish", wish=wish)
        if wish == "person":
            return self._end(call, "handoff_person", "handoff")
        if wish == "slower":
            call.slow = True
            return self._reply(call, "slower") + call.last
        return call.last

    def _ticket(self, call: Call, ticket: Ticket) -> Reply:
        return self._reply(call, f"ticket_{ticket.status}", day=self._speaker.day(ticket.opened),
                           topic=self._speaker.topic(ticket.summary, call.language), reference=code(ticket.reference))

    def _note(self, call: Call) -> Reply:
        """The one thing the bank knows that helps most: a recent problem, an open request, or a card still blocked."""
        known, call.noted = call.background, True
        if self.features.proactive and (problem := known.problem):
            day = self._speaker.day(problem.date)
            if problem.kind == "transfer_failed":
                return self._reply(call, "note_transfer_failed", day=day, amount=self._speaker.money(problem.amount))
            return self._reply(call, f"note_{problem.kind}", day=day, place=Segment("en", problem.where))
        if self.features.memory and (open_ticket := next((t for t in known.tickets if t.status == "open"), None)):
            return self._ticket(call, open_ticket)
        if self.features.memory and known.blocked_on and not any(t.summary == "replacement card" for t in known.tickets):
            call.offer = "replacement_card"
            if "card_block" in call.done:  # blocked a moment ago in this call, so a date would sound odd
                return self._reply(call, "offer_replacement_card")
            return self._reply(call, "note_blocked", day=self._speaker.day(known.blocked_on))
        return []

    def _answered(self, call: Call, answer: Reply) -> Steps:
        """Go on with the caller's next request, mention what the bank knows, or suggest one useful next step."""
        served = call.intent
        call.done.add(served)
        if call.queue:
            return answer + (yield from self._serve(call, call.queue.pop(0)))
        if call.distressed:
            return answer + self._end(call, "handoff_care", "handoff")
        if call.background and not call.noted and served in ("balance", "transactions"):
            answer += self._note(call)
            if call.offer:
                call.step, call.intent = Step.anything_else, None
                return answer
        suggestion = NEXT_STEP.get(call.intent)
        call.step, call.intent = Step.anything_else, None
        call.offer = suggestion if suggestion not in call.done else None
        return answer + self._reply(call, f"offer_{call.offer}" if call.offer else "anything_else")

    def _end(self, call: Call, key: str, outcome: str) -> Reply:
        reply = self._reply(call, key)
        if outcome == "handoff":
            self._summarise(call, key)
        self._close(call, outcome)
        return reply

    @staticmethod
    def _close(call: Call, outcome: str) -> None:
        call.step, call.grant, call.intent, call.offer, call.caller_number = Step.ended, None, None, None, ""
        call.log("call_ended", outcome=outcome)

    @staticmethod
    def _summarise(call: Call, key: str) -> None:
        """What the person taking over needs, so the caller doesn't start again. Cleaned and masked like the rest."""
        call.log("handoff_summary", reason=HANDOFF_REASON.get(key, HANDOFF_REASON["handoff"]),
                 urgent=call.distressed or key == "block_not_confirmed",
                 caller=f"***{call.caller_number[-4:]}", verified=call.grant is not None,
                 language={"en": "English"}.get(call.language, "Urdu"),
                 wanted=call.intent or "", done=sorted(call.done), references=list(call.references),
                 said=call.said[-3:])

    def _reply(self, call: Call, key: str, **values: Segment | Reply) -> Reply:
        call.log("reply", template=key, language=call.language)  # the template only, never the filled-in text
        return self._speaker.say(key, call.language, **values)
