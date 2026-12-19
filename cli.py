"""Type a call from start to finish.

    python cli.py [caller number] [--script urdu]

Urdu is shown in Roman letters, because many consoles can't show right-to-left text.
Type what the caller says, or keypad digits. /outage switches the bank off and on, /trace shows the trace, /quit hangs up.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from getpass import getpass

from bank.mock import MockBank
from server import build_orchestrator
from voice.orchestrator import Step
from voice.replies import plain

try:
    import msvcrt
except ImportError:  # not Windows
    msvcrt = None

PIN_PROMPT = "Keypad PIN (4 digits, then Enter): "


def read_pin(getch: Callable[[], str]) -> str:
    """Read up to 4 digits, showing a * for each. The digits themselves are never shown."""
    print(PIN_PROMPT, end="", flush=True)
    pin = ""
    while (key := getch()) not in "\r\n":
        if key == "\x03":  # Ctrl+C
            raise KeyboardInterrupt
        if key in "\x00\xe0":  # arrow and function keys arrive as two characters
            getch()
        elif key in "\b\x7f" and pin:  # Backspace, Ctrl+Backspace
            pin = pin[:-1]
            print("\b \b", end="", flush=True)
        elif key in "0123456789" and len(pin) < 4:
            pin += key
            print("*", end="", flush=True)
    print()
    return pin


def ask_pin() -> str:
    if not sys.stdin.isatty():
        return input(PIN_PROMPT)
    if msvcrt:
        return read_pin(msvcrt.getwch)
    return getpass("Keypad PIN (4 digits, then Enter; nothing shows while you type): ")


def main() -> None:
    args = argparse.ArgumentParser(description="Type a call from start to finish.")
    args.add_argument("caller_number", nargs="?", default="03000000001")
    args.add_argument("--script", choices=["roman", "urdu"], default="roman", help="how Urdu is shown")
    options = args.parse_args()
    roman = options.script == "roman"
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    bank = MockBank()
    agent = build_orchestrator(bank)
    call, reply = agent.start(options.caller_number)
    print("Agent:", plain(reply, roman))
    while call.step is not Step.ended:
        at_pin = call.step is Step.pin
        try:
            line = (ask_pin() if at_pin else input("You: ")).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if line == "/quit":
            break
        if line == "/trace":
            print(json.dumps(call.trace, ensure_ascii=False, indent=2))
        elif line == "/outage":
            bank.outage = not bank.outage
            print("(bank is down)" if bank.outage else "(bank is up)")
        elif line or at_pin:
            pressed = at_pin or (line.isascii() and line.isdigit())
            for event in agent.keypad(call, line) if pressed else agent.turn(call, line):
                print("Agent:", plain(event.segments, roman))


if __name__ == "__main__":
    main()
