"""Type a call from start to finish.

    python cli.py [caller number]

Type what the caller says. /outage switches the bank off and on, /trace shows the trace, /quit hangs up.
"""
from __future__ import annotations

import json
import sys
from getpass import getpass

from bank.mock import MockBank
from server import build_orchestrator
from voice.orchestrator import Step


def main() -> None:
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    bank = MockBank()
    agent = build_orchestrator(bank)
    call, reply = agent.start(sys.argv[1] if len(sys.argv) > 1 else "03000000001")
    print("Agent:", reply)
    while call.step is not Step.ended:
        at_pin = call.step is Step.pin
        prompt = "Keypad PIN: " if at_pin else "You: "
        try:
            # getpass hides the PIN, but needs a real terminal
            line = (getpass(prompt) if at_pin and sys.stdin.isatty() else input(prompt)).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if line == "/quit":
            break
        if line == "/trace":
            print(json.dumps(call.trace, ensure_ascii=False, indent=2))
        elif line == "/outage":
            bank.outage = not bank.outage
            print("(bank is down)" if bank.outage else "(bank is up)")
        elif line:
            print("Agent:", agent.keypad(call, line) if at_pin else agent.turn(call, line))


if __name__ == "__main__":
    main()
