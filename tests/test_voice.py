"""The voice slots with fake engines, so no model is needed."""
import base64
import io
import json
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from server import MAX_RECORDING, Voice, create_app
from voice.engines import RulesEngine
from voice.replies import REPLIES, Segment, Speaker, code
from voice.speech import RATE, MmsVoice, best_readings, fixed_parts, pronounceable, sentences, stitch

from .conftest import AYESHA, AYESHA_PIN, card_status


class FakeEars:
    def __init__(self):
        self.heard, self.says = [], ""

    def transcribe(self, audio, answer=False):
        self.answer = answer
        self.heard.append(audio)
        if isinstance(self.says, Exception):
            raise self.says
        return [self.says] if isinstance(self.says, str) and self.says else list(self.says)


class FakeMouth:
    def __init__(self):
        self.spoken, self.broken = [], False

    def speak(self, segments, slow=False):
        if self.broken:
            raise RuntimeError("no voice")
        self.spoken.append([(s.lang, s.spoken) for s in segments])
        return stitch([("en", np.ones(160, dtype=np.float32))]), {"voice": "fake"}


@pytest.fixture
def ears():
    return FakeEars()


@pytest.fixture
def mouth():
    return FakeMouth()


@pytest.fixture
def client(bank, ears, mouth):
    return TestClient(create_app(bank, Voice(ears, mouth)))


@pytest.fixture
def url(client):
    return f"/calls/{client.post('/calls', json={'caller_number': AYESHA}).json()['call_id']}"


def lines(response):
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines()]


