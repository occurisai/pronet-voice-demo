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
class Grant:
    """Short-lived proof of verification, valid for one account only."""
    token: str = field(repr=False)
    account: str = field(repr=False)
    card_last4: str = field(repr=False)  # so the caller can confirm which card to block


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


class BankAdapter(Protocol):
    def verify_pin(self, caller_number: str, pin: str) -> Grant: ...
    def get_balance(self, token: str, account: str) -> int: ...
    def list_transactions(self, token: str, account: str, limit: int = 3) -> list[Transaction]: ...
    def block_card(self, token: str, account: str, idempotency_key: str) -> CardBlock: ...
    def create_ticket(self, token: str, account: str, summary: str) -> str: ...
