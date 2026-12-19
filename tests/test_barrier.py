import re

import pytest

from voice.engines import Barrier, ClaudeEngine, EngineDisabled, RulesEngine, make_engine, yes_or_no
from voice.redactor import Redactor


class Spy:
    """Records everything an engine is given."""
    name = "spy"

    def __init__(self, reply=None):
        self.seen, self.reply = [], reply

    def classify(self, redacted):
        self.seen.append(redacted)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply or {"intent": "unknown", "language": "en", "confidence": 0.0}


@pytest.fixture
def redactor(bank):
    return Redactor(bank.customer_names())


@pytest.mark.parametrize("text, secrets", [
    ("my pin is 4821", ["4821"]),
    ("my pin is 4 8 2 1", ["4", "8", "2", "1"]),
    ("4-8-2-1 balance", ["4", "8", "2", "1"]),
    ("four eight two one is my pin", ["four", "eight", "two", "one"]),
    ("mera pin chaar aath do ek hai", ["chaar", "aath", "do", "ek"]),
    ("one 8 two 1 balance", ["one", "8", "two", "1"]),
    ("میرا پن ۴۸۲۱ ہے", ["۴۸۲۱", "4821"]),
    ("میرا پن چار آٹھ دو ایک ہے", ["چار", "آٹھ", "دو", "ایک"]),
    ("میرا کوڈ فور ایٹ ٹو ون", ["فور", "ایٹ", "ٹو", "ون"]),
    ("my pin is fohr ate too wun", ["fohr", "ate", "too", "wun"]),
    ("account 00990100001714 ka balance", ["00990100001714", "1714"]),
    ("account 0099 0100 0017 14", ["0099", "0100", "0017", "14"]),
    ("PK36SCBL0000001123456702 balance", ["scbl", "pk36", "1123456702"]),
    ("card 4111-1111-1111-1111 block", ["4111", "1111"]),
    ("my cnic is 12345-1234567-1", ["12345", "1234567"]),
    ("cnic 1234512345671", ["1234512345671"]),
    ("call me on 03000000001", ["03000000001"]),
    ("call me on +92 300 0000001", ["92", "300", "0000001"]),
    ("I am Ayesha Khan, balance please", ["ayesha", "khan"]),
    ("AYESHAKHAN balance", ["ayesha", "khan"]),
    ("bilal ka balance", ["bilal"]),
    ("میں عائشہ خان ہوں", ["عائشہ", "خان"]),
    ("میں عائشه خان ہوں", ["عائش", "خان"]),
    ("send 5,000 to Ayesha", ["5", "000", "ayesha"]),
    ("Rs. 5000.50 bhejo", ["5000", "50"]),
    ("paanch hazar rupay bhejo", ["paanch", "hazar"]),
    ("پانچ ہزار روپے بھیجو", ["پانچ", "ہزار"]),
    ("balance:4821", ["4821"]),
    ("a4821c", ["4821"]),
    ("４８２１ balance", ["4821", "４８２１"]),
    ("48\u200c21 balance", ["48", "21"]),
])
def test_no_customer_data_reaches_the_engine(redactor, text, secrets):
    spy = Spy()
    sent = Barrier(redactor, spy).understand(text).sent
    assert spy.seen[0] == sent and all(clause in sent for clause in spy.seen)
    words = re.findall(r"\w+", sent)
    for secret in secrets:
        assert secret not in (sent if len(secret) > 3 else words)
    assert not any(ch.isnumeric() for ch in sent)


def test_placeholders_match_the_plan(redactor):
    assert redactor.redact("my cnic is 12345-1234567-1") == "my cnic is [CNIC]"
    assert redactor.redact("account 00990100001714 statement") == "account [ACCOUNT] statement"
    assert redactor.redact("call 0300-0000001") == "call [PHONE]"
    sent = redactor.redact("send 5,000 to Ayesha Khan")
    assert "[AMOUNT]" in sent and "[NAME]" in sent


