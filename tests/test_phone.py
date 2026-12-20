"""The phone line through Asterisk (phone/). The full calls are in evals/phone; these are the parts."""
import io
import wave

import numpy as np
import pytest

from evals.phone_check import LOUD, QUIET, phone_case, tone
from phone.audio import FRAME_BYTES, Endpointer, frames, level, wav_to_phone
from phone.bridge import PhoneSettings, caller_number


@pytest.mark.parametrize("raw, number", [
    ("03001234567", "03001234567"), ("+923001234567", "03001234567"), ("923001234567", "03001234567"),
    ("00923001234567", "03001234567"), ("3001234567", "03001234567"), ("0300-123 4567", "03001234567"),
    ("12345", None), ("+442079460000", None), ("", None), ("0421234567", None),
])
def test_caller_numbers(raw, number):
    assert caller_number(raw) == number


def feed_all(ears: Endpointer, pcm: bytes) -> list[bytes]:
    return [said for f in frames(pcm) if (said := ears.feed(f)) is not None]


def test_speech_ends_after_the_silence():
    said = feed_all(Endpointer(), tone(800, LOUD) + tone(800, QUIET))
    assert len(said) == 1 and len(said[0]) >= 800 * 16  # 16 bytes a millisecond at 8 kHz


def test_a_short_pause_inside_a_sentence_doesnt_end_it():
    said = feed_all(Endpointer(silence_ms=700), tone(500, LOUD) + tone(400, QUIET) + tone(500, LOUD) + tone(800, QUIET))
    assert len(said) == 1


def test_a_cough_and_line_noise_are_not_speech():
    ears = Endpointer()
    assert feed_all(ears, tone(2000, QUIET * 4) + tone(100, LOUD) + tone(900, QUIET)) == []


def test_a_steady_hum_is_learnt_as_the_background_and_never_sent_as_speech():
    """Found on 19 December: a hum louder than min_level kept the line "talking" for ever."""
    ears = Endpointer(min_level=100)
    assert feed_all(ears, tone(3000, 400)) == [] and ears.threshold() > 400
    assert len(feed_all(ears, tone(800, LOUD) + tone(800, 400))) == 1  # a voice over the hum still comes through


def test_the_agents_voice_is_resampled_to_8_khz():
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(16000)
        f.writeframes(tone(1000, 3000, 16000))
    pcm = wav_to_phone(out.getvalue())
    assert abs(len(pcm) - 16000) <= 4 and level(pcm[:FRAME_BYTES * 10]) > 1000
    assert all(len(f) == FRAME_BYTES for f in frames(pcm + b"\1"))


def test_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("PHONE_SILENCE_MS", "900")
    monkeypatch.setenv("PHONE_BARGE_IN", "0")
    monkeypatch.setenv("PHONE_ALLOWED_HOSTS", "10.0.0.5, 10.0.0.6")
    s = PhoneSettings.from_env()
    assert s.silence_ms == 900 and not s.barge_in and s.allowed_hosts == {"10.0.0.5", "10.0.0.6"}


def test_a_pin_said_aloud_is_never_transcribed():
    assert phone_case("pin", "say:balance; say:meri pin {pin} hai", "!op:get_balance stt:1") == ""


def test_a_whole_call_by_keypad_pin():
    assert phone_case("balance", "say:mera balance bata dein; keys:#pin", "op:get_balance t:balance stt:1 spoke") == ""


def test_a_failure_goes_to_the_old_ivr():
    assert phone_case("broken", "brokenvoice; say:balance", "next:ivr") == ""


def test_only_the_phone_system_may_announce_calls():
    from fastapi.testclient import TestClient

    from bank.mock import MockBank
    from server import create_app
    app = create_app(MockBank(), phone=PhoneSettings(allowed_hosts=frozenset({"10.0.0.5"})))
    web = TestClient(app, client=("203.0.113.9", 5000))
    assert web.post("/phone/calls", data={"uuid": "00000000-0000-0000-0000-000000000001", "caller": "03000000001"}).status_code == 403
    assert web.get("/phone/calls/x/next").status_code == 403


def test_without_phone_settings_there_is_no_phone_route():
    from fastapi.testclient import TestClient

    from bank.mock import MockBank
    from server import create_app
    web = TestClient(create_app(MockBank()), client=("127.0.0.1", 5000))
    assert web.get("/phone/calls/x/next").status_code == 404


def test_the_queue_summary_is_masked(monkeypatch):
    """The line the bank's agent sees names the reason and the request, never the PIN, the balance or the number."""
    from bank.generate import PERSONAS
    from evals import phone_check

    seen = {}
    real_check = phone_check.check

    def keep(expected, trace, heard, next_step, ears):
        seen.update(heard)
        return real_check(expected, trace, heard, next_step, ears)
    monkeypatch.setattr(phone_check, "check", keep)
    assert phone_case("summary", "say:what is my balance; keys:#pin; say:I want to talk to a real person",
                      "next:queue summary:pin_checked") == ""
    line = seen["summary"]
    persona = PERSONAS[0]
    assert line and persona["pin"] not in line and f"{persona['balance']:,}" not in line and "0300" not in line
