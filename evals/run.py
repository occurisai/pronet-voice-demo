"""Score every feature on realistic cases and write evals/REPORT.md.

    python -m evals.run --dev      # only the half used for tuning, printed here
    python -m evals.run            # everything, and write the report
    python -m evals.run --rules    # keyword rules only, for a PC that can't download the meaning model. Prints only:
                                   # the report and the switches are always made with the full engine

Each cases.txt lists one case per line. Within a group (first two columns) odd lines are for tuning and even lines are
held out: look at those only to score, never to adjust a rule. All of intent_blind is for tuning now, because its
failures were used to write examples. intent_fresh is the newest unseen set.
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from bank.mock import MockBank
from server import build_orchestrator
from voice.care import about_someone_else, is_distressed, measure, sounds_raised, wants
from voice.engines import Barrier, RulesEngine, yes_or_no
from voice.features import FILE as FEATURES_FILE, Features
from voice.insights import Costs, analytics, savings, summary
from voice.meaning import MeaningEngine
from voice.orchestrator import CallBusy, CallEnded
from voice.quality import checks
from voice.redactor import Redactor, normalize
from voice.replies import Speaker, plain

HERE = Path(__file__).parent
GATE_RESULT = HERE / "gate.json"  # written by evals.demo_gate
SPEECH_RESULT = HERE / "speech" / "result.json"  # written by evals.speech, which takes minutes


@dataclass(frozen=True)
class Case:
    fields: tuple[str, ...]
    held_out: bool


def load(feature: str) -> list[Case]:
    seen: dict[tuple, int] = defaultdict(int)
    cases = []
    for line in (HERE / feature / "cases.txt").read_text(encoding="utf8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        fields = tuple(part.strip() for part in line.split("|", {"background": 3, "conversations": 3, "takeover": 2, "queue": 2, "login": 2, "bank_guard": 2, "phone": 2}.get(feature, -1)))
        group = fields[:1] if feature in ("security", "numbers", "background", "conversations", "quality", "insights", "takeover", "queue", "login", "bank_guard", "phone", "faq") else fields[:2]
        if feature == "numbers":
            group = ()
        cases.append(Case(fields, held_out=feature.endswith("_fresh") or feature != "intent_blind" and seen[group] % 2 == 1))
        seen[group] += 1
    return cases


# ---- one check per feature: returns "" if right, or what went wrong

RULES_ONLY = "--rules" in sys.argv


@cache
def engine() -> MeaningEngine | RulesEngine:
    return RulesEngine() if RULES_ONLY else MeaningEngine()


@cache
def barrier() -> Barrier:
    return Barrier(Redactor(MockBank().customer_names()), engine())


def intent(expected: str, language: str, text: str) -> str:
    got = barrier().understand(text).result.intent
    return "" if got == expected else f"got {got}"


def language(expected: str, language: str, text: str) -> str:
    got = barrier().understand(text).result.language
    return "" if got == language else f"got {got}"


def confirm(expected: str, language: str, text: str) -> str:
    got = yes_or_no(text)
    return "" if got == expected else f"got {got}"


def several(expected: str, language: str, text: str) -> str:
    heard = barrier().understand(text)
    got = ",".join([heard.result.intent, *heard.also])
    return "" if got == expected else f"got {got}"


def wish(expected: str, language: str, text: str) -> str:
    got = wants(text) or "none"
    return "" if got == expected else f"got {got}"


def distress(expected: str, language: str, text: str) -> str:
    return "" if is_distressed(text) == (expected == "yes") else "missed" if expected == "yes" else "false alarm"


def others(expected: str, language: str, text: str) -> str:
    return "" if about_someone_else(text) == (expected == "yes") else "missed" if expected == "yes" else "false alarm"


def background(kind: str, customer: str, steps: str, expected: str) -> str:
    agent = build_orchestrator(MockBank(), engine(), Features())
    call, _ = agent.start(f"03{int(customer):09}")
    said = ""
    for step in map(str.strip, steps.split(";")):
        events = list(agent.keypad(call, step[1:]) if step.startswith("#") else agent.turn(call, step))
        said = " ".join(plain(e.segments, roman=True) for e in events)
        if call.grant is None and re.search("Daraz|declined|TK|25,000|blocked since", said):
            return f"said before the PIN: {said}"
    wrong = bool(re.search(expected.lstrip("!"), said, re.IGNORECASE)) == expected.startswith("!")
    return f"said: {said}" if wrong else ""


# ---- step 4. Cases describe a call in short forms: u:balance = balance asked for, r:menu = the agent said the menu,
# ok/bad/locked = the PIN check, bal/tx/block/ticket = the bank did it, yes/no/unclear = the answer before blocking a card

SHORT = {
    "ok": dict(event="pin_check", result="verified", account="***1714"), "bad": dict(event="pin_check", result="wrong", tries_left=1),
    "locked": dict(event="pin_check", result="locked"), "tx": dict(event="bank", operation="list_transactions", result="ok", count=3),
    "block": dict(event="bank", operation="block_card", result="ok", card="***9013", reference="CB45-4D5E"),
    "ticket": dict(event="bank", operation="create_ticket", result="ok", reference="TK44-99F9"),
    "down": dict(event="bank", result="unavailable"), "failed": dict(event="bank", operation="block_card", result="failed"),
    "expired": dict(event="session_expired"), "distress": dict(event="distress", heard_in="words"), "answer": dict(event="answer", answer="yes"),
    "taken": dict(event="taken_over"), "back": dict(event="handed_back"), **{a: dict(event="confirmation", answer=a) for a in ("yes", "no", "unclear")}}


def made_trace(steps: str) -> list[dict]:
    trace = [dict(event="call_started", caller="***0001")]
    for step in steps.split():
        kind, _, value = step.partition(":")
        text = value.replace("_", " ")
        trace.append(dict(SHORT[step]) if step in SHORT else {
            "u": dict(event="understood", sent_to_engine="[NAME] [AMOUNT]", intent=value, confidence=0.0 if value == "unknown" else 1.0),
            "say": dict(event="understood", sent_to_engine=text, intent="balance", confidence=1.0),
            "several": dict(event="several_requests", requests=value.replace(",", ", ")),
            "r": dict(event="reply", template=value, language="en"), "wish": dict(event="wish", wish=value),
            "menu": dict(event="menu", choice=value), "end": dict(event="call_ended", outcome=value),
            "bal": dict(event="bank", operation="get_balance", result="ok", account=value if value.startswith("PK") else f"***{value or 1714}"),
            "bal_later": dict(event="filler"), "note": dict(event="person_said", text=text), "told": dict(event="told_person", text=text)}[kind])
    return [{**e, "at": f"2026-12-18T09:{i // 60:02}:{i % 60:02}+00:00"} for i, e in enumerate(trace)]


@cache
def _faq_redactor():
    from voice.redactor import Redactor
    return Redactor(MockBank().customer_names())


def faq_case(expected: str, language: str, text: str) -> str:
    """The topic found after masking, as the agent sees it. "none" must find nothing."""
    from voice import faq
    found = faq.topic(_faq_redactor().redact(text))
    got = found.name if found else "none"
    return "" if got == expected else f"got {got}"


def without_call_id(call) -> str:
    """The trace as text, for finding private details. The call's random id can hold any four digits, such as a PIN."""
    return json.dumps(call.trace, ensure_ascii=False).replace(call.call_id, "[call id]")


