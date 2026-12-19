"""Greetings, "are you a robot?", requests the agent can't do, the summary for a person, and what's left after hanging up."""
import json

import pytest
from fastapi.testclient import TestClient

from server import build_orchestrator, create_app
from voice.care import small_talk
from voice.features import Features
from voice.orchestrator import Step

from .conftest import AYESHA, AYESHA_PIN
from .test_care import reply, say


@pytest.fixture
def agent(bank):
    return build_orchestrator(bank, features=Features())


@pytest.mark.parametrize("text,kind", [
    ("Assalam o alaikum", "salaam"), ("السلام علیکم", "salaam"), ("hello", "hello"), ("ہیلو", "hello"),
    ("are you a robot?", "who"), ("tum kaun ho", "who"), ("kya aap insaan hain", "who"), ("آپ کون ہیں", "who"),
    ("aap kya kya kar sakti hain", "able"), ("shukriya", "thanks"), ("شکریہ", "thanks"),
    ("loan chahiye", "cannot"), ("Ali ko paise bhej do", "cannot"), ("علی کو پیسے بھیج دیں", "cannot"),
    ("pay my electricity bill", "cannot"), ("branch ka time kya hai", "cannot"),
    ("aaj mausam kaisa hai", ""), ("haan", ""), ("nahi", ""), ("بلاک", "")])
def test_kinds(text, kind):
    assert small_talk(text) == kind


def test_a_greeting_is_answered_and_never_leads_to_a_handoff(agent):
    call, answer = say(agent, AYESHA, "Assalam o alaikum", "hello", "hello", "hello")
    assert call.step is Step.request and call.unclear == 0
    assert "السلام" in reply(agent.turn(call, "salam"))


def test_a_greeting_with_a_request_goes_straight_to_the_request(agent):
    call, _ = say(agent, AYESHA, "Assalam o alaikum, mera balance batayein")
    assert call.step is Step.pin and call.intent == "balance"


@pytest.mark.parametrize("text", ["are you a robot", "am I talking to a human", "are you a real person"])
def test_the_agent_never_pretends_to_be_a_person(agent, text):
    assert "not a person" in say(agent, AYESHA, text)[1]


def test_an_unsupported_request_does_nothing_at_the_bank(agent):
    call, answer = say(agent, AYESHA, "balance", f"#{AYESHA_PIN}", "send 5000 to Ali")
    assert "can't do that" in answer and call.step is not Step.ended
    assert [e["operation"] for e in call.trace if e["event"] == "bank"] == ["get_balance"]


def test_small_talk_never_confirms_a_block(agent, bank):
    call, _ = say(agent, AYESHA, "block my card", f"#{AYESHA_PIN}", "thank you")
    assert call.step is Step.confirm_block


def test_a_block_made_in_this_call_is_not_reported_as_old_news(agent):
    _, answer = say(agent, AYESHA, "block my card and tell me my balance", f"#{AYESHA_PIN}", "yes")
    assert "request a new card for you" in answer and "still blocked" not in answer


def test_the_person_taking_over_gets_a_masked_summary(agent):
    call, _ = say(agent, AYESHA, "my pin is 4821, tell me my balance", f"#{AYESHA_PIN}", "I want to talk to a person")
    [summary] = [e for e in call.trace if e["event"] == "handoff_summary"]
    assert summary["verified"] and summary["done"] == ["balance"] and summary["caller"] == "***0001"
    text = json.dumps(call.trace, ensure_ascii=False)
    assert not any(secret in text for secret in (AYESHA_PIN, AYESHA, "1,84,250", "184250", "Ayesha"))


def test_a_finished_call_has_no_summary(agent):
    call, _ = say(agent, AYESHA, "balance", f"#{AYESHA_PIN}", "bye")
    assert not [e for e in call.trace if e["event"] == "handoff_summary"]


def test_hanging_up_ends_access(bank):
    client = TestClient(create_app(bank=bank))
    call = client.post("/calls", json={"caller_number": AYESHA}).json()["call_id"]
    client.post(f"/calls/{call}/turns", json={"text": "balance"})
    client.post(f"/calls/{call}/keypad", json={"digits": AYESHA_PIN})
    assert client.post(f"/calls/{call}/end").status_code == 204
    assert client.post(f"/calls/{call}/turns", json={"text": "balance"}).status_code == 409


def test_a_pin_said_aloud_is_not_shown(agent):
    assert "4821" not in agent.safe_to_show("mera pin 4821 hai")
    assert agent.safe_to_show("Mera balance batayein") == "Mera balance batayein"


def test_listening_is_tuned_for_yes_or_no_whenever_that_was_the_question(bank):
    from server import Voice

    class Ears:
        asked: list[bool] = []

        def transcribe(self, audio, answer=False):
            self.asked.append(answer)
            return ["no thanks"]

    class Mouth:
        def speak(self, segments, slow=False):
            return b"", {}

    client = TestClient(create_app(bank=bank, voice=Voice(Ears(), Mouth())))
    call = client.post("/calls", json={"caller_number": AYESHA}).json()["call_id"]
    client.post(f"/calls/{call}/audio", content=b"x")
    client.post(f"/calls/{call}/turns", json={"text": "balance"})
    client.post(f"/calls/{call}/keypad", json={"digits": AYESHA_PIN})
    client.post(f"/calls/{call}/audio", content=b"x")
    assert Ears.asked == [False, True]
