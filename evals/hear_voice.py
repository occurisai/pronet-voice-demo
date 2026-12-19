"""Make sample replies with each way of saying numbers, to choose by ear, and time them. Needs the Azure key.

    python -m evals.hear_voice      # about 1,500 characters of the free monthly 500,000
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from voice.azure import NUMBERS, ask_azure, load_env, ssml
from voice.replies import Speaker, code

OUT = Path(__file__).with_name("voice-samples")  # git ignores it


def main() -> None:
    load_env()
    key, region = os.getenv("AZURE_SPEECH_KEY", ""), os.getenv("AZURE_SPEECH_REGION", "")
    if not (key and region):
        raise SystemExit("Put AZURE_SPEECH_KEY and AZURE_SPEECH_REGION in .env first. See README.md.")
    OUT.mkdir(exist_ok=True)
    say = Speaker()
    card = dict(last4=code("9013"), reference=code("CBCC-582A"))
    replies = {"greeting": say.greeting(), "balance": say.say("balance", "ur", amount=say.money(184250)),
               "blocked": say.say("card_blocked", "ur", **card),
               "english": say.say("balance", "en", amount=say.money(184250)) + say.say("card_blocked", "en", **card)}
    for name, segments in replies.items():
        for numbers in NUMBERS if name in ("balance", "blocked") else NUMBERS[:1]:
            started = time.perf_counter()
            audio = ask_azure(key, region, ssml(segments, numbers))
            file = OUT / f"{name}-{numbers.replace(' ', '-')}.wav"
            file.write_bytes(audio)
            print(f"{time.perf_counter() - started:.2f} s  {file}")


if __name__ == "__main__":
    main()
