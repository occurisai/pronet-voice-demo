"""The cloned voice and what happens without it."""
import urllib.error

from voice.cloned import ClonedVoice
from voice.replies import Segment, Speaker


class Backup:
    def speak(self, segments, slow=False):
        return b"RIFFbackup", {"voice": "azure"}


def test_fixed_replies_are_kept_but_never_a_customers():
    asked = []
    voice = ClonedVoice(Backup(), lambda *what: asked.append(what) or b"RIFFmine")
    speaker = Speaker()
    fixed, balance = speaker.say("ask_pin", "ur"), speaker.say("balance", "ur", amount=speaker.money(184250))
    for reply in (fixed, fixed, balance, balance):
        assert voice.speak(reply) == (b"RIFFmine", {"voice": "cloned"})
    assert len(asked) == 3 and not any("eighty" in key[0] for key in voice._kept)


def test_a_mixed_reply_is_one_request_in_urdu():
    asked = []
    voice = ClonedVoice(Backup(), lambda *what: asked.append(what) or b"RIFFmine")
    speaker = Speaker()
    voice.speak(speaker.say("balance", "ur", amount=speaker.money(184250)))
    voice.speak(speaker.say("ask_pin", "en"))
    assert [language for _, language, _ in asked] == ["ur", "en"]


def test_another_voice_speaks_if_the_service_is_off():
    tries = []

    def off(*_):
        tries.append(1)
        raise urllib.error.URLError("refused")
    voice = ClonedVoice(Backup(), off)
    for _ in range(3):
        audio, details = voice.speak([Segment("en", "Hello.")])
        assert audio == b"RIFFbackup" and details["voice"] == "azure" and "cloned" in details["fallback"]
    assert len(tries) == 1  # it isn't asked again on every reply
