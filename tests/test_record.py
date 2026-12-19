"""The recording page with a fake decoder and fake ears, so no model is needed."""
import csv
import json
import wave

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from evals import listen, record
from voice.engines import Barrier, RulesEngine
from voice.redactor import Redactor
from voice.speech import RATE

TAKE = {"speaker": "p1", "setting": "quiet", "line": "13", "gender": "female", "city": "Lahore"}


class Ears:
    def transcribe(self, audio, answer=False):
        return ["haan"] if answer else ["mera balance"]


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(record, "decode", lambda data: np.full(RATE, 0.5 if data == b"voice" else 0, dtype=np.float32))
    monkeypatch.setattr(listen, "barrier", lambda: Barrier(Redactor(["Ayesha Khan"]), RulesEngine()))
    app = FastAPI()
    record.add_recorder(app, Ears(), tmp_path)
    return TestClient(app)


def rows(folder):
    with open(folder / "labels.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def test_a_recording_is_saved_as_16_khz_mono_with_its_label(web, tmp_path):
    assert web.put("/record/take", params=TAKE, content=b"voice").status_code == 200
    with wave.open(str(tmp_path / "p1/quiet/13.wav")) as f:
        assert (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (16000, 1, 2)
    [row] = rows(tmp_path)
    assert (row["file"], row["city"], row["expected"]) == ("p1/quiet/13.wav", "Lahore", "balance")
    assert web.get("/record/phrases").json()["done"] == ["p1/quiet/13"]


def test_recording_again_replaces_the_label(web, tmp_path):
    for city in ("Lahore", "Multan"):
        web.put("/record/take", params=TAKE | {"city": city}, content=b"voice")
    web.put("/record/take", params=TAKE | {"setting": "noisy"}, content=b"voice")
    assert [(r["setting"], r["city"]) for r in rows(tmp_path)] == [("noisy", "Lahore"), ("quiet", "Multan")]


@pytest.mark.parametrize("change", [{"speaker": "../x"}, {"speaker": "P 1"}, {"setting": "car"}, {"line": "../"},
                                    {"city": "=1+1"}, {"gender": ""}])
def test_bad_details_are_refused(web, tmp_path, change):
    assert web.put("/record/take", params=TAKE | change, content=b"voice").status_code == 422
    assert not list(tmp_path.iterdir())


def test_silence_and_unknown_phrases_are_refused(web, tmp_path):
    assert web.put("/record/take", params=TAKE, content=b"silence").status_code == 422
    assert web.put("/record/take", params=TAKE | {"line": "99"}, content=b"voice").status_code == 404
    assert not list(tmp_path.iterdir())


def test_the_test_scores_one_speaker(web):
    for change in ({}, {"line": "05"}, {"speaker": "p2"}):  # 05 is a "nahi", and these ears always hear "haan"
        web.put("/record/take", params=TAKE | change, content=b"voice")
    results = [json.loads(line) for line in web.post("/record/test?speaker=p1").text.splitlines()]
    assert [(r["expected"], r["got"], r["total"]) for r in results] == [("no", "yes", 2), ("balance", "balance", 2)]
    assert web.post("/record/test?speaker=p1").status_code == 200  # it can run again
    assert web.post("/record/test?speaker=p9").status_code == 404
