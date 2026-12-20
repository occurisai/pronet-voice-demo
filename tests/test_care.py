"""Several requests, memory, upset callers, accessibility, and the switches for them."""
import json

import numpy as np
import pytest

from server import build_orchestrator
from voice.care import Sound, measure, sounds_raised
from voice.features import FILE, Features, load_features
from voice.replies import plain

from .conftest import AYESHA, AYESHA_PIN, card_status, queued, tickets

RABIA, RABIA_PIN = "03000000010", "9356"
OFF = Features(*[False] * 6)


def reply(events):
    return plain(list(events)[-1].segments)


def say(agent, number, *steps, **options):
    call, _ = agent.start(number, **options)
    for step in steps:
        answer = reply(agent.keypad(call, step[1:]) if step[0] == "#" else agent.turn(call, step))
    return call, answer


@pytest.fixture
def agent(bank):
    return build_orchestrator(bank, features=Features())


def test_requests_wait_until_the_card_is_settled(agent, bank):
    call, answer = say(agent, AYESHA, "tell me my balance and block my card", f"#{AYESHA_PIN}")
    assert "9013" in answer and "1,84,250" not in answer
    answer = reply(agent.turn(call, "yes"))
    assert "is blocked" in answer and "1,84,250" in answer and card_status(bank) == "blocked"


def test_background_is_mentioned_once_and_only_after_the_pin(agent):
    call, answer = say(agent, RABIA, "balance", f"#{RABIA_PIN}")
    assert "declined at Daraz" in answer
    assert "declined" not in reply(agent.turn(call, "show my recent transactions"))
    trace = json.dumps(call.trace).replace(call.call_id, "[call id]")  # the random id can hold any digits
    assert "Daraz" not in trace and "89999" not in trace


def test_the_next_call_remembers_the_request(agent, bank):
    say(agent, AYESHA, "I need a new card", f"#{AYESHA_PIN}")
    [(reference, _)] = tickets(bank)
    assert reference in say(agent, AYESHA, "balance", f"#{AYESHA_PIN}")[1]
    assert reference in say(agent, AYESHA, "I need a new card", f"#{AYESHA_PIN}")[1]
    assert len(tickets(bank)) == 1


def test_upset_caller_goes_to_a_person_but_a_stolen_card_is_blocked_first(agent, bank):
    call, answer = say(agent, AYESHA, "please help me, all my money is gone")
    assert "right now" in answer and queued(call, "handoff_care")
    call, _ = say(agent, AYESHA, "I'm so scared, my card was stolen, block it", f"#{AYESHA_PIN}")
    answer = reply(agent.turn(call, "yes"))
    assert card_status(bank) == "blocked" and "transferring you to an agent" in answer and queued(call)


def test_repeat_slower_and_person(agent):
    call, balance = say(agent, AYESHA, "balance", f"#{AYESHA_PIN}")
    assert reply(agent.turn(call, "can you repeat that please")) == balance
    assert balance in reply(agent.turn(call, "please speak slowly")) and call.slow
    assert "agent" in reply(agent.turn(call, "let me talk to a person")) and queued(call, "handoff_person")


def test_elderly_callers_get_one_more_try(agent):
    call, _ = say(agent, AYESHA, "sing a song", elderly=True)
    assert call.slow and "few words" in reply(agent.turn(call, "sing a song"))
    assert "press 1" in reply(agent.turn(call, "sing a song"))


def test_switched_off_features_stay_silent(bank):
    agent = build_orchestrator(bank, features=OFF)
    call, answer = say(agent, RABIA, "what is my balance and block my card", f"#{RABIA_PIN}", elderly=True)
    assert "9104" in answer and not call.queue and not call.slow
    assert "declined" not in say(agent, RABIA, "balance", f"#{RABIA_PIN}")[1]
    agent.hear(call, Sound(-20, 200))
    assert call.usual is None


def test_raised_voice():
    def voice(pitch, size):
        return np.sin(np.arange(16000) * 2 * np.pi * pitch / 16000).astype(np.float32) * size
    calm = measure(voice(150, 0.2))
    assert calm.pitch == pytest.approx(150, rel=0.03)
    assert sounds_raised(measure(voice(220, 0.4)), calm) and not sounds_raised(measure(voice(150, 0.4)), calm)
    assert measure(np.zeros(16000, np.float32)) is None and not sounds_raised(None, calm)


def test_the_switches_file_is_valid():
    assert isinstance(load_features(), Features) and set(json.loads(FILE.read_text())) == set(Features.__annotations__)


def test_silence_is_not_a_misunderstanding(agent):
    call, answer = say(agent, AYESHA, " ", " ")
    assert "couldn't hear you" in answer and call.unclear == 0
    assert "say that again" in reply(agent.turn(call, "sing a song"))
    for _ in range(4):  # nobody is there
        answer = reply(agent.turn(call, ""))
    assert "transferring you" in answer


def test_without_the_supervisor_page_a_person_is_only_a_sentence_and_the_call_ends(bank):
    from server import build_orchestrator
    from voice.features import Features
    agent = build_orchestrator(bank, features=Features(takeover=False))
    call, _ = agent.start(AYESHA)
    list(agent.turn(call, "let me talk to a person"))
    assert call.step == "ended" and [e["outcome"] for e in call.trace if e["event"] == "call_ended"] == ["handoff"]
