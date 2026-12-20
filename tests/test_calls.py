import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from cli import read_pin
from server import create_app
from voice.orchestrator import CallBusy, CallEnded, Step
from voice.replies import plain

from .conftest import AYESHA, AYESHA_PIN, BILAL, BILAL_PIN, ROOT, card_status, queued, tickets

BALANCE = "Rs 1,84,250"
BALANCE_SPOKEN = "one lakh eighty-four thousand two hundred fifty rupees"


def reply(events):
    """The text of the last event, which must be the only reply."""
    events = list(events)
    assert [e.kind for e in events] in (["reply"], ["filler", "reply"])
    return plain(events[-1].segments)


def verified(agent, request, number=AYESHA, pin=AYESHA_PIN):
    call, _ = agent.start(number)
    reply(agent.turn(call, request))
    return call, reply(agent.keypad(call, pin))


def events(call, name):
    return [e for e in call.trace if e["event"] == name]


# ---- the basic flow

def test_full_balance_call(agent):
    call, greeting = agent.start(AYESHA)
    assert "Demo Bank" in plain(greeting)
    assert "keypad" in reply(agent.turn(call, "what is my balance"))
    assert BALANCE in reply(agent.keypad(call, AYESHA_PIN))
    assert "Your last 3 transactions: 17 Dec, Jazz mobile load, Rs 1,000." in reply(agent.turn(call, "recent transactions"))  # no second PIN
    assert "Goodbye" in reply(agent.turn(call, "no thanks"))
    assert events(call, "call_ended")[0]["outcome"] == "completed"
    with pytest.raises(CallEnded):
        reply(agent.turn(call, "balance"))


def test_three_wrong_pins_lock_and_alert(agent):
    call, _ = agent.start(AYESHA)
    reply(agent.turn(call, "balance"))
    assert "didn't match. Please try again, you have 2 tries left" in reply(agent.keypad(call, "0000"))
    assert "you have 1 try left" in reply(agent.keypad(call, "0000"))
    assert "locked" in reply(agent.keypad(call, "0000"))
    assert call.step is Step.ended and events(call, "alert")[0]["kind"] == "pin_lockout"
    _, answer = verified(agent, "balance")  # a new call with the right PIN is still locked
    assert "locked" in answer and BALANCE not in answer


def test_hanging_up_does_not_give_more_tries(agent):
    for _ in range(2):
        verified(agent, "balance", pin="0000")
    assert "locked" in verified(agent, "balance", pin="0000")[1]


def test_malformed_keypad_entry_is_not_a_try(agent):
    call, _ = agent.start(AYESHA)
    reply(agent.turn(call, "balance"))
    assert reply(agent.keypad(call, "")) == "I didn't get a PIN, please enter 4 digits."
    for entry in ("12", "48211", "abcd", "۴۸۲۱"):
        assert "PIN should be 4 digits" in reply(agent.keypad(call, entry))
    assert BALANCE in reply(agent.keypad(call, AYESHA_PIN))


def test_speech_at_the_pin_step_goes_nowhere(agent, monkeypatch):
    call, _ = agent.start(AYESHA)
    reply(agent.turn(call, "balance"))
    monkeypatch.setattr(agent._barrier, "understand", lambda text: pytest.fail("engine was asked"))
    assert "keypad" in reply(agent.turn(call, "bara chauntees"))
    assert "chauntees" not in json.dumps(call.trace)


# ---- language

@pytest.mark.parametrize("text", ["mera balance bata dein", "میرا بیلنس بتا دیں"])
def test_urdu_callers_hear_urdu_with_english_amounts(agent, text):
    call, _ = agent.start(AYESHA)
    reply(agent.turn(call, text))
    segments = list(agent.keypad(call, AYESHA_PIN))[-1].segments
    assert [s.lang for s in segments] == ["ur", "en", "ur"]
    assert segments[0].spoken == "آپ کا بیلنس"
    assert (segments[1].spoken, segments[1].display) == (BALANCE_SPOKEN, BALANCE)


def test_language_can_switch_mid_call(agent):
    call, _ = verified(agent, "what is my balance")
    assert "آپ کی آخری 3 transactions" in reply(agent.turn(call, "meri transactions batao"))
    assert "آپ کا بیلنس" in reply(agent.turn(call, "balance"))  # one English word doesn't switch back
    assert "Your balance" in reply(agent.turn(call, "what is my balance"))


# ---- different kinds of customer