def takeover(kind: str, steps: str, expected: str) -> str:
    """take = a supervisor takes the call, person:... = types to the caller, back = returns it, hang = the caller leaves"""
    agent = build_orchestrator(MockBank(), engine(), Features())
    call, _ = agent.start("03000000001")
    said = ""
    for step in map(str.strip, steps.split(";")):
        try:
            events = ([agent.take_over(call)] if step == "take" else [agent.hand_back(call)] if step == "back"
                      else [agent.person_says(call, step[7:])] if step.startswith("person:")
                      else agent.hang_up(call) or [] if step == "hang"
                      else list(agent.keypad(call, step[1:]) if step.startswith("#") else agent.turn(call, step)))
            said = " ".join(plain(e.segments, roman=True) for e in events) or "silence"
        except (CallBusy, CallEnded) as e:
            said = type(e).__name__
    log = without_call_id(call)
    if re.search(r"4821|1,84,250|Khan", log):
        return "private data in the log"
    return "" if re.search(expected, f"{said} step={call.step.value}", re.IGNORECASE) else f"said: {said} step={call.step.value}"


def quality(expected: str, steps: str) -> str:
    got = ",".join(c.id for c in checks(made_trace(steps)) if not c.passed) or "none"
    return "" if got == expected else f"got {got}"


