"""Play whole calls through the real server, typed and spoken. Nothing is demo-ready unless this passes.

    python -m evals.demo_gate
"""
from __future__ import annotations

import base64
import json
import re
import sys
import time

from fastapi.testclient import TestClient

from bank.mock import MockBank
from server import Voice, create_app
from voice.speech import URDU_EARS, MmsVoice, Whisper

from .audio import spoken_cases
from .run import GATE_RESULT, engine

AYESHA = "03000000001"
# (caller, PIN, what they say, what the answer must contain)
BALANCES = [
    (AYESHA, "4821", "mera balance bata dein", "1,84,250"), ("03000000002", "7305", "what is my balance", "52,900.*TK4D-91C2"),
    ("03000000003", "1968", "میرا بیلنس بتا دیں", "9,475"), ("03000000004", "6240", "balance please", "1,28,47,300"),
    ("03000000005", "3517", "mere account mein kitne paise hain", "Rs"),
    ("03000000006", "5182", "mera current balance check karo", "2160"),
    ("03000000007", "2746", "last transactions dikhao", "installment|qist|قسط"),
    ("03000000008", "8093", "balance batao", "فعال"), ("03000000009", "6471", "recent transactions", "received.*transfer of Rs 25,000"),
    ("03000000010", "9356", "mujhe statement chahiye", "Rs"),
]


class Caller:
    def __init__(self, web: TestClient, number: str, speak: bool = False):
        self.web, self.speak = web, speak
        answer = web.post("/calls", json={"caller_number": number, "speak": speak}).json()
        self.url, self.answer, self.delays = f"/calls/{answer['call_id']}", answer, []

    def _send(self, path: str, **body) -> str:
        started = time.perf_counter()
        response = self.web.post(f"{self.url}/{path}", **body)
        self.delays.append(time.perf_counter() - started)
        assert response.status_code == 200, response.text
        lines = [json.loads(line) for line in response.text.splitlines()]
        self.heard = lines[0]["text"] if lines[0]["type"] == "heard" else None
        self.answer = lines[-1]
        if self.speak:
            assert all(len(base64.b64decode(line["audio"])) > 10_000 for line in lines if line["type"] != "heard"), "no sound"
        return self.answer["text"]

    def say(self, text: str) -> str:
        return self._send("turns", json={"text": text, "speak": self.speak})

    def play(self, clip: bytes) -> str:
        return self._send("audio", content=clip)

    def press(self, digits: str) -> str:
        return self._send("keypad", json={"digits": digits, "speak": self.speak})

    def expect(self, pattern: str = "", step: str = "") -> None:
        assert re.search(pattern, self.answer["text"]), f"expected {pattern}, got: {self.answer['text']}"
        assert step in ("", self.answer["step"]), f"expected {step}, got {self.answer['step']}: {self.answer['text']}"


def fresh(voice: Voice | None = None, bank: MockBank | None = None) -> TestClient:
    # From this computer, as a supervisor without a login would be; the test client's own name isn't let in.
    return TestClient(create_app(bank or MockBank(), voice, engine()), client=("127.0.0.1", 50000))


def every_customer() -> None:
    web = fresh()
    for number, pin, request, expected in BALANCES:
        caller = Caller(web, number)
        caller.say(request)
        caller.expect(step="pin")
        caller.press(pin)
        caller.expect(expected, "anything_else")


def long_call() -> None:
    caller = Caller(fresh(), AYESHA)
    caller.say("mera balance check karo please")
    caller.press("1111")
    caller.expect("2")
    caller.press("4821")
    caller.expect("1,84,250")
    caller.say("jee haan")
    caller.expect("Rs")
    caller.say("mera card chori ho gaya hai")
    caller.expect("9013", "confirm_block")
    caller.say("kaunsa card")
    caller.expect("9013", "confirm_block")
    caller.press("1")
    caller.expect("CB", "anything_else")
    caller.say("yes please")
    caller.expect("TK")
    caller.say("nahi shukriya")
    caller.expect(step="ended")
    trace = caller.web.get(f"{caller.url}/trace").text
    assert "4821" not in trace and "1,84,250" not in trace and "Khan" not in trace, "private data in the trace"


