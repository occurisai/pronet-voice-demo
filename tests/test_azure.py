"""The Azure voice with a fake service. The live test runs only when a key is set."""
import io
import os
import wave
from xml.etree import ElementTree

import pytest

from voice.azure import REST, VOICE, AzureFailed, AzureVoice, ask_azure, load_env, ssml
from voice.replies import Segment, Speaker, code

SAY = Speaker()
BALANCE = SAY.say("balance", "ur", amount=SAY.money(184250))


class Backup:
    def speak(self, segments, slow=False):
        return b"mms", {"voice": "mms"}


class Azure:
    def __init__(self):
        self.sent, self.problem = [], ""

    def __call__(self, key, region, body):
        self.sent.append(body)
        if self.problem:
            raise AzureFailed(self.problem)
        return b"RIFF"


@pytest.fixture
def azure():
    return Azure()


@pytest.fixture
def voice(azure):
    return AzureVoice("secret-key", "eastus", Backup(), ask=azure)


def voices(body):
    return [(v.get("name"), v.text) for v in ElementTree.fromstring(body)]


def test_one_voice_says_the_whole_reply():
    [(name, text)] = voices(ssml(BALANCE))
    assert name == VOICE and "one lakh eighty-four thousand two hundred fifty rupees" in text and "بیلنس" in text
    assert voices(ssml(SAY.say("filler", "en"))) == [(VOICE, "One moment, let me check.")]


def test_text_cannot_break_the_request():
    assert voices(ssml([Segment("en", "A & B </voice><voice name='x'>")])) == [(VOICE, "A & B </voice><voice name='x'>")]


def test_fixed_sentences_are_paid_for_once_and_balances_never_kept(voice, azure):
    _, first = voice.speak(SAY.say("ask_pin", "ur"))
    _, second = voice.speak(SAY.say("ask_pin", "ur"))
    assert first["characters"] > 50 and second["characters"] == 0
    for _ in range(2):
        voice.speak(BALANCE)
        voice.speak(SAY.say("confirm_block", "ur", last4=code("9013"), one=Segment("en", "one"), two=Segment("en", "two")))
    assert len(azure.sent) == 5 and len(voice._kept) == 1


def test_a_failure_uses_the_other_voice_then_rests(voice, azure, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("voice.azure.time.monotonic", lambda: now[0])
    azure.problem = "http_429"
    for _ in range(2):
        assert voice.speak(BALANCE) == (b"mms", {"voice": "mms", "fallback": "azure_http_429"})
    assert len(azure.sent) == 1
    azure.problem, now[0] = "", now[0] + REST + 1
    assert voice.speak(BALANCE)[1]["voice"] == "azure"


def test_no_key_never_calls_azure(azure):
    assert AzureVoice("", "", Backup(), ask=azure).speak(BALANCE)[1]["fallback"] == "azure_no_key"
    assert azure.sent == []


def test_the_region_cannot_point_somewhere_else():
    with pytest.raises(AzureFailed, match="bad_region"):
        ask_azure("k", "evil.example/", "")


def test_a_connection_closed_while_idle_is_replaced(monkeypatch):
    class Connection:
        def __init__(self, *_, broken=False, **__):
            self.broken, self.status = broken, 200

        def request(self, *_):
            if self.broken:
                raise ConnectionResetError

        def getresponse(self):
            return self

        def read(self):
            return b"RIFF"

        def close(self):
            pass
    monkeypatch.setattr("voice.azure._open", [Connection(broken=True)])
    monkeypatch.setattr("voice.azure.http.client.HTTPSConnection", Connection)
    assert ask_azure("k", "eastus", "") == b"RIFF"
    monkeypatch.setattr("voice.azure._open", [])
    monkeypatch.setattr("voice.azure.http.client.HTTPSConnection", lambda *_, **__: Connection(broken=True))
    with pytest.raises(AzureFailed, match="ConnectionResetError"):
        ask_azure("k", "eastus", "")


def test_settings_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AZURE_TEST_A", "kept")
    monkeypatch.delenv("AZURE_TEST_B", raising=False)
    file = tmp_path / ".env"
    file.write_text("# AZURE_TEST_C=1\nAZURE_TEST_A=other\nAZURE_TEST_B = 'x=y' \n", encoding="utf8")
    load_env(file)
    assert (os.environ["AZURE_TEST_A"], os.environ["AZURE_TEST_B"]) == ("kept", "x=y")
    assert "AZURE_TEST_C" not in os.environ and "# AZURE_TEST_C" not in os.environ
    monkeypatch.delenv("AZURE_TEST_B")


@pytest.mark.skipif(not (os.getenv("AZURE_SPEECH_KEY") and os.getenv("AZURE_SPEECH_REGION")), reason="no Azure key")
def test_live():
    with wave.open(io.BytesIO(ask_azure(os.environ["AZURE_SPEECH_KEY"], os.environ["AZURE_SPEECH_REGION"], ssml(BALANCE)))) as f:
        assert f.getnframes() / f.getframerate() > 2
