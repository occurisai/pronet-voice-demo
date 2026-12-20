"""Make every line of the demo in the cloned voice before the meeting, so none of them is made during a call.

Each sentence is also listened to by speech to text. If the words or the amount don't match, it is made again, and the
best take is kept. The ones to check by ear are listed at the end and in voice_server/voices/check-by-ear.txt.

    python voice_server/server.py       # in another window, with a recorded voice
    python -m evals.prepare_voice       # again after changing a reply or the recording
"""
from __future__ import annotations

import re
import sys
import time
import unicodedata
import urllib.error
from difflib import SequenceMatcher
from pathlib import Path

from fastapi.testclient import TestClient

from bank.mock import MockBank
from server import Voice, create_app
from voice.cloned import ask_service, spoken
from voice.replies import Speaker, number_words
from voice.speech import URDU_EARS, Whisper, decode, sentences

from .demo_gate import BALANCES, Caller

ASKS = {"ur": ("میرا بیلنس بتا دیں", "میری آخری ٹرانزیکشنز بتائیں"), "en": ("what is my balance", "show my last transactions")}


def lines() -> list[tuple[str, str, bool]]:
    """Every fixed reply, then what each customer on the call page hears."""
    found = dict.fromkeys(spoken(reply, False) for reply in Speaker().fixed_replies())

    class Notes:
        def speak(self, segments, slow=False):
            found[spoken(segments, slow)] = None
            return b"RIFF" + bytes(10_000), {"voice": "notes"}
    web = TestClient(create_app(bank=MockBank(), voice=Voice(None, Notes())))
    for number, pin, *_ in BALANCES:
        for balance, recent in ASKS.values():
            caller = Caller(web, number, speak=True)
            caller.say(balance)
            caller.press(pin)
            caller.say(recent)
    return list(found)


GOOD, TAKES = 0.85, 3
NOTES = Path(__file__).parents[1] / "voice_server" / "voices" / "check-by-ear.txt"  # ignored by git
_UNITS = {number_words(n): n for n in [*range(20), *range(20, 100, 10)]}
_SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100_000, "crore": 10_000_000}
_SAME = str.maketrans({"ذ": "ز", "ض": "ز", "ظ": "ز", "ص": "س", "ث": "س", "ط": "ت", "ح": "ہ", "ھ": "ہ", "ئ": "ی", "ے": "ی",
                       "آ": "ا", "ں": "ن", "ؤ": "و", "ع": "ا"})  # letters that sound the same


def digits(text: str) -> str:
    """Number words as digits: "one lakh eighty-four thousand" -> "184000", and "four one" -> "4 1"."""
    out, total, part, last = [], 0, 0, None  # `last` is the number word before this one

    def close() -> None:
        nonlocal total, part, last
        if last is not None:
            out.append(str(total + part))
        total, part, last = 0, 0, None
    for word in text.lower().replace("-", " ").split():
        bare = word.strip(".,?!۔،؟")
        if bare in _UNITS:
            if last in _UNITS and not (_UNITS[last] >= 20 and _UNITS[bare] < 10):
                close()
            part, last = part + _UNITS[bare], bare
        elif last and bare in _SCALES:
            if bare == "hundred":
                part *= 100
            else:
                total, part = total + part * _SCALES[bare], 0
            last = bare
        else:
            close()
            out.append(word)
            continue
        if bare != word:  # the sentence or the list item ends here
            close()
    close()
    return " ".join(out)


def plain(text: str) -> tuple[str, str]:
    """(letters as they sound, all digits in order), for comparing what was written with what was heard."""
    text = digits(re.sub(r"(?<=\d)[,،](?=\d)", "", text))
    text = re.sub(r"rupees?|rupiah|rs\.?|روپیز|روپیs|روپیس|روپے|رپے", " ", text.lower())
    text = "".join(c for c in unicodedata.normalize("NFC", text) if not unicodedata.combining(c))
    return re.sub(r"[\W\d_]", "", text.translate(_SAME)), "".join(re.findall(r"\d", text))


def likeness(wanted: str, heard: list[str]) -> float:
    """How much of the sentence was heard, 0 to 1, in the best reading. A wrong amount is never good."""
    letters, number = plain(wanted)
    if re.search("[ء-ۿ]", letters):  # English words inside Urdu are often written in Urdu letters, so they can't be compared
        letters = re.sub("[a-z]", "", letters)
    scores = [0.0]
    for reading in heard:
        got, got_number = plain(reading)
        same = sum(m.size for m in SequenceMatcher(None, letters, got, autojunk=False).get_matching_blocks())
        score = same / len(letters) if letters else 1.0
        scores.append(min(score, 0.5) if number and got_number and number != got_number else score)
    return max(scores)


def main() -> None:
    todo = list(dict.fromkeys((s, language, slow) for text, language, slow in lines() for s in sentences(text)))
    ears = [Whisper(URDU_EARS, hint=False), Whisper("small", hint=False)]

    def check(what: tuple[str, str, bool], take: int) -> tuple[float, int, list[str]]:
        try:
            samples = decode(ask_service(*what, timeout=300, take=take))
        except urllib.error.HTTPError as e:
            sys.exit(f"The voice service answered {e.code}: {e.read().decode()}")
        except OSError:
            sys.exit("The voice service isn't running. Start it with: python voice_server/server.py")
        heard = [text for ear in ears for text, _ in ear.readings(samples)]
        return likeness(what[0], heard), -take, heard

    started, doubtful, again = time.monotonic(), [], 0
    for done, what in enumerate(todo, 1):
        tries = [check(what, 0)]
        while tries[-1][0] < GOOD and len(tries) < TAKES:
            tries.append(check(what, len(tries)))
        score, take, heard = max(tries)
        again += len(tries) - 1
        if take:
            ask_service(*what, timeout=300, take=-take, choose=True)
        if score < GOOD:
            doubtful.append(f"{score:.2f}  {what[0]}\n      heard: {' | '.join(heard)}")
            NOTES.parent.mkdir(parents=True, exist_ok=True)
            NOTES.write_text("\n".join(doubtful), encoding="utf8")
        if done % 10 == 0 or done == len(todo):
            print(f"{done}/{len(todo)} sentences ready after {(time.monotonic() - started) / 60:.0f} min, "
                  f"{again} made again, {len(doubtful)} to check by ear", flush=True)
    print("\n".join(["", "Listen to these yourself:", *doubtful] if doubtful else ["Every sentence was heard correctly."]))


if __name__ == "__main__":
    main()