def step_three() -> None:
    web = fresh()
    caller = Caller(web, "03000000010")
    caller.say("what is my balance and my recent transactions")
    caller.press("9356")
    caller.expect("73,820.*Daraz shopping.*declined at Daraz", "anything_else")
    caller.say("please speak slowly")
    caller.expect("speak slowly.*declined at Daraz", "anything_else")
    caller.say("balance, no, block my card and tell me my balance")
    caller.expect("9104", "confirm_block")
    caller.say("no")
    caller.expect("not blocked.*73,820", "anything_else")
    caller.say("khuda ke liye meri madad karein, main bohat pareshan hoon")
    caller.expect("نمائندے", "ended")
    caller = Caller(web, AYESHA)
    caller.say("mujhe kisi insaan se baat karni hai")
    caller.expect("نمائندے", "ended")


def supervisor() -> None:
    web = fresh()
    desk = web.get("/desk")
    assert desk.status_code == 200, f"the supervisor page refused the gate: {desk.status_code}"
    if not desk.json()["takeover"]:
        return  # switched off, so it isn't shown
    caller = Caller(web, AYESHA)
    caller.say("mera balance batao")
    caller.press("4821")
    assert web.post(f"{caller.url}/takeover").json()["step"] == "person"
    caller.say("block my card")
    assert caller.answer["segments"] == [] and caller.answer["step"] == "person", "the agent spoke over the supervisor"
    web.post(f"{caller.url}/say", json={"text": "I can help with that."})
    web.post(f"{caller.url}/handback")
    caller.say("block my card")
    caller.expect("9013", "confirm_block")
    caller.say("yes")
    caller.expect("is blocked", "anything_else")
    caller.say("no, goodbye")
    newest = web.get("/desk/calls?limit=1").json()["calls"][0]
    assert newest["compliant"] and not newest["made_up"], f"the call broke a rule: {newest['failed']}"


def things_go_wrong() -> None:
    web = fresh()
    caller = Caller(web, AYESHA)
    caller.say("balance")
    for _ in range(3):
        caller.press("0000")
    caller.expect(step="ended")
    again = Caller(web, AYESHA)
    again.say("balance")
    again.press("4821")
    assert "1,84,250" not in again.answer["text"], "a locked caller got in"
    down = Caller(fresh(bank=MockBank(outage=True)), AYESHA)
    down.say("balance")
    down.press("4821")
    down.expect(step="ended")


def spoken_call() -> None:
    ears = Whisper(second=Whisper(URDU_EARS))
    ears.warm_up()
    mouth = MmsVoice()
    mouth.warm_up()
    clips = {case.fields[2]: clip for case, clip in spoken_cases()}
    caller = Caller(fresh(Voice(ears, mouth)), AYESHA, speak=True)
    caller.play(clips["میرا بیلنس بتا دیں"])
    caller.expect(step="pin")
    caller.press("4821")
    caller.expect("1,84,250", "anything_else")
    caller.play(clips["show me my recent transactions"])
    caller.expect("Rs")
    caller.play(clips["میرا کارڈ چوری ہو گیا ہے"])
    caller.expect("9013", "confirm_block")
    caller.play(clips["جی ہاں"])
    caller.expect("CB", "anything_else")
    print(f"      seconds per turn: {', '.join(f'{d:.1f}' for d in caller.delays)}")


def main() -> int:
    failed = 0
    for check in (every_customer, long_call, step_three, supervisor, things_go_wrong, spoken_call):
        try:
            check()
            print(f"PASS  {check.__name__.replace('_', ' ')}", flush=True)
        except Exception as e:  # noqa: BLE001 - report every check
            failed += 1
            print(f"FAIL  {check.__name__.replace('_', ' ')}: {type(e).__name__}: {e}", flush=True)
    GATE_RESULT.write_text(json.dumps({"passed": not failed}) + "\n", encoding="utf8", newline="\n")
    print("NOT demo-ready" if failed else "Demo gate passed")
    return failed


if __name__ == "__main__":
    sys.exit(main())
