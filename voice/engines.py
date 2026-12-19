"""The AI barrier: redact, ask an engine, validate. An engine can only return a label."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .redactor import Redactor, normalize


class IntentResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    intent: Literal["balance", "transactions", "card_block", "unknown"]
    language: Literal["en", "ur", "roman_ur"]
    confidence: float = Field(ge=0, le=1)


UNKNOWN = IntentResult(intent="unknown", language="en", confidence=0.0)


class IntentEngine(Protocol):
    name: str

    def classify(self, redacted: str) -> Any:
        """Return {intent, language, confidence}. The result is untrusted until validated."""


# Speech to text often writes the last letter of کارڈ wrong. A card is only blocked after a PIN and a clear yes.
_CARD = r"\b(?:card|atm|debit)\b|\bکار[ڈدلت]\b|اے ٹی ایم"
_BLOCK = (r"\b(?:block|band|freeze|cancel|deactivate|lost|stolen|kho\w*|gum|ghum|chori)\b"
          r"|بلاک|\bبند\b|\bگم\b|\bکھو|چوری")
_UNBLOCK = r"\bun-?\s?block|\bactivate\b|\bkhol|ان بلاک|کھول"
_BALANCE = (r"\bbalance\b|\bbaqaya\b|how much money|\bkitn\w+ (?:pais|pes|raqam)|\b(?:pais\w*|pes\w*|raqam) kitn"
            r"|\bبیل\w{0,2}س\b|بقایا|کتن\w+ (?:پیس|رقم)|(?:پیس\w+|رقم) کتن|اکاؤنٹ.*پیس")
_TRANSACTIONS = (r"\btransactions?\b|\bstatement\b|\bhistory\b|\blen ?den\b|recent (?:payments|activity)"
                 r"|ٹرانز\w*کشن|لین دین|سٹیٹمنٹ|اسٹیٹمنٹ")
_ROMAN = set("""mera meri mere mujhe mujhay apna apni bata batao batayen batain bataen dein dain dijiye kar karo karna
karein karen krdo kardo hai hain kya kitna kitne kitni ka ki ke ko nahi nahin haan chahiye gaya gya dikhao dikhaen
pichli aakhri akhri paise raqam kho gum chori""".split())


class RulesEngine:
    """Keyword rules for English, Roman Urdu and Urdu script. Free and local."""
    name = "rules"

    def classify(self, redacted: str) -> dict:
        text = normalize(redacted)
        if re.search(r"[\u0600-\u06ff]", text):
            language = "ur"
        else:
            language = "roman_ur" if _ROMAN & set(re.findall(r"[a-z]+", text)) else "en"
        found = []
        if re.search(_CARD, text) and re.search(_BLOCK, text) and not re.search(_UNBLOCK, text):
            found.append("card_block")  # first, because it protects the customer
        hits = [(m.start(), name) for name, rule in (("balance", _BALANCE), ("transactions", _TRANSACTIONS))
                if (m := re.search(rule, text))]
        found += [name for _, name in sorted(hits)]
        if not found:
            return {"intent": "unknown", "language": language, "confidence": 0.0}
        return {"intent": found[0], "language": language, "confidence": 1.0 if len(found) == 1 else 0.7}


class EngineDisabled(Exception):
    pass


class ClaudeEngine:
    """Placeholder for the cloud engine. Makes no API call in this phase."""
    name = "claude"

    def __init__(self):
        if os.getenv("CLAUDE_ENGINE_ENABLED") != "1" or not os.getenv("ANTHROPIC_API_KEY"):
            raise EngineDisabled("needs CLAUDE_ENGINE_ENABLED=1 and ANTHROPIC_API_KEY")

    def classify(self, redacted: str) -> dict:
        raise NotImplementedError("the Claude engine is not built yet")


def make_engine() -> IntentEngine:
    return ClaudeEngine() if os.getenv("CLAUDE_ENGINE_ENABLED") == "1" else RulesEngine()


@dataclass(frozen=True)
class Understanding:
    result: IntentResult
    engine: str
    sent: str  # exactly what the engine saw
    problem: str = ""


class Barrier:
    def __init__(self, redactor: Redactor, engine: IntentEngine):
        self._redactor, self._engine = redactor, engine

    def understand(self, text: str) -> Understanding:
        try:
            sent = self._redactor.redact(text)
        except Exception:  # noqa: BLE001 - fail closed: no engine sees text that wasn't cleaned
            return Understanding(UNKNOWN, "none", "", "redaction_failed")
        engine, problem = self._engine.name, ""
        try:
            raw = self._engine.classify(sent)
        except Exception as e:  # noqa: BLE001 - rules are always on as the fallback
            raw = RulesEngine().classify(sent)
            engine, problem = "rules", f"{engine}_failed:{type(e).__name__}"
        try:
            return Understanding(IntentResult.model_validate(raw), engine, sent, problem)
        except ValidationError:
            return Understanding(UNKNOWN, engine, sent, "invalid_engine_reply")


_NO = re.compile(r"\b(?:no|nope|nah|nahi|nahin|nai|na|mat|don't|dont|stop|ruko|rehne|bye|goodbye|hafiz|bas|nothing"
                 r"|نہیں|نہ|نا|مت|رکو|رہنے|بس|حافظ|نو)\b")
_YES = set("yes yeah yep haan han haa ji jee confirm bilkul ہاں جی بالکل یس کنفرم".split())
_YES_FILLER = set("""please block band kar karo kardo do dein den it my the card mera meri sure
پلیز بلاک بند کر کرو دو دیں دیجیے میرا کارڈ کو""".split())


_GOODBYE = re.compile(r"\b(?:bye|goodbye|hafiz|bas|that's all|حافظ|بس)\b")
_URGENT = re.compile(r"\b(?:lost|stolen|stole|kho\w*|gum|ghum|chori)\b|\bگم\b|\bکھو|چوری")


def is_goodbye(text: str) -> bool:
    return bool(_GOODBYE.search(normalize(text)))


def is_urgent(text: str) -> bool:
    """A lost or stolen card, rather than a routine block."""
    return bool(_URGENT.search(normalize(text)))


def yes_or_no(text: str, strict: bool = True) -> Literal["yes", "no", "unclear"]:
    """Decided by code, never by an engine. A strict yes allows only filler around it."""
    text = normalize(text)
    if _NO.search(text):
        return "no"
    words = set(re.findall(r"[^\W_]+", text))
    return "yes" if words & _YES and (not strict or words <= _YES | _YES_FILLER) else "unclear"
