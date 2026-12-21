"""Bank adapter contract. The call flow only ever talks to this interface,
so moving from the mock to a real bank swaps one class."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


class BankError(Exception):
    """Base for every refusal. Messages must never carry customer data."""


class BankUnavailable(BankError):
    pass


class AccessDenied(BankError):
    """The token does not cover this account."""


class SessionExpired(AccessDenied):
    pass


class PinLocked(BankError):
    pass


class WrongPin(BankError):
    def __init__(self, tries_left: int):
        super().__init__("wrong PIN")
        self.tries_left = tries_left


@dataclass(frozen=True)
class Account:
    number: str = field(repr=False)
    kind: str  # "current", "savings", "salary" or "asaan"
    dormant: bool = False


@dataclass(frozen=True)
class Grant:
    """Short-lived proof of verification, valid for one customer's accounts only."""
    token: str = field(repr=False)
    accounts: tuple[Account, ...]  # the main account first
    card_last4: str = field(repr=False)  # so the caller can confirm which card to block

    @property
    def account(self) -> str:
        """The main account, which transactions and the debit card belong to."""
        return self.accounts[0].number


@dataclass(frozen=True)
class Transaction:
    date: str  # ISO
    description: str
    description_ur: str
    description_roman: str
    amount: int  # whole PKR, negative = money out


@dataclass(frozen=True)
class CardBlock:
    card_last4: str
    reference: str


@dataclass(frozen=True)
class Ticket:
    reference: str
    summary: str  # "replacement card" or "wrong charge"
    status: str  # "open" or "sent"
    opened: str  # ISO


@dataclass(frozen=True)
class Problem:
    kind: str  # "declined_funds", "declined_limit" or "transfer_failed"
    date: str  # ISO
    where: str  # a shop or a bank, "" if not known
    amount: int


@dataclass(frozen=True)
class Background:
    """What the bank already knows that could matter to this call."""
    problem: Problem | None  # the newest one
    tickets: tuple[Ticket, ...]  # newest first
    blocked_on: str | None  # when the caller blocked the card in an earlier call, if it's still blocked


class BankAdapter(Protocol):
    def verify_pin(self, caller_number: str, pin: str) -> Grant: ...
    def get_balance(self, token: str, account: str) -> int: ...
    def list_transactions(self, token: str, account: str, limit: int = 3) -> list[Transaction]: ...
    def block_card(self, token: str, account: str, idempotency_key: str) -> CardBlock: ...
    def create_ticket(self, token: str, account: str, summary: str, idempotency_key: str) -> str: ...
    def get_background(self, token: str, account: str) -> Background: ...
