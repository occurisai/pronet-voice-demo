"""Make every line of the demo in the cloned voice before the meeting, so none of them is made during a call.

    python voice_server/server.py       # in another window, with a recorded voice
    python -m evals.prepare_voice       # again after changing a reply or the recording
"""
from __future__ import annotations

import sys
import time
import urllib.error

from fastapi.testclient import TestClient

from bank.mock import MockBank
from server import Voice, create_app
from voice.cloned import ask_service, spoken
from voice.replies import Speaker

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


def main() -> None:
    todo = lines()
    started = time.monotonic()
    for done, what in enumerate(todo, 1):
        try:
            ask_service(*what, timeout=300)
        except urllib.error.HTTPError as e:
            sys.exit(f"The voice service answered {e.code}: {e.read().decode()}")
        except OSError:
            sys.exit("The voice service isn't running. Start it with: python voice_server/server.py")
        if done % 10 == 0 or done == len(todo):
            print(f"{done}/{len(todo)} lines ready after {(time.monotonic() - started) / 60:.0f} min", flush=True)


if __name__ == "__main__":
    main()