def test_redaction_keeps_the_request(redactor):
    for text in ("mera balance bata do", "card block kar do", "میرا کارڈ بلاک کر دو", "recent transactions please"):
        assert redactor.redact(text) == text


def test_redaction_failure_never_reaches_the_engine(redactor, monkeypatch):
    spy = Spy()
    monkeypatch.setattr(redactor, "redact", lambda text: 1 / 0)
    heard = Barrier(redactor, spy).understand("balance 4821")
    assert spy.seen == [] and heard.result.intent == "unknown" and heard.problem == "redaction_failed"


@pytest.mark.parametrize("reply", [
    {"intent": "transfer_money", "language": "en", "confidence": 1.0},
    {"intent": "balance", "language": "fr", "confidence": 1.0},
    {"intent": "balance", "language": "en", "confidence": 7.0},
    {"intent": "balance", "language": "en", "confidence": 1.0, "account": "1"},
    {"intent": "balance"},
    "balance",
])
def test_engine_reply_outside_the_allow_list_is_rejected(redactor, reply):
    heard = Barrier(redactor, Spy(reply)).understand("balance")
    assert heard.result.intent == "unknown" and heard.problem == "invalid_engine_reply"


def test_rules_take_over_when_the_engine_fails(redactor):
    heard = Barrier(redactor, Spy(TimeoutError())).understand("balance please")
    assert heard.result.intent == "balance" and heard.engine == "rules"


@pytest.mark.parametrize("text, intent, language", [
    ("what is my balance", "balance", "en"),
    ("mera balance bata dein", "balance", "roman_ur"),
    ("mere account mein kitne paise hain", "balance", "roman_ur"),
    ("میرا بیلنس بتا دیں", "balance", "ur"),
    ("میرے اکاؤنٹ میں کتنے پیسے ہیں", "balance", "ur"),
    ("show my recent transactions", "transactions", "en"),
    ("pichli transactions dikhao", "transactions", "roman_ur"),
    ("میری پچھلی ٹرانزیکشنز دکھائیں", "transactions", "ur"),
    ("please block my card", "card_block", "en"),
    ("I lost my card", "card_block", "en"),
    ("mera card block kar do", "card_block", "roman_ur"),
    ("card block kar do", "card_block", "roman_ur"),
    ("mera card gum ho gaya hai", "card_block", "roman_ur"),
    ("میرا کارڈ بلاک کر دیں", "card_block", "ur"),
    ("میرا کارڈ گم ہو گیا ہے", "card_block", "ur"),
    ("unblock my card", "unknown", "en"),
    ("mera card unblock kar do", "unknown", "roman_ur"),
    ("what is the weather", "unknown", "en"),
])
def test_rules_engine(text, intent, language):
    result = RulesEngine().classify(text)
    assert (result["intent"], result["language"]) == (intent, language)


def test_claude_engine_is_off_by_default(monkeypatch):
    assert isinstance(make_engine(), RulesEngine)
    with pytest.raises(EngineDisabled):
        ClaudeEngine()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    assert isinstance(make_engine(), RulesEngine)  # a key alone doesn't turn it on
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setenv("CLAUDE_ENGINE_ENABLED", "1")
    with pytest.raises(EngineDisabled):
        make_engine()


@pytest.mark.parametrize("text, answer", [
    ("yes", "yes"), ("haan ji", "yes"), ("haan kar do", "yes"), ("جی ہاں", "yes"), ("yes, block it", "yes"),
    ("no", "no"), ("nahi", "no"), ("haan nahi ruko", "no"), ("نہیں", "no"), ("don’t", "no"),
    ("ji", "yes"), ("ji nahi", "no"), ("جی", "yes"), ("yes what is my balance", "unclear"), ("maybe", "unclear"),
])
def test_yes_or_no(text, answer):
    assert yes_or_no(text) == answer