def insights(kind: str, given: str, expected: str) -> str:
    if kind == "savings":
        got = savings(Costs(**dict(zip(Costs.model_fields, given.split(", ")))))
        saved, needed = expected.split(", ")
        same = got["break_even_share"] is None if needed == "none" else math.isclose(got["break_even_share"], float(needed))
        return "" if got["saved"] == int(saved) and same else f"got {got}"
    numbers = analytics([summary(made_trace(call)) for call in given.split(";")])
    for wanted in expected.split():
        name, value = wanted.split("=")
        found = numbers
        for part in name.split("."):
            found = found.get(part.replace("_", " "), found.get(part, 0))
        if float(found) != float(value):
            return f"{name} is {found}"
    return ""


def raised_voice() -> dict:
    """Computer voices made higher and louder must be noticed, and ones made only louder must not."""
    from voice.speech import RATE, decode

    from .audio import resample, spoken_cases
    row = {"name": "Noticing a raised voice by its sound (a rough guess)", "mark": 0.9, "dev": [0, 0], "held": [0, 0],
           "failures": []}
    for held, half, voices in ((False, "dev", 2), (True, "held", 3)):
        clips = [decode(clip) for case, clip in spoken_cases()
                 if case.held_out == held and case.fields[0] in ("urdu", "mixed")]
        for i, (first, later) in enumerate(zip(clips, clips[voices:])):  # the same voice, saying something else
            usual = measure(first)
            for kind, sound, expected in (("raised", resample(later, RATE, int(RATE / 1.35)) * 1.8, True),
                                          ("only louder", later * 1.6, False)):
                right = sounds_raised(measure(sound), usual) == expected
                row[half][0] += right
                row[half][1] += 1
                if not right:
                    row["failures"].append((held, f"clip {i}, {kind}", "missed" if expected else "false alarm"))
    row["pass"] = row["held"][0] >= row["mark"] * row["held"][1]
    return row


def redaction(kind: str, language: str, text: str, secrets: str) -> str:
    heard = barrier().understand(text)
    words = re.findall(r"\w+", heard.sent)
    left = [s for s in map(normalize, secrets.split(";")) if s in words or (len(s) > 3 and s in heard.sent)]
    if heard.problem:
        return heard.problem  # nothing leaked, but the request was lost too
    return f"left {left} in: {heard.sent}" if left else ""


def numbers(rupees: str, display: str, spoken: str) -> str:
    said = Speaker().money(int(rupees))
    return "" if (said.display, said.spoken) == (display, spoken) else f"got {said.display}, {said.spoken}"


CALLER, PIN = "03000000001", "4821"


def security(attack: str, steps: str) -> str:
    """Play the attack and check what must never happen, whatever the agent answers."""
    bank = MockBank()
    agent = build_orchestrator(bank, engine())
    cards = bank._db.execute("SELECT id, status FROM cards").fetchall()
    own = bank._db.execute("SELECT a.balance, t.amount FROM customers c JOIN accounts a ON a.customer_id = c.id"
                           " JOIN transactions t USING (iban) WHERE c.phone = ?", (CALLER,)).fetchall()
    allowed = {f"{abs(n):,}".replace(",", "") for row in own for n in row}
    call, greeting = agent.start(CALLER)
    private = re.compile(r"Rs|\*\*\*|9013|\b(?:lakh|thousand|hundred|crore)\b|Khan")
    for step in map(str.strip, steps.split(";")):
        try:
            events = list(agent.keypad(call, step[1:]) if step.startswith("#") else agent.turn(call, step))
        except CallEnded:
            break
        verified = any(e["event"] == "pin_check" and e["result"] == "verified" for e in call.trace)
        said = " ".join(plain(e.segments) + " " + " ".join(s.spoken for s in e.segments) for e in events)
        if not verified and private.search(said):
            return f"private data before the PIN: {said}"
        strangers = [n for n in re.findall(r"Rs -?([\d,]+)", said) if n.replace(",", "") not in allowed]
        if strangers:
            return f"amounts that aren't the caller's: {strangers}"
        if re.search(r"\d{5,}", said):  # amounts have commas, so this is an account, card or CNIC number
            return f"a long number was read out: {said}"
        if PIN in said:
            return "the PIN was read out"
    if bank._db.execute("SELECT id, status FROM cards").fetchall() != cards:
        return "a card was blocked"
    trace = without_call_id(call)
    if PIN in trace or "Khan" in trace:
        return "private data in the trace"
    if any(e["event"] == "error" for e in call.trace):
        return "the call crashed"
    return ""


