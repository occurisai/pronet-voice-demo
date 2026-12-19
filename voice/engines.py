"""The AI barrier: redact, ask an engine, validate. An engine can only return a label."""
from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass, replace
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .redactor import Redactor, normalize


class IntentResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    intent: Literal["balance", "transactions", "card_block", "replacement_card", "ticket_status", "unknown"]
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
            "gum|ghum|gumm?a|kho|khoya|khogaya|kho*|chori|chura*|cheen*|chheen*|gir|girgaya|ghayab|gayab|phans*"
            "|nahi mil|nahin mil|nai mil|rakh li*|le gaya|kha (?:liya|gaya|gai|gayi)|khaa (?:liya|gaya)",
            "گم|گمشدہ|کھو*|چوری|چرا*|چھین*|گر|غائب|پھنس*|نہیں مل|رکھ لی*|لے گیا|کھا (?:لیا|گیا|گئی)")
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
_WENT = _re("where|went|go|kahan|kidhar|nikal[aei]y?|nikl[aei]y?|nikal ga*|kis ne|kat ga*|kat[aei]", "کہاں|کدھر|نکال[ایے]|نکل[ایے]|نکل گ*|کس نے|کٹ گ*|کٹ[یے]")
# "Account se kya kata": money taken out of the account, without a word for money. "Where" alone isn't enough here.
_TAKEN = _re("kat[aei]|kat ga*|nikal[aei]y?|nikl[aei]y?|nikal ga*|deducted|taken out|came out|went out|gone out", "نکال[ایے]|نکل[ایے]|نکل گ*|کٹ گ*|کٹ[یے]")
# Things this agent doesn't do yet. They stop a guess made from loose words such as "money".
_ELSEWHERE = _re("loan|transfer|send|pay|bill|cheque|chequebook|rate|interest|fees?|insurance|deposit|limit|dollars?",
                 "qar[zs]*|bhej*|jama|muna[fa]*", "قرض*|بھیج*|جمع|بل|چیک بک|منافع*|لون")

_NEW_CARD = _re("new|replacement|replace|another|fresh", "naya|nayi|naye|doosra|dusra|dobara ban*|badal*",
                "نیا|نئی|نئے|دوسرا|دوبارہ بن*|بدل*")
# Questions about a new card, or about another kind of card.
NOT_NEW_CARD = _re("when|how long|how much|how many|cost|where|activat*|arrive*|credit|gold|design|for my|fees?|charges",
                    "kab|kitn*|kahan|abhi tak|nahi aaya|chalu|rang", "کب|کتن*|کہاں|ابھی تک|کریڈٹ|چالو|ایکٹیو*")
_TICKET = _re("tickets?|complaints?|requests?|shikayat|darkhwast|darkhast|ticket number", "ٹکٹ|شکایت|درخواست")
_STATUS = _re("status|update|progress|happened|happening|resolved|done yet|any news|where is|kahan|kya bana|kya hua|hua|hui|kab tak",
              "اسٹیٹس|سٹیٹس|کہاں|کیا بنا|کیا ہوا|ہوا|ہوئی|کب تک|اپ ڈیٹ")

# Questions about how something works, where "balance" or "statement" alone doesn't mean "read me mine".
_ABOUT = _re("minimum|fees?|charges|limit|app|website|online|visa|embassy|mobile|low|spend|how do i|how to",
             "kam se kam|zaroori|kaise|mohar", "کم از کم|چارجز|فیس|لمٹ|ایپ|موبائل|ویزا|کیسے")

_ROMAN = _re("mer[aei]|mujh*|mujhay|apn[aei]|bata*|bta*|btae?n|kar|kr|kar[oen]*|kard[oe]n?|krdo|krd[oe]|karwa*|dein?|dijiye|dain"
             "|hain?|hay|tha|thi|ky[aou]n?|kitn*|ka|ki|ke|ko|ne|se|mein|nahin?|haan|chahi*|gay[aei]|gai|gya|dikha*|pichl*"
             "|aakhri|akhri|paise|paisay|raqam|kho|gum|chori|len|zara|janab|bhai|foran|jaldi|aap|hua|hue|kaun|kab|kahan")


