import json

import pytest
from fastapi.testclient import TestClient

from server import create_app
from voice.orchestrator import CallEnded, Step

from .conftest import AYESHA, AYESHA_PIN, BILAL, BILAL_PIN


def verified(agent, request, number=AYESHA, pin=AYESHA_PIN):
    call, _ = agent.start(number)
    agent.turn(call, request)
    return call, agent.keypad(call, pin)


def events(call, name):
    return [e for e in call.trace if e["event"] == name]


def card_status(bank, number=AYESHA):
    return bank._by_phone[number]["card_status"]


def test_full_balance_call(agent):
    call, greeting = agent.start(AYESHA)
    assert "welcome" in greeting
    assert "keypad" in agent.turn(call, "what is my balance")
    reply = agent.keypad(call, AYESHA_PIN)
    assert "PKR 184,250" in reply and "Anything else?" in reply
    assert "10,035" in agent.turn(call, "recent transactions")  # no second PIN in the same call
    assert "Goodbye" in agent.turn(call, "no thanks")
    assert events(call, "call_ended")[0]["outcome"] == "completed"
    with pytest.raises(CallEnded):
        agent.turn(call, "balance")


@pytest.mark.parametrize("text", ["mera balance bata dein", "میرا بیلنس بتا دیں"])
def test_urdu_callers_hear_urdu(agent, text):
    _, reply = verified(agent, text)
    assert "آپ کا بیلنس 184,250 روپے ہے" in reply


def test_one_english_word_does_not_switch_an_urdu_call(agent):
    call, _ = verified(agent, "mera balance bata dein")
    assert "آپ کا بیلنس" in agent.turn(call, "balance")
    assert "Your balance" in agent.turn(call, "what is my balance")


def test_urdu_transactions(agent):
    _, reply = verified(agent, "میری ٹرانزیکشنز دکھائیں")
    assert "17 دسمبر، موبائل لوڈ، 1,035 روپے خرچ" in reply


def test_three_wrong_pins_lock_and_alert(agent):
    call, _ = agent.start(AYESHA)
    agent.turn(call, "balance")
    assert "Tries left: 2" in agent.keypad(call, "0000")
    assert "Tries left: 1" in agent.keypad(call, "0000")
    assert "locked" in agent.keypad(call, "0000")
    assert call.step is Step.ended and events(call, "alert")[0]["kind"] == "pin_lockout"
    _, reply = verified(agent, "balance")  # a new call with the right PIN is still locked
    assert "locked" in reply and "184,250" not in reply


def test_hanging_up_does_not_give_more_tries(agent):
    for _ in range(2):
        verified(agent, "balance", pin="0000")
    _, reply = verified(agent, "balance", pin="0000")
    assert "locked" in reply


def test_malformed_keypad_entry_is_not_a_try(agent):
    call, _ = agent.start(AYESHA)
    agent.turn(call, "balance")
    for entry in ("", "12", "48211", "abcd", "۴۸۲۱"):
        assert "4-digit" in agent.keypad(call, entry)
    assert "184,250" in agent.keypad(call, AYESHA_PIN)


def test_speech_at_the_pin_step_goes_nowhere(agent, monkeypatch):
    call, _ = agent.start(AYESHA)
    agent.turn(call, "balance")
    monkeypatch.setattr(agent._barrier, "understand", lambda text: pytest.fail("engine was asked"))
    assert "keypad" in agent.turn(call, "bara chauntees")
    assert "chauntees" not in json.dumps(call.trace)


def test_unclear_twice_hands_off(agent):
    call, _ = agent.start(AYESHA)
    assert "didn't understand" in agent.turn(call, "what is the weather")
    assert "agent" in agent.turn(call, "tell me a joke")
    assert events(call, "call_ended")[0]["outcome"] == "handoff"


def test_understanding_resets_the_unclear_count(agent):
    call, _ = agent.start(AYESHA)
    agent.turn(call, "what is the weather")
    agent.turn(call, "balance")
    agent.keypad(call, AYESHA_PIN)
    assert "didn't understand" in agent.turn(call, "what is the weather")


@pytest.mark.parametrize("down_after_pin", [False, True])
def test_bank_outage_gives_a_safe_message(agent, bank, down_after_pin):
    call, _ = agent.start(AYESHA)
    agent.turn(call, "balance")
    if down_after_pin:
        agent.keypad(call, AYESHA_PIN)
    bank.outage = True
    reply = agent.turn(call, "balance") if down_after_pin else agent.keypad(call, AYESHA_PIN)
    assert "can't reach the bank" in reply and "PKR" not in reply and call.step is Step.ended