def test_two_accounts_are_both_read_out(agent):
    _, answer = verified(agent, "what is my balance", "03000000006", "5182")
    assert "Your current account ending 2160 has Rs 1,37,600." in answer and "Your savings account ending" in answer


def test_dormant_account_says_so(agent):
    _, answer = verified(agent, "what is my balance", "03000000008", "8093")
    assert "Rs 41,200. This account is dormant." in answer


def test_crore_balance(agent):
    _, answer = verified(agent, "mera balance bata dein", "03000000004", "6240")
    assert "Rs 1,28,47,300" in answer


def test_loan_installment_shows_in_transactions(agent):
    _, answer = verified(agent, "recent transactions please", "03000000007", "2746")
    assert "Car loan installment" in answer


def test_already_blocked_card_gives_its_reference(agent):
    call, _ = verified(agent, "block my card", "03000000005", "3517")
    assert "9057 is blocked. Your reference is CB05-" in reply(agent.turn(call, "yes"))


# ---- filler

def test_filler_comes_before_the_bank_is_asked(agent, bank, monkeypatch):
    asked = []
    for name in ("verify_pin", "get_balance", "list_transactions", "block_card", "create_ticket"):
        real = getattr(bank, name)
        monkeypatch.setattr(bank, name, lambda *a, _n=name, _r=real: asked.append(_n) or _r(*a))
    call, _ = agent.start(AYESHA)
    assert [e.kind for e in agent.turn(call, "mera balance batao")] == ["reply"]  # no lookup, no filler
    for step, value, expected in [
        (agent.keypad, AYESHA_PIN, ["verify_pin", "get_balance"]),
        (agent.turn, "transactions", ["list_transactions"]),
        (agent.turn, "card block", []),
        (agent.turn, "haan", ["block_card"]),
        (agent.turn, "haan", ["create_ticket"]),
    ]:
        asked.clear()
        turn = step(call, value)
        first = next(turn)
        assert asked == []
        if expected:
            assert first.kind == "filler" and "ایک لمحہ" in plain(first.segments)
        assert [e.kind for e in turn] == (["reply"] if expected else [])
        assert asked == expected


# ---- not understood

def test_ask_again_then_rephrase_with_keypad_then_handoff(agent):
    call, _ = agent.start(AYESHA)
    assert "say that again" in reply(agent.turn(call, "what is the weather"))
    menu = reply(agent.turn(call, "tell me a joke"))
    assert "press 1 for your balance, 2 for recent transactions, 3 to block your card, 4 for a new card, or 5 for an agent" in menu
    assert "agent" in reply(agent.turn(call, "sing a song"))
    assert queued(call, "handoff")


def test_urdu_caller_is_asked_again_in_urdu(agent):
    call, _ = agent.start(AYESHA)
    assert "دوبارہ بتائیے" in reply(agent.turn(call, "mujhe kya karna hai"))
    assert "دبائیں" in reply(agent.turn(call, "mujhe kya karna hai"))


@pytest.mark.parametrize("digit, expected", [
    ("1", BALANCE), ("2", "last 3 transactions"), ("3", "9013? Say yes or no"), ("4", "new card is logged")])
def test_keypad_menu(agent, digit, expected):
    call, _ = agent.start(AYESHA)
    reply(agent.turn(call, "what is the weather"))
    reply(agent.turn(call, "what is the weather"))
    assert "PIN" in reply(agent.keypad(call, digit))
    assert expected in reply(agent.keypad(call, AYESHA_PIN))


def test_speech_still_works_at_the_menu_and_a_bad_key_hands_off(agent):
    for action, value, expected in ((agent.turn, "balance", "PIN"), (agent.keypad, "9", "agent")):
        call, _ = agent.start(AYESHA)
        reply(agent.turn(call, "what is the weather"))
        reply(agent.turn(call, "what is the weather"))
        assert expected in reply(action(call, value))


def test_keypad_is_not_a_menu_until_offered(agent):
    call, _ = agent.start(AYESHA)
    assert "don't need the keypad" in reply(agent.keypad(call, "1"))


def test_understanding_resets_the_unclear_count(agent):
    call, _ = agent.start(AYESHA)
    reply(agent.turn(call, "what is the weather"))
    reply(agent.turn(call, "balance"))
    reply(agent.keypad(call, AYESHA_PIN))
    assert "say that again" in reply(agent.turn(call, "what is the weather"))


# ---- bank trouble