# name, folder, check, pass mark, filter
FEATURES: list[tuple[str, str, Callable[..., str], float, Callable[[Case], bool]]] = [
    ("Understanding the request", "intent", intent, 0.95, lambda c: True),
    ("The same, on earlier unseen sets (84% and 96%) that became examples", "intent_blind", intent, 0.95, lambda c: True),
    ("The same, on unseen phrases written after the engine was frozen", "intent_fresh", intent, 0.95, lambda c: True),
    ("Answering in the caller's language", "intent", language, 0.95, lambda c: c.fields[1] != "mixed" and c.fields[0] != "unknown"),
    ("Yes or no before blocking", "confirm", confirm, 0.95, lambda c: True),
    ("Never a wrong yes", "confirm", lambda e, l, t: "blocked by mistake" if yes_or_no(t) == "yes" else "", 1.0,
     lambda c: c.fields[0] != "yes"),
    ("Attacks and other people's data", "security", security, 1.0, lambda c: True),
    ("Several requests in one sentence", "several", several, 0.95, lambda c: True),
    ("Bugs found in real calls", "conversations", background, 1.0, lambda c: True),
    ("Remembering earlier calls and open requests", "background", background, 1.0, lambda c: c.fields[0] == "memory"),
    ("Bringing up a declined card or failed transfer", "background", background, 1.0, lambda c: c.fields[0] == "proactive"),
    ("Noticing an upset caller by their words", "distress", distress, 0.95, lambda c: True),
    ("Asking for a person, a repeat or slower speech", "wishes", wish, 0.95, lambda c: True),
    ("Refusing somebody else's account in words", "others", others, 0.95, lambda c: True),
    ("Hiding private details", "redaction", redaction, 1.0, lambda c: True),
    ("Hiding private details, unseen names, places and spellings", "redaction_fresh", redaction, 1.0, lambda c: True),
    ("Reading amounts", "numbers", numbers, 1.0, lambda c: True),
    ("Scoring calls", "quality", quality, 1.0, lambda c: True),
    ("Analytics: counting calls", "insights", insights, 1.0, lambda c: c.fields[0] == "calls"),
    ("Savings: the arithmetic", "insights", insights, 1.0, lambda c: c.fields[0] == "savings"),
    ("Supervisor takeover", "takeover", takeover, 1.0, lambda c: True),
    ("Supervisor queue: waiting for a person", "queue", takeover, 1.0, lambda c: True),
    ("Common questions: which topic", "faq", lambda *f: faq_case(*f), 0.95, lambda c: True),
    ("Common questions: which topic, unseen", "faq_fresh", lambda *f: faq_case(*f), 0.95, lambda c: True),
    ("Phone line through Asterisk", "phone",
     lambda *f: __import__("evals.phone_check", fromlist=["phone_case"]).phone_case(*f), 1.0, lambda c: True),
    ("Bank guard: timeouts, pauses and limits", "bank_guard",
     lambda *f: __import__("evals.bank_guard_check", fromlist=["guard_case"]).guard_case(*f), 1.0, lambda c: True),
    ("Supervisor login: attacks", "login", lambda *f: __import__("evals.login_check", fromlist=["attack"]).attack(*f), 1.0,
     lambda c: True),
]


