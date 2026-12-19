"""In-memory mock bank with dummy customers. State resets when the process restarts."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from pathlib import Path

from .base import (AccessDenied, BankUnavailable, CardBlock, Grant, PinLocked, SessionExpired,
                   Transaction, WrongPin)

DATA = Path(__file__).with_name("accounts.json")
MAX_PIN_TRIES = 3


def hash_pin(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 100_000).hex()


class MockBank:
    def __init__(self, outage: bool = False, session_seconds: int = 300):
        self.outage = outage
        self.session_seconds = session_seconds  # expires after this much inactivity
        self._accounts = {a["account"]: a for a in json.loads(DATA.read_text(encoding="utf-8"))}
        self._by_phone = {a["phone"]: a for a in self._accounts.values()}
        # shortcut: in memory and unbounded, move to the bank's own store with a real adapter
        self._failed_pins: dict[str, int] = {}
        self._grants: dict[str, tuple[str, float]] = {}
        self._blocks: dict[tuple[str, str], CardBlock] = {}
        self.tickets: dict[str, dict] = {}
        self._lock = threading.Lock()  # parallel calls must not get extra PIN guesses or double-block

    def customer_names(self) -> list[str]:
        """For the redactor only."""
        return [n for a in self._accounts.values() for n in (a["name"], a["name_ur"])]

    def verify_pin(self, caller_number: str, pin: str) -> Grant:
        with self._lock:
            self._check_up()
            if self._failed_pins.get(caller_number, 0) >= MAX_PIN_TRIES:
                raise PinLocked("locked")
            customer = self._by_phone.get(caller_number)
            # Unknown numbers do the same work and get the same answers, so callers can't find out who is a customer.
            record = customer or next(iter(self._accounts.values()))
            matches = hmac.compare_digest(hash_pin(pin, record["pin_salt"]), record["pin_hash"])
            if not (customer and matches):
                failed = self._failed_pins[caller_number] = self._failed_pins.get(caller_number, 0) + 1
                if failed >= MAX_PIN_TRIES:
                    raise PinLocked("locked")
                raise WrongPin(MAX_PIN_TRIES - failed)
            self._failed_pins.pop(caller_number, None)
            now = time.monotonic()
            self._grants = {t: g for t, g in self._grants.items() if g[1] > now}
            token = secrets.token_urlsafe(32)
            self._grants[token] = (customer["account"], now + self.session_seconds)
            return Grant(token, customer["account"], customer["card_last4"])

    def get_balance(self, token: str, account: str) -> int:
        with self._lock:
            return self._authorized(token, account)["balance"]

    def list_transactions(self, token: str, account: str, limit: int = 3) -> list[Transaction]:
        with self._lock:
            rows = [Transaction(**t) for t in self._authorized(token, account)["transactions"]]
        return sorted(rows, key=lambda t: t.date, reverse=True)[:limit]

    def block_card(self, token: str, account: str, idempotency_key: str) -> CardBlock:
        with self._lock:
            record = self._authorized(token, account)
            if (account, idempotency_key) not in self._blocks:
                # A card that is already blocked keeps its first reference.
                if record["card_status"] != "blocked":
                    record["card_status"] = "blocked"
                    record["block_reference"] = _reference("CB")
                self._blocks[account, idempotency_key] = CardBlock(record["card_last4"], record["block_reference"])
            return self._blocks[account, idempotency_key]

    def create_ticket(self, token: str, account: str, summary: str) -> str:
        with self._lock:
            self._authorized(token, account)
            reference = _reference("TK")
            self.tickets[reference] = {"account": account, "summary": summary}
            return reference

    def _check_up(self) -> None:
        if self.outage:
            raise BankUnavailable("bank unavailable")

    def _authorized(self, token: str, account: str) -> dict:
        self._check_up()
        granted, expires = self._grants.get(token, (None, 0.0))
        if granted is None or time.monotonic() >= expires:
            raise SessionExpired("session expired")
        if granted != account:
            raise AccessDenied("account not covered by this session")
        self._grants[token] = (granted, time.monotonic() + self.session_seconds)
        return self._accounts[account]


def _reference(prefix: str) -> str:
    code = prefix + secrets.token_hex(3).upper()
    return f"{code[:4]}-{code[4:]}"
