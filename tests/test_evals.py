"""The scores only mean something if the engine has never seen the held-out phrases."""
from pathlib import Path

import pytest

from evals.run import load

EXAMPLES = Path(__file__).parent.parent / "voice" / "examples.txt"


@pytest.mark.parametrize("feature", ["intent", "intent_blind", "speech"])
def test_held_out_phrases_are_not_training_examples(feature):
    lines = EXAMPLES.read_text(encoding="utf8").splitlines()
    seen = {line.split("|")[-1].strip().lower() for line in lines if "|" in line}
    held_out = [case.fields[-1] for case in load(feature) if case.held_out]
    assert held_out and not [phrase for phrase in held_out if phrase.strip().lower() in seen]
