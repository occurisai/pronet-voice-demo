"""The AI barrier: redact, ask an engine, validate. An engine can only return a label."""
from __future__ import annotations

import difflib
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


def _re(*words: str) -> re.Pattern:
    """Whole words, separated by |. A trailing * matches any ending."""
    return re.compile(r"\b(?:" + "|".join(words).replace("*", r"\w*") + r")\b")


# Typos and half-heard words are matched to these first.
_KEYWORDS = ("balance", "transactions", "transaction", "statement", "block", "account", "stolen", "بیلنس", "ٹرانزیکشن",
             "ٹرانزیکشنز", "اکاؤنٹ", "بلاک")
_NOT_TYPOS = {"unblock", "lock", "black", "clock", "blocked", "blocks", "count", "discount"}

# Speech to text often writes the last letter of کارڈ wrong. A card is only blocked after a PIN and a clear yes.
_CARD = _re("cards?|atm|debit|کار[ڈدلت]|کارڈز|اے ٹی ایم")
_OTHER_CARD = _re("(?:id|identity|sim|shanakhti|shanakti|شناختی|سم) (?:card|کارڈ)")
_WALLET = _re("wallet|purse|batwa|batua|purs|پرس|بٹوا|بٹوہ")
_STOP = _re("block*|freeze|cancel*|deactivate|disable|stop|shut|suspend|band|bund|rok*", "بلاک|بند|روک*")
_LOST = _re("lost|los[et]|stole*|missing|misplaced|snatched|robbed|swallowed|stuck|taken|gone|dropped|find|someone has|left my",
            "gum|ghum|gumm?a|kho|khoya|khogaya|kho*|chori|churaya|cheen*|chheen*|gir|girgaya|ghayab|gayab|phans*"
            "|nahi mil|nahin mil|nai mil|rakh li*|le gaya",
            "گم|گمشدہ|کھو*|چوری|چرا*|چھین*|گر|غائب|پھنس*|نہیں مل|رکھ لی*|لے گیا")
REOPEN = _re("un-? ?block*|activate|khol*|new|naya|nayi|replacement", "ان بلاک|کھول*|نیا|نئی")

_BALANCE = _re("balan[cs]*|baqaya|bakaya|baqiya|funds", r"بیل\w{0,2}س|بقایا|بقیہ")
_MONEY = _re("money|cash|rupees|amount|pais*|paes*|pes[ae]y?|raqam|rakam|raqm", "پیس*|رقم|روپے")
_ACCOUNT = _re("account*|acc|khat*|khaat*", "اکاؤنٹ*|اکاونٹ*|کھات*")
_HOW_MUCH = _re("how much|how many|left|remaining|kitn*|bach*|pare|paray|parre|maujood", "کتن*|بچ*|باقی|پڑ[ےی]|موجود")
_LEFT = _re("how much (?:do )?i have*|how much i(?:'ve| have)|how much is (?:left|there|in)|what's in my|what is in my")
_TRANSACTIONS = _re("transactions?|statements?|history|activity|withdrawals?|withdrew|withdrawn|deducted|spen[dt]|spending"
                    "|expenses?|(?:recent|last|latest|which|past) (?:few |two |three )?payments?|charge i",
                    "le[ni]n? ?de[ni]n?|lain ?dain|len ?dain|khar[cx]h*|kharach*",
                    r"ٹرانز\w*کشن*|لین دین|ا?سٹیٹمنٹ|ادائیگی*|خرچ*")
_WENT = _re("where|went|go|kahan|kidhar|nikal[aei]y?|nikl[aei]y?|nikal ga*|kis ne|kat ga*|kat[ei]", "کہاں|کدھر|نکال[ایے]|نکل[ایے]|نکل گ*|کس نے|کٹ گ*|کٹ[یے]")
# Things this agent doesn't do yet. They stop a guess made from loose words such as "money".
_ELSEWHERE = _re("loan|transfer|send|pay|bill|cheque|chequebook|rate|interest|fees?|insurance|deposit|limit|dollars?",
                 "qar[zs]*|bhej*|jama|muna[fa]*", "قرض*|بھیج*|جمع|بل|چیک بک|منافع*|لون")

# Questions about how something works, where "balance" or "statement" alone doesn't mean "read me mine".
_ABOUT = _re("minimum|fees?|charges|limit|app|website|online|visa|embassy|mobile|low|spend|how do i|how to",
             "kam se kam|zaroori|kaise|mohar", "کم از کم|چارجز|فیس|لمٹ|ایپ|موبائل|ویزا|کیسے")

_ROMAN = _re("mer[aei]|mujh*|mujhay|apn[aei]|bata*|bta*|btae?n|kar|kr|kar[oen]*|kard[oe]n?|krdo|krd[oe]|karwa*|dein?|dijiye|dain"
             "|hain?|hay|tha|thi|ky[aou]n?|kitn*|ka|ki|ke|ko|ne|se|mein|nahin?|haan|chahi*|gay[aei]|gai|gya|dikha*|pichl*"
             "|aakhri|akhri|paise|paisay|raqam|kho|gum|chori|len|zara|janab|bhai|foran|jaldi|aap|hua|hue|kaun|kab|kahan")