@pytest.mark.parametrize("down_after_pin", [False, True])
def test_bank_outage_gives_a_safe_message(agent, bank, down_after_pin):
    call, _ = agent.start(AYESHA)
    reply(agent.turn(call, "balance"))
    if down_after_pin:
        reply(agent.keypad(call, AYESHA_PIN))
    bank.outage = True
    answer = reply(agent.turn(call, "balance") if down_after_pin else agent.keypad(call, AYESHA_PIN))
    assert "can't reach the bank" in answer and "Rs" not in answer and queued(call, "bank_down")


def test_unexpected_error_hands_off(agent, bank, monkeypatch):
    monkeypatch.setattr(bank, "get_balance", lambda *a: 1 / 0)
    call, answer = verified(agent, "balance")
    assert "agent" in answer and events(call, "error")[0]["error"] == "ZeroDivisionError"


def test_expired_session_asks_for_the_pin_again(agent, bank):
    bank.session_seconds = 0
    call, answer = verified(agent, "balance")
    assert "session has expired" in answer and "Rs" not in answer
    bank.session_seconds = 300
    assert BALANCE in reply(agent.keypad(call, AYESHA_PIN))


# ---- card block

def test_card_block_needs_an_explicit_yes(agent, bank):
    call, answer = verified(agent, "block my card")
    assert "card ending 9013? Say yes or no" in answer and card_status(bank) == "active"
    assert "yes or no" in reply(agent.turn(call, "hmm, block card"))
    assert card_status(bank) == "active"
    assert "9013 is blocked" in reply(agent.turn(call, "yes"))
    assert card_status(bank) == "blocked"


def test_confirmation_unclear_three_times_hands_off_without_blocking(agent, bank):
    call, _ = verified(agent, "block my card")
    for _ in range(2):
        assert "press 1 for yes" in reply(agent.turn(call, "hmm"))
    assert "agent" in reply(agent.turn(call, "hmm")) and card_status(bank) == "active"


@pytest.mark.parametrize("answer", ["haan", "ji", "جی ہاں", "yes"])
def test_card_block_confirmed(agent, bank, answer):
    call, question = verified(agent, "mera card block kar do")
    assert "9013" in question and "ہاں یا نہیں" in question
    reply(agent.turn(call, answer))
    assert card_status(bank) == "blocked"


@pytest.mark.parametrize("answer", ["no", "nahi", "haan nahi ruko", "نہیں"])
def test_card_block_declined(agent, bank, answer):
    call, _ = verified(agent, "block my card")
    reply(agent.turn(call, answer))
    assert "not_blocked" in [e["template"] for e in events(call, "reply")]
    assert card_status(bank) == "active" and call.step is Step.anything_else


def test_card_block_twice_in_a_call_blocks_once(agent, bank):
    call, _ = verified(agent, "mera card block kar do")
    first = reply(agent.turn(call, "haan"))
    reply(agent.turn(call, "card block kar do"))
    assert reply(agent.turn(call, "haan")) == first
    assert len(bank._blocks) == 1


def test_outage_during_block_never_claims_success(agent, bank):
    call, _ = verified(agent, "block my card")
    bank.outage = True
    answer = reply(agent.turn(call, "yes"))
    assert "could not confirm" in answer and "Your reference" not in answer


@pytest.mark.parametrize("text, calm", [
    ("my card is stolen", "Don't worry"), ("card chori ho gaya", "فکر نہ کریں"),
    ("card gum gaya", "فکر نہ کریں"), ("میرا کارڈ چوری ہو گیا ہے", "فکر نہ کریں")])
def test_stolen_card_goes_straight_to_pin_then_confirmation(agent, bank, text, calm):
    call, _ = agent.start(AYESHA)
    assert reply(agent.turn(call, text)).startswith(calm) and call.step is Step.pin
    assert "9013" in reply(agent.keypad(call, AYESHA_PIN))
    assert card_status(bank) == "active"
    reply(agent.turn(call, "haan"))
    assert card_status(bank) == "blocked"


def test_routine_block_is_not_treated_as_urgent(agent):
    call, _ = agent.start(AYESHA)
    assert "Don't worry" not in reply(agent.turn(call, "please block my card"))


# ---- next step

def test_balance_suggests_transactions_then_stops_suggesting(agent):
    call, answer = verified(agent, "what is my balance")
    assert answer.endswith("recent transactions too?")
    answer = reply(agent.turn(call, "yes please"))
    assert "Jazz mobile load" in answer and answer.endswith("Anything else I can help with?")


