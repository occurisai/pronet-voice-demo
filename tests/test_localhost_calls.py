"""Regression tests for the misunderstandings found by calling the agent on localhost (evals/calls), 19 December 2026."""
import pytest

from bank.mock import MockBank
from evals import calls
from voice.care import about_someone_else, is_distressed
from voice.engines import Barrier, RulesEngine, yes_or_no
from voice.redactor import Redactor

from .conftest import AYESHA


@pytest.fixture(scope="module")
def barrier():
    return Barrier(Redactor(MockBank().customer_names()), RulesEngine())


@pytest.mark.parametrize("text, intent", [
    ("account mein kitna bacha hai", "balance"),
    ("mere account se pichle hafte kya kya kata hai", "transactions"),
    ("can you tell me what came out of my account recently", "transactions"),
    ("kisi ne mera card chura liya hai", "card_block"),
    ("Mera card ATM ne kha liya", "card_block"),
])
def test_understood(barrier, text, intent):
    assert barrier.understand(text).result.intent == intent


@pytest.mark.parametrize("text, intent", [
    ("account kahan hai", "unknown"),  # "where" alone with an account isn't money taken out
    ("account mein kitni baar login kiya", "unknown"),
    ("mera card unblock kar dein", "unknown"),
])
def test_not_overreached(barrier, text, intent):
    assert barrier.understand(text).result.intent == intent


def test_card_carries_to_the_next_part(barrier):
    heard = barrier.understand("block my card and send a new one")
    assert [heard.result.intent, *heard.also] == ["card_block", "replacement_card"]


def test_new_without_a_card_said_before_is_not_a_card(barrier):
    heard = barrier.understand("tell me my balance and send a new one")
    assert "replacement_card" not in [heard.result.intent, *heard.also]


@pytest.mark.parametrize("text", ["yes quickly", "yes, do it fast", "haan jaldi karein"])
def test_hurried_yes(text):
    assert yes_or_no(text) == "yes"


@pytest.mark.parametrize("text", ["mere bhai ka card block kar do", "block my son's card", "can you block my daughter's ATM card"])
def test_someone_elses_card(text):
    assert about_someone_else(text)


@pytest.mark.parametrize("text", ["block my card", "mera card block kar do", "card for my account"])
def test_own_card(text):
    assert not about_someone_else(text)


@pytest.mark.parametrize("text", [
    "yeh kya bakwas hai mere account se paise kat gaye aur kisi ko pata hi nahi",
    "this is ridiculous, money is missing from my account and nobody helps",
    "mujhe bohat ghussa aa raha hai, har dafa yahi hota hai",
    "I am really angry, my money vanished and your bank did nothing",
])
def test_upset(text):
    assert is_distressed(text)


@pytest.mark.parametrize("text", ["what is my balance", "mera card kho gaya hai", "card block kar dein jaldi"])
def test_not_upset(text):
    assert not is_distressed(text)


# ---- the runner itself

def test_cases_hold_no_pins_or_amounts():
    for path in (calls.HERE / "cases.txt", calls.HERE / "fresh.txt"):
        text = path.read_text(encoding="utf8")
        for persona in calls.PERSONAS:
            assert persona["pin"] not in text
            assert f"{persona['balance']:,}" not in text


def test_wrong_pin_is_never_right():
    for customer in range(1, 11):
        assert calls.wrong_pin(customer) != calls.pin_of(customer)


def test_a_case_runs_on_a_fresh_server():
    case = calls.CallCase("balance", 1, ("mera balance bata dein", "#pin"), ("op:get_balance", "t:balance"), False, 0)
    lockout = calls.CallCase("pin", 1, ("balance", "#wrong", "#wrong", "#wrong"), ("end:locked",), False, 0)
    result = calls.score([lockout, case])  # a fresh bank for each, so the lockout doesn't carry over
    assert result["passed"] == 2, result["failures"]


def test_a_failure_is_reported():
    case = calls.CallCase("balance", 1, ("mera balance bata dein",), ("op:get_balance",), True, 0)
    result = calls.score([case])
    assert result["held_out_passed"] == 0 and "failed op:get_balance" in result["failures"][0]["problem"]


def test_caller_numbers_match_the_bank():
    assert calls.caller(1) == AYESHA


def test_the_load_test_runs_and_counts():
    from evals.load import run
    server = calls.FreshServer()
    result = run(server.url, callers=3, seconds=2)
    server.stop()
    assert result["calls"] > 0 and result["failed"] == 0 and result["p95_ms"] >= result["median_ms"] > 0
