"""Score every feature on realistic cases and write evals/REPORT.md.

    python -m evals.run --dev      # only the half used for tuning, printed here
    python -m evals.run            # everything, and write the report

Each cases.txt lists one case per line. Within a group (first two columns) odd lines are for tuning and even lines are
held out: look at those only to score, never to adjust a rule. All of intent_blind is for tuning now, because its
failures were used to write examples. intent_fresh is the newest unseen set.
"""
from __future__ import annotations

import json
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
from voice.engines import Barrier, yes_or_no
from voice.features import FILE as FEATURES_FILE, Features
from voice.meaning import MeaningEngine
from voice.orchestrator import CallEnded
from voice.redactor import Redactor, normalize
from voice.replies import Speaker, plain

HERE = Path(__file__).parent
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
        fields = tuple(part.strip() for part in line.split("|", 3 if feature in ("background", "conversations") else -1))
        group = fields[:1] if feature in ("security", "numbers", "background", "conversations") else fields[:2]
        if feature == "numbers":
            group = ()
        cases.append(Case(fields, held_out=feature.endswith("_fresh") or feature != "intent_blind" and seen[group] % 2 == 1))
        seen[group] += 1
    return cases


# ---- one check per feature: returns "" if right, or what went wrong

@cache
def engine() -> MeaningEngine:
    return MeaningEngine()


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


def raised_voice() -> list[tuple[str, bool, bool]]:
    """(name, should notice, noticed) for computer voices made higher and louder, or just different phrases."""
    from voice.speech import RATE, decode

    from .audio import resample, spoken_cases
    clips = [decode(clip) for case, clip in spoken_cases() if case.fields[0] == "mixed"]
    out = []
    for i in range(len(clips) - 4):  # phrases four apart have the same voice
        calm, other = clips[i], clips[i + 4]
        upset = resample(other, RATE, int(RATE / 1.35)) * 1.8
        out += [(f"pair {i} raised", True, sounds_raised(measure(upset), measure(calm))),
                (f"pair {i} louder only", False, sounds_raised(measure(other * 1.6), measure(calm)))]
    return out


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
    trace = json.dumps(call.trace, ensure_ascii=False)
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
    ("Reading amounts", "numbers", numbers, 1.0, lambda c: True),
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
    return rows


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
    if not dev_only:
        (HERE / "REPORT.md").write_text(report(rows), encoding="utf8", newline="\n")
    return 0 if all(r["pass"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