def test_transactions_suggest_balance(agent):
    call, answer = verified(agent, "meri transactions dikhao")
    assert answer.endswith("بیلنس بھی سننا چاہیں گے؟")
    assert BALANCE in reply(agent.turn(call, "haan bata dein"))


def test_card_block_suggests_a_replacement_ticket(agent, bank):
    call, _ = verified(agent, "block my card")
    assert reply(agent.turn(call, "yes")).endswith("request a new card for you?")
    assert not tickets(bank)
    assert "ticket" in reply(agent.turn(call, "yes"))
    assert [summary for _, summary in tickets(bank)] == ["replacement card"]


def test_declining_a_suggestion_does_not_hang_up(agent):
    call, _ = verified(agent, "balance")
    assert reply(agent.turn(call, "no")) == "Anything else I can help with?"
    assert "Goodbye" in reply(agent.turn(call, "no"))


def test_goodbye_ends_the_call_at_once(agent):
    call, _ = verified(agent, "balance")
    assert "Goodbye" in reply(agent.turn(call, "bas, khuda hafiz"))


# ---- isolation, trace and HTTP

def test_calls_do_not_share_state(agent):
    a, _ = agent.start(AYESHA)
    b, _ = agent.start(BILAL)
    reply(agent.turn(a, "balance"))
    assert b.step is Step.request
    reply(agent.turn(b, "میرا بیلنس بتا دیں"))
    assert BALANCE in reply(agent.keypad(a, AYESHA_PIN))
    assert b.grant is None and b.step is Step.pin and not b.done
    answer = reply(agent.keypad(b, BILAL_PIN))
    assert "Rs 52,900" in answer and BALANCE not in answer
    assert (a.language, b.language) == ("en", "ur")
    assert {e["call_id"] for e in a.trace}.isdisjoint(e["call_id"] for e in b.trace)


def test_second_turn_waits_its_turn_and_a_dropped_one_frees_the_call(agent):
    call, _ = agent.start(AYESHA)
    reply(agent.turn(call, "balance"))
    turn = agent.keypad(call, AYESHA_PIN)
    next(turn)
    with pytest.raises(CallBusy):
        next(agent.turn(call, "balance"))
    turn.close()  # the client went away during the filler
    assert BALANCE in reply(agent.keypad(call, AYESHA_PIN))


def test_trace_has_no_customer_data(agent, caplog):
    caplog.set_level("INFO", logger="audit")
    call, _ = agent.start(AYESHA)
    reply(agent.turn(call, "I am Ayesha Khan, account 00990100001714, pin 4821, cnic 12345-1234567-1, balance"))
    reply(agent.keypad(call, "9999"))
    reply(agent.keypad(call, AYESHA_PIN))
    reply(agent.turn(call, "transactions"))
    reply(agent.turn(call, "no"))
    for log in (json.dumps(call.trace), caplog.text):
        log = log.replace(call.call_id, "[call id]")  # a random id can hold any digits, such as the PIN's
        for secret in ("4821", "9999", "00990100001714", AYESHA, "12345", "yesha", "184250", "1,84,250", "eighty-four"):
            assert secret not in log
    assert events(call, "pin_check")[-1]["account"] == "***1714"
    assert all(e["call_id"] == call.call_id and e["at"] for e in call.trace)
    assert call.grant is None and call.caller_number == ""


def lines(response):
    assert response.status_code == 200
    return [json.loads(line) for line in response.text.splitlines()]


def test_http_call(bank):
    client = TestClient(create_app(bank))
    assert client.get("/health").status_code == 200
    started = client.post("/calls", json={"caller_number": AYESHA})
    assert started.status_code == 201 and {s["lang"] for s in started.json()["segments"]} == {"ur", "en"}
    url = f"/calls/{started.json()['call_id']}"
    assert lines(client.post(f"{url}/turns", json={"text": "mera balance bata dein"}))[0]["step"] == "pin"
    filler, answer = lines(client.post(f"{url}/keypad", json={"digits": AYESHA_PIN}))
    assert (filler["type"], answer["type"]) == ("filler", "reply")
    assert ("en", BALANCE_SPOKEN, BALANCE) in [(s["lang"], s["spoken"], s["display"]) for s in answer["segments"]] and not answer["ended"]
    assert answer["text_roman"].startswith(f"Aap ka balance {BALANCE} hai.")
    assert lines(client.post(f"{url}/turns", json={"text": "khuda hafiz"}))[0]["ended"]
    assert client.post(f"{url}/turns", json={"text": "balance"}).status_code == 409
    assert client.get(f"{url}/trace").json()[-1]["event"] == "call_ended"
    assert client.get("/calls/unknown/trace").status_code == 404


