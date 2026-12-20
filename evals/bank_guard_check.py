"""Plays one case from evals/bank_guard/cases.txt against the guard, with a fake bank and a fake clock."""
from __future__ import annotations

import time

from bank.base import BankUnavailable, PinLocked, SessionExpired, WrongPin
from bank.guard import GuardedBank

TIMEOUT = 0.05


class FakeBank:
    def __init__(self) -> None:
        self.next = "ok"

    def get_balance(self, token: str, account: str) -> int:
        match self.next:
            case "slow":
                time.sleep(TIMEOUT * 4)
            case "down":
                raise BankUnavailable("down")
            case "crash":
                raise RuntimeError("crash")
            case "wrongpin":
                raise WrongPin(2)
            case "locked":
                raise PinLocked()
            case "expired":
                raise SessionExpired()
        return 1


def guard_case(kind: str, steps: str, expected: str) -> str:
    now = [1000.0]
    bank = FakeBank()
    guard = GuardedBank(bank, timeout=TIMEOUT, failures_to_open=3, open_seconds=30, calls_per_second=5, clock=lambda: now[0])
    got = []

    def one(what: str) -> None:
        bank.next = what
        try:
            guard.get_balance("token", "account")
            got.append("ok")
        except BankUnavailable:
            got.append("unavailable")
        except WrongPin:
            got.append("wrongpin")
        except PinLocked:
            got.append("locked")
        except SessionExpired:
            got.append("expired")
        except RuntimeError:
            got.append("crash")

    for step in steps.split():
        if step.startswith("wait:"):
            now[0] += float(step[5:])
        elif step.startswith("burst:"):
            for _ in range(int(step[6:])):
                one("ok")
        else:
            one(step)
            now[0] += 0.25  # calls one after another, a quarter of a second apart
    return "" if " ".join(got) == expected else f"got {' '.join(got)}"
