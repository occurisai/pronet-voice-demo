"""Mock bank on the made-up customers in demo_bank.sqlite (see generate.py).

Works on an in-memory copy, so a restart undoes card blocks, tickets and PIN lockouts.
"""
from __future__ import annotations

import hmac
import secrets
import sqlite3
import threading
import time
from datetime import date

from .base import (AccessDenied, Account, Background, BankUnavailable, CardBlock, Grant, PinLocked, Problem, SessionExpired,
                   Ticket, Transaction, WrongPin)
from .generate import DATABASE, hash_pin

MAX_PIN_TRIES = 3


class MockBank:
    def __init__(self, outage: bool = False, session_seconds: int = 300):
        self.outage = outage
        self.session_seconds = session_seconds  # expires after this much inactivity
        self._db = sqlite3.connect(":memory:", check_same_thread=False)  # every use holds the lock
        source = sqlite3.connect(f"{DATABASE.resolve().as_uri()}?mode=ro", uri=True)
        source.backup(self._db)
        source.close()
        self._db.row_factory = sqlite3.Row
        # shortcut: in memory and unbounded, move to the bank's own store with a real adapter
        self._failed_pins: dict[str, int] = {}
        self._grants: dict[str, tuple[int, float]] = {}  # token -> customer id, expiry
        self._blocks: dict[tuple[str, str], CardBlock] = {}
        self._tickets: dict[tuple[str, str], str] = {}  # (account, idempotency key) -> reference
        self._lock = threading.Lock()  # parallel calls must not get extra PIN guesses or double-block

    def customer_names(self) -> list[str]:
        """For the redactor only."""
        with self._lock:
            return [n for row in self._db.execute("SELECT name, name_ur FROM customers") for n in row]

    def verify_pin(self, caller_number: str, pin: str) -> Grant:
        with self._lock:
            self._check_up()
            if self._failed_pins.get(caller_number, 0) >= MAX_PIN_TRIES:
                raise PinLocked("locked")
            customer = self._one("SELECT * FROM customers WHERE phone = ?", caller_number)
            # Unknown numbers do the same work and get the same answers, so callers can't find out who is a customer.
            record = customer or self._one("SELECT * FROM customers LIMIT 1")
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
            self._grants[token] = (customer["id"], now + self.session_seconds)
            accounts = tuple(Account(r["iban"], r["kind"], r["status"] == "dormant") for r in self._db.execute(
                "SELECT * FROM accounts WHERE customer_id = ? ORDER BY rowid", (customer["id"],)))
            return Grant(token, accounts, self._debit_card(accounts[0].number)["last4"])

    def get_balance(self, token: str, account: str) -> int:
        with self._lock:
            self._authorize(token, account)
            return self._one("SELECT balance FROM accounts WHERE iban = ?", account)["balance"]

    def list_transactions(self, token: str, account: str, limit: int = 3) -> list[Transaction]:
        with self._lock:
            self._authorize(token, account)
            return [Transaction(**row) for row in self._db.execute(
                "SELECT date, description, description_ur, description_roman, amount FROM transactions"
                " WHERE iban = ? AND kind != 'opening' ORDER BY date DESC, id DESC LIMIT ?", (account, limit))]

    def block_card(self, token: str, account: str, idempotency_key: str) -> CardBlock:
        with self._lock:
            self._authorize(token, account)
            if (account, idempotency_key) not in self._blocks:
                # A card that is already blocked keeps its first reference.
                blocked = self._db.execute(
                    "UPDATE cards SET status = 'blocked', block_reference = ?"
                    " WHERE iban = ? AND kind = 'debit' AND status != 'blocked'", (_reference("CB"), account))
                if blocked.rowcount:
                    self._db.execute("INSERT INTO card_blocks VALUES (?, ?)", (account, date.today().isoformat()))
                card = self._debit_card(account)
                self._blocks[account, idempotency_key] = CardBlock(card["last4"], card["block_reference"])
            return self._blocks[account, idempotency_key]

    def create_ticket(self, token: str, account: str, summary: str, idempotency_key: str) -> str:
        """A retry with the same key gets the first ticket back instead of a second one."""
        with self._lock:
            self._authorize(token, account)
            if (account, idempotency_key) in self._tickets:
                return self._tickets[account, idempotency_key]
            reference = self._tickets[account, idempotency_key] = _reference("TK")
            self._db.execute("INSERT INTO tickets VALUES (?, ?, ?, 'open', ?)",
                             (reference, account, summary, date.today().isoformat()))
            return reference

    def get_background(self, token: str, account: str) -> Background:
        with self._lock:
            self._authorize(token, account)
            problem = self._one("SELECT kind, date, place, amount FROM problems WHERE iban = ? ORDER BY date DESC, id DESC", account)
            tickets = self._db.execute("SELECT reference, summary, status, opened FROM tickets WHERE iban = ?"
                                       " ORDER BY opened DESC, rowid DESC LIMIT 2", (account,))
            blocked = self._debit_card(account)["status"] == "blocked"
            when = blocked and self._one("SELECT MAX(date) FROM card_blocks WHERE iban = ?", account)[0]
            return Background(Problem(*problem) if problem else None, tuple(Ticket(*t) for t in tickets), when or None)

    def _one(self, query: str, *values: object) -> sqlite3.Row | None:
        return self._db.execute(query, values).fetchone()

    def _debit_card(self, account: str) -> sqlite3.Row:
        return self._one("SELECT * FROM cards WHERE iban = ? AND kind = 'debit'", account)

    def _check_up(self) -> None:
        if self.outage:
            raise BankUnavailable("bank unavailable")

    def _authorize(self, token: str, account: str) -> None:
        self._check_up()
        customer, expires = self._grants.get(token, (None, 0.0))
        if customer is None or time.monotonic() >= expires:
            raise SessionExpired("session expired")
        if not self._one("SELECT 1 FROM accounts WHERE iban = ? AND customer_id = ?", account, customer):
            raise AccessDenied("account not covered by this session")
        self._grants[token] = (customer, time.monotonic() + self.session_seconds)


def _reference(prefix: str) -> str:
    code = prefix + secrets.token_hex(3).upper()
    return f"{code[:4]}-{code[4:]}"