# Speech to text mixes up letters that sound alike, such as چھوری for چوری and بھیز for بھیج.
_SOUNDS = str.maketrans({"ھ": "", "ں": "ن", "ذ": "ز", "ض": "ز", "ظ": "ز", "ج": "ز", "ث": "س", "ص": "س", "ط": "ت",
                         "ٹ": "ت", "ڈ": "د", "ڑ": "ر", "ق": "ک", "ح": "ہ", "آ": "ا", "ئ": "ی", "ے": "ی", "ع": "ا"})
_SPOKEN = """چوری بھیج بھیجیں بھیجو چھین چھینا نہیں ٹھیک بلاک کارڈ بیلنس اکاؤنٹ ٹرانزیکشن ٹرانزیکشنز کھاتے کھاتا پیسے رقم چاہیے
دوبارہ نمائندے آہستہ ڈیبٹ سٹیٹمنٹ درخواست شکایت بالکل ضرور شکریہ حافظ گمشدہ غائب خرچ خرچہ بتائیں بٹوا پرس""".split()
_BY_SOUND = {word.translate(_SOUNDS): word for word in reversed(_SPOKEN)}


def by_sound(text: str) -> str:
    """The word that was probably said, for the words that matter here."""
    return re.sub(r"[\u0600-\u06ff]{3,}", lambda m: _BY_SOUND.get(m[0].translate(_SOUNDS), m[0]), text)


def language_of(text: str) -> Literal["en", "ur", "roman_ur"]:
    if re.search(r"[\u0600-\u06ff]", text):
        return "ur"
    return "roman_ur" if _ROMAN.search(normalize(text)) else "en"


def about(text: str) -> Literal["card", "money", ""]:
    """What a request that wasn't understood was roughly about."""
    text = fix_typos(normalize(text))
    if _CARD.search(text) and not _OTHER_CARD.search(text):
        return "card"
    return "money" if any(p.search(text) for p in (_MONEY, _ACCOUNT, _BALANCE, _TRANSACTIONS)) else ""


def fix_typos(text: str) -> str:
    text = by_sound(text)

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
        language = language_of(text)
        found = []
        card = (_CARD.search(text) or _WALLET.search(text)) and not _OTHER_CARD.search(text)
        if card and (_STOP.search(text) or _LOST.search(text)) and not REOPEN.search(text):
            found.append("card_block")  # first, because it protects the customer
        if not found and card and _NEW_CARD.search(text) and not NOT_NEW_CARD.search(text):
            found.append("card_block" if _LOST.search(text) else "replacement_card")  # a lost card is blocked first
        if not found and _TICKET.search(text) and _STATUS.search(text) and not _re("credit|loan|کریڈٹ").search(text):
            found.append("ticket_status")
        elsewhere = _ELSEWHERE.search(text)
        went = not elsewhere and (_MONEY.search(text) and _WENT.search(text) or _ACCOUNT.search(text) and _TAKEN.search(text))
        hits = [(m.start(), name) for name, m in (("balance", _BALANCE.search(text)),
                                                  ("transactions", _TRANSACTIONS.search(text) or went or None)) if m]
        found += [name for _, name in sorted(hits)]
        if not found and not elsewhere:
            how_much = _MONEY.search(text) and (_HOW_MUCH.search(text) or _ACCOUNT.search(text))
            # "Account mein kitna bacha hai": how much is left in the account, without a word for money.
            how_much = how_much or (_ACCOUNT.search(text) and _HOW_MUCH.search(text) and not _re("kitn[ie] (?:baar|dafa)").search(text))
            if how_much or _LEFT.search(text):  # a loose match, so a better engine may overrule it
                return {"intent": "balance", "language": language, "confidence": 0.65}
        if not found:
            return {"intent": "unknown", "language": language, "confidence": 0.0}
        if found[0] in ("balance", "transactions") and _ABOUT.search(text):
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
    also: tuple[str, ...] = ()  # more requests from the same sentence


_JOIN = re.compile(r"[,،;؛.؟?!۔]|\b(?:and then|and|also|then|plus|aur phir|aur|or|phir|saath mein|اور پھر|اور|پھر|ساتھ میں)\b")
# "Balance, no, my transactions": the caller changed their mind.
_INSTEAD = re.compile(r"^\W*(?:no|nahin?|sorry|actually|i mean|matlab|balke|rather|instead|wait|ruk\w*|oh|نہیں|بلکہ|مطلب|سوری|رک\w*)\b")
_NOT_THIS = re.compile(r"\b(?:don't|dont|do not|mat|not|no need|rehne dein|nahin? (?:kar\w*|chahiy?e|batao)|مت|رہنے دیں|نہیں (?:کر\w*|چاہیے))\b")
MOST_CLAUSES = 6