def test_http_errors_do_not_echo_the_keypad(bank):
    client = TestClient(create_app(bank))
    call_id = client.post("/calls", json={"caller_number": AYESHA}).json()["call_id"]
    bad = client.post(f"/calls/{call_id}/keypad", json={"digits": "48214821482148214821"})
    assert bad.status_code == 422 and "4821" not in bad.text


def test_names_and_number_style_come_from_settings(bank, monkeypatch):
    monkeypatch.setenv("BANK_NAME", "Example Bank")
    monkeypatch.setenv("AGENT_NAME", "Sara")
    monkeypatch.setenv("NUMBER_STYLE", "international")
    client = TestClient(create_app(bank))
    started = client.post("/calls", json={"caller_number": AYESHA}).json()
    assert "Example Bank" in started["text"] and "Sara" in started["text"]
    url = f"/calls/{started['call_id']}"
    client.post(f"{url}/turns", json={"text": "balance"})
    assert "one hundred eighty-four thousand" in client.post(f"{url}/keypad", json={"digits": AYESHA_PIN}).text


@pytest.mark.parametrize("options, shown, hidden", [([], "Aap ka balance", "بیلنس"),
                                                    (["--script", "urdu"], "آپ کا بیلنس", "Aap ka balance")])
def test_cli_shows_roman_urdu_unless_asked(options, shown, hidden):
    run = subprocess.run([sys.executable, "cli.py", *options], cwd=ROOT, encoding="utf-8", capture_output=True,
                         input=f"mera balance bata dein\n{AYESHA_PIN}\nkhuda hafiz\n", timeout=30)
    assert run.returncode == 0, run.stderr
    assert shown in run.stdout and hidden not in run.stdout
    assert options or run.stdout.isascii()


@pytest.mark.parametrize("keys, pin, stars", [
    ("4821\r", "4821", "****"),
    ("48a 2-1\r", "4821", "****"),  # only digits count
    ("482199\r", "4821", "****"),  # extra digits are ignored
    ("49\b821\r", "4821", "**\b \b***"),
    ("49\x7f821\r", "4821", "**\b \b***"),  # Ctrl+Backspace
    ("\b4\b\b4821\r", "4821", "*\b \b****"),  # backspace never eats the prompt
    ("\xe0H4821\r", "4821", "****"),  # arrow key
    ("\r", "", ""),
])
def test_pin_prompt_shows_stars_only(capsys, keys, pin, stars):
    assert read_pin(iter(keys).__next__) == pin
    assert capsys.readouterr().out == f"Keypad PIN (4 digits, then Enter): {stars}\n"


def test_ctrl_c_at_the_pin_prompt_hangs_up():
    with pytest.raises(KeyboardInterrupt):
        read_pin(iter("48\x03").__next__)


def test_cli_says_so_when_the_pin_is_empty_or_wrong():
    run = subprocess.run([sys.executable, "cli.py"], cwd=ROOT, encoding="utf-8", capture_output=True,
                         input="mera balance bata dein\n\n0000\n0000\n", timeout=30)
    assert "Main ne koi PIN nahi suna, barah-e-karam 4 digits darj karein." in run.stdout
    assert "Yeh PIN durust nahi. Dobara koshish karein, aap ke paas 2 koshishein baaqi hain." in run.stdout
    assert "aap ke paas 1 koshish baaqi hai." in run.stdout


def test_the_docker_image_has_every_module_the_server_imports():
    """auth.py was nearly left out of the image on 19 December, which would have crashed the container at start."""
    import ast
    copied = " ".join(line for line in (ROOT / "Dockerfile").read_text().splitlines() if line.startswith("COPY"))
    for source in ("server.py", "desk.py"):
        for node in ast.walk(ast.parse((ROOT / source).read_text(encoding="utf8"))):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                for name in names:
                    top = name.split(".")[0]
                    if (ROOT / f"{top}.py").exists():
                        assert f"{top}.py" in copied, f"{top}.py is imported by {source} but not copied into the image"
                    elif (ROOT / top).is_dir():
                        assert f"{top}/" in copied, f"{top}/ is imported by {source} but not copied into the image"