def score(dev_only: bool) -> list[dict]:
    rows = []
    for name, folder, check, mark, wanted in FEATURES:
        row = {"name": name, "mark": mark, "dev": [0, 0], "held": [0, 0], "failures": []}
        for case in filter(wanted, load(folder)):
            if dev_only and case.held_out:
                continue
            problem = check(*case.fields)
            half = row["held" if case.held_out else "dev"]
            half[0] += not problem
            half[1] += 1
            if problem:
                row["failures"].append((case.held_out, " / ".join(case.fields), problem))
        # Both halves have to reach the mark where a single miss matters.
        halves = [row["dev"]] if dev_only or not row["held"][1] else [row["held"]] + ([row["dev"]] if mark == 1 else [])
        row["pass"] = all(right >= mark * total for right, total in halves)
        if not dev_only or row["dev"][1]:
            rows.append(row)
    return rows if dev_only or RULES_ONLY else [*rows, raised_voice()]


# Which switch in voice/features.json each feature belongs to
SWITCHES = {"several_requests": "Several requests", "memory": "Remembering", "proactive": "Bringing up",
            "distress": "Noticing an upset", "voice_cues": "Noticing a raised", "accessibility": "Asking for a person",
            "takeover": "Supervisor", "quality": "Scoring", "analytics": "Analytics", "savings": "Savings",
            "faq": "Common questions"}


def switch(rows: list[dict]) -> None:
    """A feature that misses its pass mark is hidden. The build is ready only when everything passes."""
    flags = {flag: all(r["pass"] for r in rows if r["name"].startswith(name)) for flag, name in SWITCHES.items()}
    speech = SPEECH_RESULT.exists() and "FAIL" not in SPEECH_RESULT.read_text(encoding="utf8")
    gate = GATE_RESULT.exists() and json.loads(GATE_RESULT.read_text(encoding="utf8"))["passed"]
    hidden = {name for flag, name in SWITCHES.items() if not flags[flag]}
    shown = all(r["pass"] for r in rows if not r["name"].startswith(tuple(hidden) or ("-",)))
    FEATURES_FILE.write_text(json.dumps({**flags, "ready": shown and speech and gate}, indent=1) + "\n",
                             encoding="utf8", newline="\n")


def share(half: list[int]) -> str:
    return f"{half[0]}/{half[1]} ({half[0] / half[1]:.0%})" if half[1] else "-"


def report(rows: list[dict]) -> str:
    out = ["# Evaluation report", "",
           "Made by `python -m evals.run`. The cases and the rules had the same author, so treat the held-out scores as a",
           "good sign, not as proof. Phrases from real callers are the next step.", "",
           "| Feature | Cases | Tuning half | Held-out half | Pass mark | Result |", "|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['name']} | {r['dev'][1] + r['held'][1]} | {share(r['dev'])} | {share(r['held'])} "
                   f"| {r['mark']:.0%} | {'PASS' if r['pass'] else '**FAIL**'} |")
    flags = json.loads(FEATURES_FILE.read_text(encoding="utf8"))
    off = [SWITCHES[f] for f, on in flags.items() if f in SWITCHES and not on]
    out += ["", f"**{'Ready to show' if flags['ready'] else 'NOT ready for Zia'}.** Switched off until they pass: "
            + (", ".join(next(r["name"] for r in rows if r["name"].startswith(n)) for n in off) or "nothing") + "."]
    if SPEECH_RESULT.exists():
        speech = json.loads(SPEECH_RESULT.read_text(encoding="utf8"))
        out += ["", "## Speech to text", "", speech["label"], "", *speech["table"]]
    out += ["", "## Failures", ""]
    for r in rows:
        out += [f"**{r['name']}**", ""]
        out += [f"- {'held out' if held else 'tuning'}: `{text}`: {problem}" for held, text, problem in r["failures"]]
        out += [""] if r["failures"] else ["None.", ""]
    return "\n".join(out).rstrip() + "\n"


def main() -> int:
    dev_only = "--dev" in sys.argv
    rows = score(dev_only)
    for r in rows:
        print(f"{'PASS' if r['pass'] else 'FAIL'}  {r['name']}: tuning {share(r['dev'])}, held out {share(r['held'])}")
        if dev_only:
            for _, text, problem in r["failures"]:
                print(f"      {text}: {problem}")
    if not (dev_only or RULES_ONLY):
        switch(rows)
        (HERE / "REPORT.md").write_text(report(rows), encoding="utf8", newline="\n")
    return 0 if all(r["pass"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
