"""Where live calls are kept: in this process (the default), or in Redis so that more than one copy of the server can run.

    REDIS_URL=redis://redis:6379/0     # shared by every copy. Leave empty for one copy
    CALL_TTL_SECONDS=3600              # a call nobody touched for this long is forgotten

With Redis, every request loads the call fresh, holds a lock on it across copies while it runs, and saves it after.
A second request for the same call meanwhile gets "still answering" (409), as it does within one copy.

The saved call holds the bank's short-lived token for the caller, so Redis must sit on the private network with the
servers, with a password, and never be reachable from outside. The token expires with the bank session anyway.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, fields

from bank.base import Account, Background, Grant, Problem, Ticket

from .care import Sound
from .orchestrator import Call, CallBusy, Step
from .replies import Segment

MAX_CALLS = 500
LOCK_SECONDS = 30  # a lock left by a copy that died frees itself after this


def to_json(call: Call) -> str:
    data = {f.name: getattr(call, f.name) for f in fields(Call) if f.name != "lock"}
    data["step"] = call.step.value
    data["done"] = sorted(call.done)
    data["grant"] = None if call.grant is None else {"token": call.grant.token, "card_last4": call.grant.card_last4,
                                                       "accounts": [asdict(a) for a in call.grant.accounts]}
    data["background"] = None if call.background is None else asdict(call.background)
    data["usual"] = None if call.usual is None else asdict(call.usual)
    data["last"] = [asdict(s) for s in call.last]
    return json.dumps(data, ensure_ascii=False)


def from_json(text: str) -> Call:
    data = json.loads(text)
    data["step"] = Step(data["step"])
    data["done"] = set(data["done"])
    if g := data["grant"]:
        data["grant"] = Grant(g["token"], tuple(Account(**a) for a in g["accounts"]), g["card_last4"])
    if b := data["background"]:
        data["background"] = Background(Problem(**b["problem"]) if b["problem"] else None,
                                        tuple(Ticket(**t) for t in b["tickets"]), b["blocked_on"])
    if u := data["usual"]:
        data["usual"] = Sound(**u)
    data["last"] = [Segment(**s) for s in data["last"]]
    return Call(**data)


class MemoryStore:
    """One copy of the server: the calls are the objects themselves, and the call's own lock is enough."""
    shared = False

    def __init__(self, limit: int = MAX_CALLS) -> None:
        self._calls: OrderedDict[str, Call] = OrderedDict()
        self._lock = threading.Lock()
        self.limit = limit

    def get(self, call_id: str) -> Call | None:
        return self._calls.get(call_id)

    def put(self, call: Call) -> None:
        with self._lock:
            self._calls[call.call_id] = call
            while len(self._calls) > self.limit:
                self._calls.popitem(last=False)  # the oldest go first

    def all(self) -> list[Call]:
        with self._lock:
            return list(self._calls.values())

    @contextmanager
    def hold(self, call_id: str) -> Iterator[None]:
        yield


class RedisStore:
    """Several copies of the server: calls live in Redis, and a lock in Redis keeps one turn at a time per call."""
    shared = True
    _RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"

    def __init__(self, url: str, ttl: int = 3600, limit: int = MAX_CALLS, wait: float = 10) -> None:
        import redis
        self._redis = redis.Redis.from_url(url, decode_responses=True, socket_timeout=5)
        self.ttl, self.limit, self.wait = ttl, limit, wait

    def get(self, call_id: str) -> Call | None:
        text = self._redis.get(f"call:{call_id}")
        return from_json(text) if text else None

    def put(self, call: Call) -> None:
        started = call.trace[0]["at"] if call.trace else ""
        with self._redis.pipeline() as p:
            p.set(f"call:{call.call_id}", to_json(call), ex=self.ttl)
            p.zadd("calls", {call.call_id: _order(started)}, nx=True)
            p.zremrangebyrank("calls", 0, -self.limit - 1)  # the oldest go first
            p.execute()

    def all(self) -> list[Call]:
        ids = self._redis.zrange("calls", 0, -1)
        texts = self._redis.mget([f"call:{i}" for i in ids]) if ids else []
        gone = [i for i, t in zip(ids, texts) if t is None]
        if gone:
            self._redis.zrem("calls", *gone)
        return [from_json(t) for t in texts if t]

    @contextmanager
    def hold(self, call_id: str) -> Iterator[None]:
        """One turn at a time for this call, across every copy. CallBusy if another turn doesn't finish in time."""
        key, token = f"lock:{call_id}", secrets.token_hex(8)
        lock = self._redis.lock(key, timeout=LOCK_SECONDS, blocking_timeout=self.wait)
        if not lock.acquire(token=token):
            raise CallBusy
        try:
            yield
        finally:
            self._redis.eval(self._RELEASE, 1, key, token)


def _order(started: str) -> float:
    """Calls in the order they started, from the ISO time in the trace."""
    from datetime import datetime
    return datetime.fromisoformat(started).timestamp() if started else 0.0


def make_store() -> MemoryStore | RedisStore:
    url = os.getenv("REDIS_URL")
    if not url:
        return MemoryStore()
    return RedisStore(url, int(os.getenv("CALL_TTL_SECONDS") or 3600))