def test_unexpected_error_hands_off(agent, bank, monkeypatch):
    monkeypatch.setattr(bank, "get_balance", lambda *a: 1 / 0)
    call, reply = verified(agent, "balance")
    assert "agent" in reply and events(call, "error")[0]["error"] == "ZeroDivisionError"


def test_card_block_needs_an_explicit_yes(agent, bank):
    call, reply = verified(agent, "block my card")
    assert "yes or no" in reply and card_status(bank) == "active"
    assert "yes or no" in agent.turn(call, "hmm, block card")
    assert card_status(bank) == "active"
    assert "9013 is blocked" in agent.turn(call, "yes")
    assert card_status(bank) == "blocked"


@pytest.mark.parametrize("answer", ["no", "nahi", "haan nahi ruko", "نہیں"])
def test_card_block_declined(agent, bank, answer):
    call, _ = verified(agent, "block my card")
    agent.turn(call, answer)
    assert card_status(bank) == "active" and call.step is Step.anything_else


def test_card_block_twice_in_a_call_blocks_once(agent, bank):
    call, _ = verified(agent, "mera card block kar do")
    first = agent.turn(call, "haan")
    agent.turn(call, "card block kar do")
    assert agent.turn(call, "haan") == first
    assert len(bank._blocks) == 1


def test_outage_during_block_never_claims_success(agent, bank):
    call, _ = verified(agent, "block my card")
    bank.outage = True
    reply = agent.turn(call, "yes")
    assert "could not confirm" in reply and "is blocked. Your reference" not in reply


def test_expired_session_asks_for_the_pin_again(agent, bank):
    bank.session_seconds = 0
    call, reply = verified(agent, "balance")
    assert "session has expired" in reply and "PKR" not in reply
    bank.session_seconds = 300
    assert "184,250" in agent.keypad(call, AYESHA_PIN)


def test_calls_do_not_share_state(agent):
    a, _ = agent.start(AYESHA)
    b, _ = agent.start(BILAL)
    agent.turn(a, "balance")
    assert b.step is Step.request
    agent.turn(b, "میرا بیلنس بتا دیں")
    assert "184,250" in agent.keypad(a, AYESHA_PIN)
    assert b.grant is None and b.step is Step.pin
    reply = agent.keypad(b, BILAL_PIN)
    assert "52,900" in reply and "184,250" not in reply
    assert (a.language, b.language) == ("en", "ur")
    assert {e["call_id"] for e in a.trace}.isdisjoint(e["call_id"] for e in b.trace)


def test_trace_has_no_customer_data(agent, caplog):
    caplog.set_level("INFO", logger="audit")
    call, _ = agent.start(AYESHA)
    agent.turn(call, "I am Ayesha Khan, account 00990100001714, pin 4821, cnic 12345-1234567-1, balance")
    agent.keypad(call, "9999")
    agent.keypad(call, AYESHA_PIN)
    agent.turn(call, "transactions")
    agent.turn(call, "no")
    for log in (json.dumps(call.trace), caplog.text):
        for secret in ("4821", "9999", "00990100001714", AYESHA, "12345", "yesha", "184,250", "184250"):
            assert secret not in log
    assert events(call, "pin_check")[-1]["account"] == "***1714"
    assert all(e["call_id"] == call.call_id and e["at"] for e in call.trace)
    assert call.grant is None and call.caller_number == ""


def test_http_call(bank):
    client = TestClient(create_app(bank))
    assert client.get("/health").status_code == 200
    started = client.post("/calls", json={"caller_number": AYESHA})
    assert started.status_code == 201
    url = f"/calls/{started.json()['call_id']}"
    assert client.post(f"{url}/turns", json={"text": "mera balance bata dein"}).json()["step"] == "pin"
    reply = client.post(f"{url}/keypad", json={"digits": AYESHA_PIN}).json()
    assert "184,250" in reply["reply"] and not reply["ended"]
    assert client.post(f"{url}/turns", json={"text": "nahi"}).json()["ended"]
    assert client.post(f"{url}/turns", json={"text": "balance"}).status_code == 409
    assert client.get(f"{url}/trace").json()[-1]["event"] == "call_ended"
    assert client.get("/calls/unknown/trace").status_code == 404


def test_http_errors_do_not_echo_the_keypad(bank):
    client = TestClient(create_app(bank))
    call_id = client.post("/calls", json={"caller_number": AYESHA}).json()["call_id"]
    bad = client.post(f"/calls/{call_id}/keypad", json={"digits": "48214821482148214821"})
    assert bad.status_code == 422 and "4821" not in bad.text
