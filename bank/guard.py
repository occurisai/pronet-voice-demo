"""Keeps a slow or failing bank from hanging calls: a timeout on every operation, a circuit breaker and a rate limit.

Wraps any BankAdapter, the demo bank or a real one. Every way it refuses is BankUnavailable, which the agent already
turns into "the bank's system isn't answering" and a person. Other errors count as the bank failing and go on unchanged. Answers that are the caller's own business, such as a wrong
PIN, a locked PIN or an expired session, pass straight through and never count as the bank failing.

A change that times out may still have happened at the bank. That is safe because block_card and create_ticket carry
an idempotency key, and the agent never tells the caller a change it hasn't seen confirmed.

Settings, all optional: BANK_TIMEOUT_SECONDS (3), BANK_FAILURES_TO_OPEN (5 failures in a row stop calls to the bank),
BANK_OPEN_SECONDS (30 before one call is tried again) and BANK_CALLS_PER_SECOND (20, all calls together).
"""
from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as Late

from .base import AccessDenied, BankError, BankUnavailable, PinLocked, WrongPin

OPERATIONS = ("verify_pin", "get_balance", "list_transactions", "block_card", "create_ticket", "get_background")
# The caller's own business, not the bank failing.
_ANSWERS = (WrongPin, PinLocked, AccessDenied)


def _number(name: str, default: float) -> float:
    value = os.getenv(name)
    return float(value) if value else default


class GuardedBank:
    def __init__(self, inner, timeout: float = 3, failures_to_open: int = 5, open_seconds: float = 30,
                 calls_per_second: float = 20, clock: Callable[[], float] = time.monotonic, workers: int = 16):
        self.inner = inner
        self.timeout, self.failures_to_open, self.open_seconds = timeout, failures_to_open, open_seconds
        self.calls_per_second = calls_per_second
        self._clock = clock
        self._pool = ThreadPoolExecutor(workers, thread_name_prefix="bank")
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None
        self._trial = False  # one call is testing whether the bank is back
        self._tokens, self._filled_at = calls_per_second, clock()

    @classmethod
    def from_env(cls, inner) -> GuardedBank:
        return cls(inner, _number("BANK_TIMEOUT_SECONDS", 3), int(_number("BANK_FAILURES_TO_OPEN", 5)),
                   _number("BANK_OPEN_SECONDS", 30), _number("BANK_CALLS_PER_SECOND", 20))

    @property
    def state(self) -> str:
        """closed (normal), open (refusing) or trying (one call is testing the bank)."""
        with self._lock:
            return "trying" if self._trial else "open" if self._opened_at is not None else "closed"

    def __getattr__(self, name: str):
        # Anything that isn't a bank operation, such as the demo bank's customer_names, is passed through as it is.
        if name in OPERATIONS:
            return lambda *args, **kwargs: self._call(name, args, kwargs)
        return getattr(self.inner, name)

    def _admit(self) -> bool:
        """True if this call may go to the bank, and whether it is the trial call."""
        now = self._clock()
        with self._lock:
            if self._opened_at is not None:
                if self._trial or now - self._opened_at < self.open_seconds:
                    raise BankUnavailable("the bank is failing, calls to it are paused")
                self._trial = True
            self._tokens = min(self.calls_per_second, self._tokens + (now - self._filled_at) * self.calls_per_second)
            self._filled_at = now
            if self._tokens < 1:
                self._trial = False
                raise BankUnavailable("too many calls to the bank at once")
            self._tokens -= 1
            return self._trial

    def _result(self, ok: bool) -> None:
        with self._lock:
            if ok:
                self._failures, self._opened_at, self._trial = 0, None, False
                return
            self._failures += 1
            if self._trial or self._failures >= self.failures_to_open:
                self._opened_at, self._trial = self._clock(), False

    def _call(self, name: str, args: tuple, kwargs: dict):
        self._admit()
        future = self._pool.submit(getattr(self.inner, name), *args, **kwargs)
        try:
            value = future.result(timeout=self.timeout)
        except Late:
            self._result(False)
            raise BankUnavailable(f"the bank took longer than {self.timeout:g} seconds") from None
        except _ANSWERS:
            self._result(True)
            raise
        except BankError:
            self._result(False)
            raise
        except Exception:
            # Counts as the bank failing, but goes on as it is, so the agent logs what it was.
            self._result(False)
            raise
        self._result(True)
        return value