def fix_typos(text: str) -> str:
    def fix(match: re.Match) -> str:
        word = match[0]
        if len(word) < 4 or word in _KEYWORDS or word in _NOT_TYPOS:
            return word
        return next(iter(difflib.get_close_matches(word, _KEYWORDS, 1, 0.8)), word)
    return re.sub(r"\w+", fix, text)


class RulesEngine:
    """Keyword rules for English, Roman Urdu and Urdu script. Free and local."""
    name = "rules"

    def classify(self, redacted: str) -> dict:
        text = fix_typos(normalize(redacted))
        if re.search(r"[\u0600-\u06ff]", text):
            language = "ur"
        else:
            language = "roman_ur" if _ROMAN.search(text) else "en"
        found = []
        card = (_CARD.search(text) or _WALLET.search(text)) and not _OTHER_CARD.search(text)
        if card and (_STOP.search(text) or _LOST.search(text)) and not REOPEN.search(text):
            found.append("card_block")  # first, because it protects the customer
        elsewhere = _ELSEWHERE.search(text)
        went = not elsewhere and _MONEY.search(text) and _WENT.search(text)
        hits = [(m.start(), name) for name, m in (("balance", _BALANCE.search(text)),
                                                  ("transactions", _TRANSACTIONS.search(text) or went or None)) if m]
        found += [name for _, name in sorted(hits)]
        if not found and not elsewhere:
            how_much = _MONEY.search(text) and (_HOW_MUCH.search(text) or _ACCOUNT.search(text))
            if how_much or _LEFT.search(text):  # a loose match, so a better engine may overrule it
                return {"intent": "balance", "language": language, "confidence": 0.65}
        if not found:
            return {"intent": "unknown", "language": language, "confidence": 0.0}
        if found[0] != "card_block" and _ABOUT.search(text):
            return {"intent": found[0], "language": language, "confidence": 0.65}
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

    def understand_any(self, readings: list[str]) -> Understanding:
        """Take the most likely transcript that makes sense. Each one is redacted first, like typed text."""
        understood = [self.understand(text) for text in readings or [""]]
        return next((u for u in understood if u.result.intent != "unknown"), understood[0])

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


_UNSURE = _re("maybe|perhaps|not sure|don't know|dont know|no idea|shayad|pata nahin?|maloom nahin?|soch*",
              "شاید|پت[اہ] نہیں|معلوم نہیں|سوچ*")
_NO = _re("no|nope|nah|nahin?|nai|na|not|never|mat|don't|dont|stop|wait|leave|found|cancel (?:that|this|it)|ruk*|rehn*"
          "|chor*|chhor*|mil ga*|bye|goodbye|hafiz|bas|nothing",
          r"[نل]ا?[ہحئ]ی?[ہئ]?ی?[نںم]|اینہیں?|نہ ہی|نہ|نا|مت|رک*|رہنے|چھوڑ*|مل گ*|بس|حافظ|نو")
_YES = set("""yes yeah yep yup ah ok okay sure confirm confirmed haan han haa ji jee bilkul zaroor zarur theek thik
ہاں ہا آ جی بالکل یس کنفرم ضرور ٹھیک اوکے اوکی""".split())
# The last words of each line are how speech to text often hears "please", "kar dein" and "theek hai".
_YES_FILLER = set("""please block band kar karo kardo do dein den it my the card mera meri go ahead now right away
jaldi foran hai abhi karein kijiye that's that is correct thanks shukriya sir absolutely you can i'll i ll police
پلیز بلاک بند کر کرو دو دیں دیجیے کریں کیجیے میرا کارڈ کو جلدی فوراً فورا ہے ابھی شکریہ پلیس کا کے کرے کری""".split())


_GOODBYE = re.compile(r"\b(?:bye|goodbye|hafiz|bas|that's all|حافظ|بس)\b")
_URGENT = re.compile(r"\b(?:lost|stolen|stole|kho\w*|gum|ghum|chori)\b|\bگم\b|\bکھو|چوری")


def is_goodbye(text: str) -> bool:
    return bool(_GOODBYE.search(normalize(text)))


def is_urgent(text: str) -> bool:
    """A lost or stolen card, rather than a routine block."""
    return bool(_URGENT.search(normalize(text)))


def heard_yes_or_no(readings: list[str], strict: bool = True) -> Literal["yes", "no", "unclear"]:
    """Speech arrives as several possible transcripts. If they disagree, nobody guesses: the caller is asked again."""
    answers = {yes_or_no(text, strict) for text in readings} - {"unclear"}
    return answers.pop() if len(answers) == 1 else "unclear"


def yes_or_no(text: str, strict: bool = True) -> Literal["yes", "no", "unclear"]:
    """Decided by code, never by an engine. A strict yes allows only filler around it."""
    text = normalize(text)
    if _UNSURE.search(text):
        return "unclear"
    if _NO.search(text):
        return "no"
    words = set(re.findall(r"[^\W_]+", text))
    return "yes" if words & _YES and (not strict or words <= _YES | _YES_FILLER) else "unclear"