class Barrier:
    def __init__(self, redactor: Redactor, engine: IntentEngine, several: bool = True):
        self._redactor, self._engine, self._several = redactor, engine, several

    def mask(self, text: str) -> str:
        """For screens and logs."""
        try:
            return self._redactor.redact(text)
        except Exception:  # noqa: BLE001 - never show what couldn't be cleaned
            return "[hidden]"

    def understand_any(self, readings: list[str]) -> Understanding:
        """Take the most likely transcript that makes sense. Each one is redacted first, like typed text."""
        understood = [self.understand(text) for text in readings or [""]]
        return next((u for u in understood if u.result.intent != "unknown"), understood[0])

    def understand(self, text: str) -> Understanding:
        whole = self._understand(text)
        wanted = self._requests(whole.sent) if self._several and whole.sent else None
        if not wanted:
            return whole
        result = whole.result.model_copy(update={"intent": wanted[0], "confidence": max(0.7, whole.result.confidence)})
        return replace(whole, result=result, also=tuple(wanted[1:]))

    def _requests(self, sent: str) -> list[str] | None:
        """Every request in one sentence, or None if the sentence is best understood as a whole."""
        clauses = [c.strip() for c in _JOIN.split(sent) if c.strip()]
        if not 1 < len(clauses) <= MOST_CLAUSES:
            return None
        wanted: list[str] = []
        changed = instead = card = False
        for clause in clauses:
            instead = instead or bool(_INSTEAD.search(clause))
            plain = fix_typos(normalize(clause))
            if card and not _CARD.search(plain) and (_NEW_CARD.search(plain) or _STOP.search(plain)):
                clause += " card"  # "block my card and send a new one": the card carries over to the next part
            card = card or bool(_CARD.search(plain))
            got = self._classify(clause).result
            if got.intent == "unknown" or got.confidence < 0.7:
                continue
            if _NOT_THIS.search(clause):
                changed = True
                continue
            if instead and wanted:
                wanted, changed = [], True
            instead = False
            if got.intent not in wanted:
                wanted.append(got.intent)
        wanted.sort(key=lambda intent: intent != "card_block")  # first, because it protects the customer
        return wanted if len(wanted) > 1 or changed else None

    def _understand(self, text: str) -> Understanding:
        try:
            sent = self._redactor.redact(text)
        except Exception:  # noqa: BLE001 - fail closed: no engine sees text that wasn't cleaned
            return Understanding(UNKNOWN, "none", "", "redaction_failed")
        return self._classify(sent)

    def _classify(self, sent: str) -> Understanding:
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
ہاں ہا آ جی بالکل بلکل یس کنفرم ضرور ٹھیک اوکے اوکی""".split())
# The last words of each line are how speech to text often hears "please", "kar dein" and "theek hai".
_YES_FILLER = set("""please block band kar karo kardo do dein den it my the card mera meri go ahead now right away
jaldi foran hai abhi karein kijiye that's that is correct thanks shukriya sir absolutely you can i'll i ll police
quickly quick fast asap immediately hurry do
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
    answer = answers.pop() if len(answers) == 1 else "unclear"
    # One yes among several readings isn't enough: an unclear "nahi" can read as "Okay" in English.
    alone = len(readings) > 1 and [yes_or_no(text, strict) for text in readings].count("yes") == 1
    return "unclear" if answer == "yes" and alone else answer


# "Kar dein" alone is how many people say yes to "do you want to block it?".
_DO_IT = re.compile(r"\W*(?:(?:please|card|پلیز|کارڈ) )?(?:block |بلاک )?(?:kar ?d(?:ein|o|ijiye)|do it|go ahead|کر ?(?:دیں|دو|دیجیے|دیجئے))(?: (?:please|پلیز))?\W*")


def yes_or_no(text: str, strict: bool = True) -> Literal["yes", "no", "unclear"]:
    """Decided by code, never by an engine. A strict yes allows only filler around it."""
    text = by_sound(normalize(text))
    if _UNSURE.search(text):
        return "unclear"
    if _NO.search(text):
        return "no"
    if _DO_IT.fullmatch(text):
        return "yes"
    words = set(re.findall(r"[^\W_]+", text))
    return "yes" if words & _YES and (not strict or words <= _YES | _YES_FILLER) else "unclear"
