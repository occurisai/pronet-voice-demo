"""Common questions (voice/faq.py): only the bank's approved answers are ever spoken."""
import json

import pytest

from bank.mock import MockBank
from server import build_orchestrator
from voice import faq
from voice.features import Features

from .conftest import AYESHA, AYESHA_PIN
from .test_calls import reply


@pytest.fixture
def agent():
    return build_orchestrator(MockBank(), features=Features(faq=True))


def said(call):
    return [e["template"] for e in call.trace if e["event"] == "reply"]


def test_every_topic_starts_with_no_answer():
    data = json.loads(faq.ANSWERS.read_text(encoding="utf8"))
    assert set(data) == set(faq.BY_NAME) and all(e["status"] == "pending" for e in data.values())


def test_a_pending_topic_is_named_and_nothing_is_made_up(agent):
    call, _ = agent.start(AYESHA)
    answer = reply(agent.turn(call, "branch timings kya hain"))
    assert said(call)[-1] == "faq_pending" and "auqaat" in answer.lower() or "اوقات" in answer
    assert not any(ch.isdigit() for ch in answer)


def test_an_approved_answer_is_spoken_word_for_word(agent, monkeypatch):
    approved = {"branch_timings": {"status": "approved", "en": "Our branches open at nine in the morning.",
                                   "ur": "ہماری برانچیں صبح نو بجے کھلتی ہیں۔", "roman": "Hamari branchein subah nau baje khulti hain.",
                                   "approved_by": "Test", "approved_on": "2026-12-20"}}
    monkeypatch.setattr(faq, "answers", lambda: approved)
    call, _ = agent.start(AYESHA)
    answer = reply(agent.turn(call, "what are your branch timings"))
    assert answer.startswith("Our branches open at nine in the morning.") and call.step == "anything_else"


def test_an_approved_answer_needs_every_language_and_who_approved_it(tmp_path, monkeypatch):
    bad = tmp_path / "answers.json"
    bad.write_text(json.dumps({"zakat": {"status": "approved", "en": "Fill the form.", "ur": "", "roman": "",
                                         "approved_by": "", "approved_on": ""}}))
    monkeypatch.setattr(faq, "ANSWERS", bad)
    faq.answers.cache_clear()
    with pytest.raises(ValueError, match="ur, roman, approved_by, approved_on"):
        faq.answers()
    faq.answers.cache_clear()


def test_the_agents_own_requests_are_never_taken_as_common_questions(agent):
    call, _ = agent.start(AYESHA)
    list(agent.turn(call, "mera balance bata dein"))
    assert "Rs" in reply(agent.keypad(call, AYESHA_PIN)) and "faq_pending" not in said(call)


def test_switched_off_it_does_nothing():
    agent = build_orchestrator(MockBank(), features=Features(faq=False))
    call, _ = agent.start(AYESHA)
    list(agent.turn(call, "how do I open an account"))
    assert "faq_pending" not in said(call)


@pytest.mark.parametrize("text, language, words", [
    ("mujhe cheque book chahiye", "ur", "چیک بک"),
    ("I need a new chequebook", "en", "cheque books"),
])
def test_the_answer_follows_the_callers_language(agent, text, language, words):
    call, _ = agent.start(AYESHA)
    answer = reply(agent.turn(call, text))
    last = [e for e in call.trace if e["event"] == "reply"][-1]
    assert words in answer and (last["language"] == "en") == (language == "en")


def test_a_masked_pin_after_a_call_is_a_fraud_question():
    assert faq.topic("kisi ne phone karke mera [PIN]").name == "fraud_call"


def test_abroad_in_urdu_is_not_a_name():
    from voice.redactor import Redactor
    assert "بیرون ملک" in Redactor(MockBank().customer_names()).redact("کیا میرا کارڈ بیرون ملک چلے گا؟")