def samples(wav):
    with wave.open(io.BytesIO(wav)) as f:
        assert (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (RATE, 1, 2)
        return np.frombuffer(f.readframes(f.getnframes()), "<i2")


# ---- stitching

def test_stitch_keeps_the_order_and_pauses_longer_between_sentences():
    up, down = np.linspace(0, 1, 1000, dtype=np.float32), np.linspace(1, 0, 1000, dtype=np.float32)
    short, long = int(RATE * 0.08), int(RATE * 0.22)
    audio = samples(stitch([("ur", up), ("en", down), ("en", up)]))
    assert len(audio) == 3000 + short + long
    first, gap, second = audio[:1000], audio[1000:1000 + short], audio[1000 + short:2000 + short]
    assert first[0] < first[-1] and not gap.any() and second[0] > second[-1]
    assert not audio[2000 + short:2000 + short + long].any()


def test_stitch_makes_both_voices_equally_loud():
    audio = samples(stitch([("ur", np.full(100, 0.1, np.float32)), ("en", np.full(100, 0.9, np.float32))]))
    assert audio[0] == pytest.approx(audio[-1], abs=2)
    assert len(samples(stitch([]))) == 0


def test_each_segment_goes_to_its_own_voice_in_order():
    voice = object.__new__(MmsVoice)  # skips loading the models
    voice._ready = {("ur", "آپ کا بیلنس"): np.ones(10, np.float32)}
    made = []
    voice._synthesize = lambda lang, text, speed=1.0: made.append((lang, text)) or np.ones(10, np.float32)
    speaker = Speaker()
    voice.speak(speaker.say("balance", "ur", amount=speaker.money(184250)) + speaker.say("offer_transactions", "ur"))
    assert made == [("en", "one lakh eighty-four thousand two hundred fifty rupees"), ("ur", "ہے۔"),
                    ("ur", "کیا آپ آخری ٹرانزیکشنز بھی سننا چاہیں گے؟")]
    assert list(voice._ready) == [("ur", "آپ کا بیلنس")]  # a customer's balance is never kept


def test_fixed_parts_cover_every_urdu_reply_except_its_values():
    fixed = set(fixed_parts())
    speaker = Speaker()
    segments = speaker.say("card_blocked", "ur", last4=code("9013"), reference=code("CBCC-582A"))
    for segment in segments:
        for sentence in sentences(segment.spoken):
            assert (segment.lang, sentence) in fixed or segment.lang == "en"
    assert not any("{" in text for _, text in fixed)
    assert all(("en", s) in fixed for s in sentences(REPLIES["ask_pin"]["en"]))


def test_initials_are_written_out_for_the_english_voice():
    assert pronounceable("C B C C, five eight two A") == "see bee see see, five eight two ay"
    assert pronounceable("ATM withdrawal, I can help") == "ay tee em withdrawal, I can help"


@pytest.mark.parametrize("heard,intent", [("میرا کارل، بلاک کردے۔", "card_block"), ("میرا کارد گم ہو گیا", "card_block"),
                                          ("میرے اکاؤنٹ میں کتی میں پیسے ہیں؟", "balance"), ("میرا کاروبار بند ہے", "unknown")])
def test_slightly_misheard_urdu_is_still_understood(heard, intent):
    assert RulesEngine().classify(heard)["intent"] == intent


# ---- API

def test_spoken_request_gets_a_spoken_answer(client, ears, mouth, url):
    ears.says = "میرا بیلنس بتا دیں"
    heard, answer = lines(client.post(f"{url}/audio", content=b"recording"))
    assert heard == {"type": "heard", "text": ears.says} and ears.heard == [b"recording"]
    assert answer["step"] == "pin" and samples(base64.b64decode(answer["audio"])).any()
    filler, answer = lines(client.post(f"{url}/keypad", json={"digits": AYESHA_PIN, "speak": True}))
    assert filler["type"] == "filler" and filler["audio"] and answer["audio"]
    assert ("en", "one lakh eighty-four thousand two hundred fifty rupees") in mouth.spoken[-1]


def test_audio_is_only_made_when_asked_for(client, mouth, url):
    assert "audio" not in lines(client.post(f"{url}/turns", json={"text": "balance"}))[0]
    assert mouth.spoken == []


def test_a_spoken_pin_is_never_transcribed_or_shown(client, ears, url):
    client.post(f"{url}/turns", json={"text": "balance"})
    ears.says = "four eight two one"
    heard, answer = lines(client.post(f"{url}/audio", content=b"recording"))
    assert ears.heard == [] and heard["text"] == "" and answer["step"] == "pin"


def test_what_was_said_is_not_in_the_trace(client, ears, url):
    ears.says = "I am Ayesha Khan, balance please, 4821"
    client.post(f"{url}/audio", content=b"recording")
    trace = client.get(f"{url}/trace").text
    assert "Ayesha" not in trace and "4821" not in trace and "speech_to_text" in trace and "text_to_speech" in trace


def test_two_readings_of_one_recording(client, bank, ears, url):
    """Urdu speech is also read as English. Either can carry the request, but a yes needs both to agree."""
    ears.says = ["میرا اٹیو انکارڈ", "My card is stolen."]
    assert lines(client.post(f"{url}/audio", content=b"x"))[-1]["step"] == "pin" and not ears.answer
    client.post(f"{url}/keypad", json={"digits": AYESHA_PIN})
    ears.says = ["جی", "No."]
    assert lines(client.post(f"{url}/audio", content=b"x"))[-1]["step"] == "confirm_block" and ears.answer
    assert card_status(bank) == "active"
    ears.says = ["جی ہاں۔", "Yes."]
    assert lines(client.post(f"{url}/audio", content=b"x"))[-1]["step"] == "anything_else"
    assert card_status(bank) == "blocked"


@pytest.mark.parametrize("digit, status", [("1", "blocked"), ("2", "active"), ("5", "active")])
def test_keypad_answers_the_block_question(client, bank, url, digit, status):
    client.post(f"{url}/turns", json={"text": "block my card"})
    client.post(f"{url}/keypad", json={"digits": AYESHA_PIN})
    lines(client.post(f"{url}/keypad", json={"digits": digit}))
    assert card_status(bank) == status


def test_best_readings_keeps_close_seconds_only():
    assert best_readings([("a", -0.9), ("b", -0.5)]) == ["b", "a"]
    assert best_readings([("a", -1.1), ("b", -0.5)]) == ["b"]
    assert best_readings([("a", -1.3), ("", -0.1)]) == []
    assert best_readings([("yes", -1.0)], answer=True) == []  # not sure enough to block a card
    assert best_readings([("no", -1.0)], answer=True) == ["no"]


@pytest.mark.parametrize("says", ["", RuntimeError("bad audio")])
def test_silence_or_bad_audio_asks_again(client, ears, url, says):
    ears.says = says
    _, answer = lines(client.post(f"{url}/audio", content=b"recording"))
    assert "couldn't hear you" in answer["text"]


def test_broken_voice_still_shows_the_text(client, mouth, url):
    mouth.broken = True
    answer = lines(client.post(f"{url}/turns", json={"text": "balance", "speak": True}))[0]
    assert answer["audio"] is None and "PIN" in answer["text"]


def test_audio_errors(client, bank, ears, url):
    assert client.post(f"{url}/audio", content=b"x" * (MAX_RECORDING + 1)).status_code == 413
    client.post(f"{url}/turns", json={"text": "bye"})
    assert client.post(f"{url}/audio", content=b"x").status_code == 409
    assert client.post("/calls/unknown/audio", content=b"x").status_code == 404
    assert ears.heard == []
    silent = TestClient(create_app(bank))
    call_id = silent.post("/calls", json={"caller_number": AYESHA}).json()["call_id"]
    assert silent.post(f"/calls/{call_id}/audio", content=b"x").status_code == 503


def test_page_and_health(client, bank):
    page = client.get("/")
    assert page.status_code == 200 and "Hold to talk" in page.text
    assert AYESHA_PIN not in page.text
    assert client.get("/health").json()["voice"] and not TestClient(create_app(bank)).get("/health").json()["voice"]


def test_a_call_is_saved_only_when_asked_and_never_at_the_pin_step(bank, ears, mouth, tmp_path, monkeypatch):
    monkeypatch.setattr("server.decode", lambda data: np.full(RATE, 0.5, dtype=np.float32))
    web = TestClient(create_app(bank, Voice(ears, mouth), save_in=tmp_path))
    ears.says = "balance please"

    def two_recordings(save):
        call = web.post("/calls", json={"caller_number": AYESHA, "save": save}).json()["call_id"]
        for _ in range(2):  # the second one is at the PIN step
            lines(web.post(f"/calls/{call}/audio", content=b"recording"))
        lines(web.post(f"/calls/{call}/keypad", json={"digits": AYESHA_PIN}))

    two_recordings(save=False)
    assert list(tmp_path.iterdir()) == []
    two_recordings(save=True)
    folder, = tmp_path.iterdir()
    assert sorted(f.name for f in folder.iterdir()) == ["trace.json", "turn-01.wav"]
    trace = (folder / "trace.json").read_text(encoding="utf8")
    assert "balance please" in trace and "get_balance" in trace and AYESHA_PIN not in trace and "1,84,250" not in trace


def test_a_server_that_does_not_save_ignores_the_request(client):
    assert client.post("/calls", json={"caller_number": AYESHA, "save": True}).status_code == 201
    assert client.get("/health").json()["can_save"] is False
