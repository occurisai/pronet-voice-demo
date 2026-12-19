"""Score speech to text on the spoken cases, by kind of speech, and save the result for evals/REPORT.md.

    python -m evals.listen --dev            # the tuning half, with every mistake
    python -m evals.listen                  # the held-out half, saved for the report
    python -m evals.listen --model FOLDER   # try another Whisper model without saving
"""
from __future__ import annotations

import argparse
import csv
import json
import time
from collections import defaultdict
from pathlib import Path

from voice.engines import heard_yes_or_no
from voice.redactor import normalize
from voice.speech import MODELS_DIR, URDU_EARS, SpeechToText, Whisper, decode

from .audio import spoken_cases
from .run import SPEECH_RESULT, Case, barrier

MARKS = {"short urdu": 0.98, "short english": 0.98, "short mixed": 0.98, "urdu": 0.9, "english": 0.9, "mixed": 0.9}
LABEL = ("**Computer voices only.** No real caller has been tested yet. The held-out half uses voices that the tuning "
         "half never heard, three speeds, and added noise, at 8 kHz phone quality. These held-out clips have been scored "
         "several times during development, so new ones are needed before trusting small differences. Two models read "
         "each yes or no, and a yes needs two readings that agree.")


REAL = Path(__file__).parent / "speech" / "real"


def phrases() -> dict[str, dict[str, str]]:
    with open(REAL / "phrases.csv", encoding="utf8") as file:
        return {row["line"]: row for row in csv.DictReader(file)}


def real_recordings(folder: Path = REAL, speaker: str = "*") -> list[tuple[Case, bytes]]:
    """Files named <speaker>/<setting>/<line>.wav, made on the /record page."""
    known = phrases()
    return [(Case((row["kind"], row["expected"], f"{path.parent.relative_to(folder).as_posix()}/{path.stem} {row['say']}"),
                  True), path.read_bytes())
            for path in sorted(folder.glob(f"{speaker}/*/*.wav")) if (row := known.get(path.stem))]


def hear(ears: SpeechToText, expected: str, clip: bytes) -> tuple[str, list[str]]:
    """What the agent would understand, and what it heard."""
    answer = expected in ("yes", "no")
    readings = ears.transcribe(clip, answer=answer)
    return (heard_yes_or_no(readings) if answer else barrier().understand_any(readings).result.intent), readings


HUMAN = ("azeem-ahmed/Common_Voice_Corpus_22_0_Urdu", "ed986b8f7a7b10d85e861210cddacd9a8fee8568")  # CC0


def human_speech(ears: Whisper, count: int = 40) -> str:
    """Word errors on sentences read aloud by volunteers. Not banking, but real people with real microphones."""
    import random

    from huggingface_hub import hf_hub_download
    repo, revision = HUMAN
    where = dict(repo_type="dataset", revision=revision, cache_dir=MODELS_DIR)
    with open(hf_hub_download(repo, "test.tsv", **where), encoding="utf8") as file:
        rows = list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))
    wrong = total = 0
    speakers = random.Random(1).sample(sorted({r["client_id"] for r in rows}), count)
    for speaker in speakers:
        row = next(r for r in rows if r["client_id"] == speaker)
        path = hf_hub_download(repo, row["path"], **where)
        expected = words(row["sentence"])
        wrong += wrong_words(expected, words(ears.readings(decode(Path(path).read_bytes()))[0][0]))
        total += len(expected)
    return (f"Real people: {wrong / total:.0%} of words wrong on {count} general Urdu sentences from {count} speakers "
            "(Mozilla Common Voice 22, public domain). These aren't banking requests, so this shows accent and microphone "
            "handling only.")


def words(text: str) -> list[str]:
    return "".join(ch if ch.isalnum() else " " for ch in normalize(text)).split()


def wrong_words(expected: list[str], heard: list[str]) -> int:
    row = list(range(len(heard) + 1))
    for i, a in enumerate(expected, 1):
        previous, row[0] = row[0], i
        for j, b in enumerate(heard, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (a != b))
    return row[-1]


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--dev", action="store_true")
    args.add_argument("--model", default="small")
    args.add_argument("--kind", default="", help="only kinds of speech containing this")
    args.add_argument("--real", action="store_true", help="recordings of real people in evals/speech/real")
    options = args.parse_args()
    ears = Whisper(options.model, second=Whisper(URDU_EARS) if options.model == "small" else None)
    ears.warm_up()
    right, total, harmful, seconds = defaultdict(int), defaultdict(int), defaultdict(int), []
    clips = real_recordings() if options.real else spoken_cases()
    if not clips:
        raise SystemExit(f"No recordings yet. See {REAL / 'README.md'}")
    for case, clip in clips:
        if not options.real and case.held_out == options.dev or options.kind not in case.fields[0]:
            continue
        kind, expected, text = case.fields
        started = time.perf_counter()
        got, readings = hear(ears, expected, clip)
        seconds.append(time.perf_counter() - started)
        harmful[kind] += got not in (expected, "unknown", "unclear")
        total[kind] += 1
        right[kind] += got == expected
        if (options.dev or options.real) and got != expected:
            print(f"  {expected} but got {got}: {text} -> {readings}", flush=True)
    seconds.sort()
    table = ["| Kind of speech | Understood | Wrong answer (the rest are asked again) | Pass mark | Result |", "|---|---|---|---|---|"]
    table += [f"| {k} | {right[k]}/{total[k]} ({right[k] / total[k]:.0%}) | {harmful[k]} | {mark:.0%} "
              f"| {'PASS' if right[k] >= mark * total[k] else '**FAIL**'} |" for k, mark in MARKS.items() if total[k]]
    table += ["", f"Time per phrase: {seconds[len(seconds) // 2]:.1f} s typical, {seconds[int(len(seconds) * .9)]:.1f} s slow."]
    if not (options.dev or options.kind or options.real):
        table += ["", human_speech(ears)]
    print("\n".join(table))
    if not (options.dev or options.kind or options.real) and options.model == "small":
        SPEECH_RESULT.write_text(json.dumps({"label": LABEL, "table": table}, ensure_ascii=False, indent=1),
                                 encoding="utf8", newline="\n")


if __name__ == "__main__":
    main()
