"""Which features are switched on. `python -m evals.run` writes features.json: a feature that misses its pass mark is off."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

FILE = Path(__file__).with_name("features.json")


@dataclass(frozen=True)
class Features:
    several_requests: bool = True
    memory: bool = True
    proactive: bool = True
    distress: bool = True
    voice_cues: bool = True
    accessibility: bool = True
    takeover: bool = True
    quality: bool = True
    analytics: bool = True
    savings: bool = True
    faq: bool = False  # common questions, answered only from the bank's approved answers
    ready: bool = False  # everything shown has passed, so the demo may be shown to a customer


def load_features() -> Features:
    return Features(**json.loads(FILE.read_text(encoding="utf8")))
