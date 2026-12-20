"""Calls kept in Redis so several copies of the server can run (voice/store.py), with a real redis-server."""
import threading
import time

import pytest
from fastapi.testclient import TestClient

from bank.base import Account, Background, Grant, Problem, Ticket
from bank.mock import MockBank
from evals.redis_server import start_redis
from server import create_app
from voice.care import Sound
from voice.orchestrator import Call, CallBusy, Step
from voice.replies import Segment
from voice.store import MemoryStore, RedisStore, from_json, to_json

from .conftest import AYESHA, AYESHA_PIN

URL = start_redis()
pytestmark = pytest.mark.skipif(URL is None, reason="redis-server isn't installed")


@pytest.fixture
def store():
    s = RedisStore(URL, wait=0.5)
    s._redis.flushdb()
    return s


@pytest.fixture
def copies(store):
    """Two copies of the server, sharing the bank and Redis, both on this computer."""
    bank = MockBank()
    return [TestClient(create_app(bank, store=store), client=("127.0.0.1", 5000)) for _ in range(2)]


def say(web, call, text):
    return [line for line in web.post(f"/calls/{call}/turns", json={"text": text}).text.splitlines()]


def test_everything_about_a_call_survives_the_trip():
    call = Call(AYESHA, step=Step.confirm_block, language="ur", done={"balance"}, queue=["transactions"],
                grant=Grant("tok", (Account("PK1", "current"), Account("PK2", "savings", True)), "1234"),
                background=Background(Problem("declined_funds", "2026-12-01", "Daraz", 5000),
                                      (Ticket("TK1", "replacement card", "open", "2026-12-02"),), None),
                usual=Sound(60.0, 180.0), last=[Segment("ur", "jee")], outbox=[{"text": "hi"}])
    call.log("call_started", caller="***4567")
    again = from_json(to_json(call))
    for name in ("call_id", "step", "language", "done", "queue", "grant", "background", "usual", "last", "outbox", "trace"):
        assert getattr(again, name) == getattr(call, name), name


def test_a_call_started_on_one_copy_goes_on_on_the_other(copies):
    a, b = copies
    call = a.post("/calls", json={"caller_number": AYESHA}).json()["call_id"]
    say(b, call, "what is my balance")
    answer = b.post(f"/calls/{call}/keypad", json={"digits": AYESHA_PIN}).text
    assert "balance" in a.get(f"/calls/{call}/trace").text and "Rs" in answer


def test_a_supervisor_on_the_other_copy_sees_and_takes_the_call(copies):
    a, b = copies
    call = a.post("/calls", json={"caller_number": AYESHA}).json()["call_id"]
    say(a, call, "I want to talk to a real person")
    with b.websocket_connect("/supervisor/live", headers={"origin": "http://testserver"}) as desk:
        waiting = [c for c in desk.receive_json()["calls"] if c["call_id"] == call]
    assert waiting and waiting[0]["step"] == "waiting"
    assert b.post(f"/calls/{call}/takeover").json() == {"step": "person"}
    say(a, call, "hello?")
    assert a.get(f"/calls/{call}/trace").json()[-1]["event"] == "told_person"  # copy A sees the takeover


def test_one_turn_at_a_time_across_copies(store, copies):
    a, b = copies
    call = a.post("/calls", json={"caller_number": AYESHA}).json()["call_id"]
    holding = threading.Event()

    def slow_turn():
        with store.hold(call):
            holding.set()
            time.sleep(1.5)
    t = threading.Thread(target=slow_turn)
    t.start()
    holding.wait()
    assert b.post(f"/calls/{call}/turns", json={"text": "balance"}).status_code == 409
    t.join()
    assert b.post(f"/calls/{call}/turns", json={"text": "balance"}).status_code == 200


def test_a_failed_turn_lets_go_of_the_call(copies):
    a, b = copies
    call = a.post("/calls", json={"caller_number": AYESHA}).json()["call_id"]
    say(a, call, "what is my balance")
    for _ in range(3):
        a.post(f"/calls/{call}/keypad", json={"digits": "0000"})  # wrong PINs: the call ends locked
    assert a.app.state.store.get(call).step is Step.ended
    assert b.post(f"/calls/{call}/turns", json={"text": "hello"}).status_code == 409  # ended
    assert b.post(f"/calls/{call}/turns", json={"text": "hello"}).status_code == 409  # and not stuck busy
    started = time.monotonic()
    b.post(f"/calls/{call}/turns", json={"text": "hello"})
    assert time.monotonic() - started < 0.4


def test_a_forgotten_call_is_gone(store):
    short = RedisStore(URL, ttl=1)
    call = Call(AYESHA)
    call.log("call_started", caller="***4567")
    short.put(call)
    assert short.get(call.call_id) is not None
    time.sleep(1.3)
    assert short.get(call.call_id) is None and call.call_id not in [c.call_id for c in short.all()]


def test_the_busy_lock_frees_itself_if_a_copy_dies(store, monkeypatch):
    import voice.store
    monkeypatch.setattr(voice.store, "LOCK_SECONDS", 1)
    store._redis.set("lock:dead", "someone", px=1000)
    with pytest.raises(CallBusy):
        with store.hold("dead"):
            pass
    time.sleep(1.1)
    with store.hold("dead"):
        pass


def test_one_copy_without_redis_works_as_before(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    app = create_app(MockBank())
    assert isinstance(app.state.store, MemoryStore)


def test_the_oldest_calls_go_first(store):
    small = RedisStore(URL, limit=3)
    ids = []
    for i in range(5):
        call = Call(AYESHA)
        call.trace.append({"event": "call_started", "at": f"2026-12-20T00:00:0{i}+00:00", "call_id": call.call_id})
        small.put(call)
        ids.append(call.call_id)
    assert [c.call_id for c in small.all()] == ids[2:]


def test_a_phone_call_kept_in_redis_keeps_its_barge_in_and_summary(monkeypatch):
    """Found on 20 December: with Redis, the barge-in note was lost and the queue summary came back empty."""
    from evals.phone_check import phone_case
    monkeypatch.setenv("REDIS_URL", URL)
    assert phone_case("barge-in", "slowvoice; talkover:balance", "barge stt:1") == ""
    assert phone_case("summary", "say:transactions; keys:#pin; say:mujhe kisi insaan se baat karni hai",
                      "next:queue summary:transactions summary:pin_checked") == ""
