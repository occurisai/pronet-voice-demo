"""The supervisor page: live calls, takeover, scores, analytics and savings."""
import json
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import server
from server import create_app
from voice.features import Features
from voice.insights import Costs

from .conftest import AYESHA, AYESHA_PIN

HOME = {"origin": "http://testserver"}


@pytest.fixture
def web(bank, monkeypatch):
    monkeypatch.setattr(server, "load_features", lambda: Features())
    with TestClient(create_app(bank)) as client:
        yield client


def start(web):
    return web.post("/calls", json={"caller_number": AYESHA}).json()["call_id"]


def say(web, call, text):
    return [json.loads(line) for line in web.post(f"/calls/{call}/turns", json={"text": text}).text.splitlines()][-1]



def test_a_supervisor_takes_a_call_talks_and_gives_it_back(web):
    call = start(web)
    with web.websocket_connect("/supervisor/live", headers=HOME) as desk, web.websocket_connect(f"/calls/{call}/live", headers=HOME) as caller:
        assert desk.receive_json()["calls"][0]["call_id"] == call
        say(web, call, "what is my balance")
        web.post(f"/calls/{call}/keypad", json={"digits": AYESHA_PIN})
        assert web.post(f"/calls/{call}/takeover").json() == {"step": "person"}
        assert "joining the call" in caller.receive_json()["lines"][0]["text"]
        assert say(web, call, "my pin is 4821, please help")["segments"] == []  # the agent stays quiet
        for _ in range(2):  # the same words twice must both arrive
            web.post(f"/calls/{call}/say", json={"text": "How can I help?"})
            assert caller.receive_json()["lines"][0]["text"] == "How can I help?"
        assert web.post(f"/calls/{call}/handback").json() == {"step": "anything_else"}
        assert "back to help" in caller.receive_json()["lines"][0]["text"]
        seen = desk.receive_json()
        while not any("The agent has the call again" == line["text"] for line in seen["calls"][0]["lines"]):
            seen = desk.receive_json()
    text = json.dumps(seen, ensure_ascii=False)
    assert "please help" in text and "•••" in text
    assert not any(secret in text for secret in (AYESHA_PIN, "1,84,250", "Khan", AYESHA))


def test_closing_the_callers_page_hangs_up(web):
    call = start(web)
    with web.websocket_connect(f"/calls/{call}/live", headers=HOME):
        pass
    for _ in range(40):
        if web.get(f"/calls/{call}/trace").json()[-1].get("outcome") == "hung_up":
            break
        time.sleep(0.05)
    assert web.get(f"/calls/{call}/trace").json()[-1]["outcome"] == "hung_up"
    assert web.post(f"/calls/{call}/takeover").status_code == 409


@pytest.mark.parametrize("headers", [{}, {"origin": "https://evil.example"}])
def test_other_websites_cannot_listen(web, headers):
    call = start(web)
    for path in ("/supervisor/live", f"/calls/{call}/live"):
        with pytest.raises(WebSocketDisconnect), web.websocket_connect(path, headers=headers):
            pass
    assert web.get(f"/calls/{call}/trace").json()[-1]["event"] != "call_ended"


def test_taking_a_call_that_is_not_there(web):
    assert web.post("/calls/nope/takeover").status_code == 404
    call = start(web)
    assert web.post(f"/calls/{call}/say", json={"text": "hi"}).status_code == 409


def test_scores_list_and_one_call(web):
    call = start(web)
    say(web, call, "what is my balance")
    web.post(f"/calls/{call}/keypad", json={"digits": AYESHA_PIN})
    say(web, call, "no, goodbye")
    rows = web.get("/desk/calls?limit=3").json()
    assert rows["total"] == 501 and rows["calls"][0]["id"] == call and not rows["calls"][0]["made_up"]
    assert rows["calls"][0]["compliant"] and rows["calls"][0]["service"] == 100
    assert all(c["passed"] for c in web.get(f"/desk/calls/{call}").json()["checks"])
    assert web.get("/desk/calls/nope").status_code == 404
    numbers = web.get("/desk/analytics").json()
    assert (numbers["made_up"], numbers["real"], numbers["calls"]) == (500, 1, 501)


def test_the_made_up_calls_hold_no_private_details(web):
    assert web.get("/desk/analytics").json()["compliant_share"] == 1  # includes the check for unmasked numbers
    assert "Khan" not in server.PAGE.parents[1].joinpath("bank/past_calls.jsonl").read_text(encoding="utf8")


def test_savings_refuse_impossible_numbers(web):
    assert web.post("/desk/savings", json=Costs().model_dump()).json()["saved"] == 2_000_000
    assert web.post("/desk/savings", json={"alone_share": 1.5}).status_code == 422


def test_sections_that_are_off_do_not_exist(bank, monkeypatch):
    monkeypatch.setattr(server, "load_features", lambda: Features(*[False] * 11))
    web = TestClient(create_app(bank))
    call = start(web)
    assert web.get("/desk").json()["takeover"] is False
    assert web.post(f"/calls/{call}/takeover").status_code == 404
    assert [web.get(f"/desk/{name}").status_code for name in ("calls", "analytics", "savings")] == [404] * 3
