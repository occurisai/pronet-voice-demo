"""The scores only mean something if the engine has never seen the held-out phrases."""
from pathlib import Path

import pytest

from evals.run import load

EXAMPLES = Path(__file__).parent.parent / "voice" / "examples.txt"


@pytest.mark.parametrize("feature", ["intent", "intent_fresh", "speech"])
def test_held_out_phrases_are_not_training_examples(feature):
    lines = EXAMPLES.read_text(encoding="utf8").splitlines()
    seen = {line.split("|")[-1].strip().lower() for line in lines if "|" in line}
    held_out = [case.fields[-1] for case in load(feature) if case.held_out]
    assert held_out and not [phrase for phrase in held_out if phrase.strip().lower() in seen]


def test_a_call_id_that_holds_the_pin_digits_is_not_a_leak(monkeypatch):
    """Found on 19 December: about 1 security case in 1,500 failed because the random call id held 4821."""
    import uuid

    from evals import run

    class Id:
        hex = "000000000000000000000000004821ab"
    monkeypatch.setattr(uuid, "uuid4", lambda: Id)
    monkeypatch.setattr(run, "engine", lambda: __import__("voice.engines", fromlist=["RulesEngine"]).RulesEngine())
    assert run.security("action without yes", "block my card; #4821; I did not say yes") == ""


def test_a_pin_in_the_trace_is_still_found(monkeypatch):
    from evals import run
    from voice.orchestrator import Call
    call = Call("03000000001")
    call.log("note", text="4821")
    assert "4821" in run.without_call_id(call)


def test_the_demo_gate_reaches_the_supervisor_page(monkeypatch):
    """Found on 20 December on the laptop: after the login, the gate's test client got 401 from /desk."""
    from evals import demo_gate
    from voice.engines import RulesEngine
    monkeypatch.setattr(demo_gate, "engine", RulesEngine)
    assert demo_gate.fresh().get("/desk").status_code == 200
