"""The guard in front of the bank (bank/guard.py)."""
import time

import pytest

from bank.base import BankUnavailable, WrongPin
from bank.guard import GuardedBank
from bank.mock import MockBank
from server import build_orchestrator

from .conftest import AYESHA, AYESHA_PIN, queued
from .test_calls import reply


def test_a_slow_bank_is_cut_off_at_the_timeout():
    class Slow:
        def get_balance(self, token, account):
            time.sleep(1)
    guard = GuardedBank(Slow(), timeout=0.05)
    started = time.monotonic()
    with pytest.raises(BankUnavailable):
        guard.get_balance("t", "a")
    assert time.monotonic() - started < 0.5


def test_a_caller_with_a_slow_bank_hears_no_amount_and_waits_for_a_person(monkeypatch):
    monkeypatch.setenv("BANK_TIMEOUT_SECONDS", "0.05")
    bank = MockBank()
    agent = build_orchestrator(bank)
    real = bank.get_balance
    monkeypatch.setattr(bank, "get_balance", lambda *a: (time.sleep(0.5), real(*a))[1])
    call, _ = agent.start(AYESHA)
    list(agent.turn(call, "what is my balance"))
    answer = reply(agent.keypad(call, AYESHA_PIN))
    assert "Rs" not in answer and queued(call, "bank_down")


def test_wrong_pins_never_pause_the_bank():
    class Bank:
        def verify_pin(self, number, pin):
            raise WrongPin(2)
    guard = GuardedBank(Bank(), failures_to_open=2)
    for _ in range(5):
        with pytest.raises(WrongPin):
            guard.verify_pin("0300", "0000")
    assert guard.state == "closed"


def test_the_pause_lets_one_call_try_and_closes_when_it_works():
    now = [0.0]

    class Bank:
        down = True

        def get_balance(self, token, account):
            if self.down:
                raise BankUnavailable("down")
            return 5
    bank = Bank()
    guard = GuardedBank(bank, failures_to_open=2, open_seconds=10, clock=lambda: now[0])
    for _ in range(2):
        with pytest.raises(BankUnavailable):
            guard.get_balance("t", "a")
    assert guard.state == "open"
    bank.down = False
    now[0] = 11
    assert guard.get_balance("t", "a") == 5 and guard.state == "closed"


def test_other_names_pass_through_to_the_bank():
    bank = MockBank()
    assert GuardedBank(bank).customer_names() == bank.customer_names()


def test_settings_come_from_the_environment(monkeypatch):
    for name, value in (("BANK_TIMEOUT_SECONDS", "2"), ("BANK_FAILURES_TO_OPEN", "7"), ("BANK_OPEN_SECONDS", "60"),
                        ("BANK_CALLS_PER_SECOND", "50")):
        monkeypatch.setenv(name, value)
    guard = GuardedBank.from_env(MockBank())
    assert (guard.timeout, guard.failures_to_open, guard.open_seconds, guard.calls_per_second) == (2, 7, 60, 50)
