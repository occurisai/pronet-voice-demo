"""Everything the agent can say, as segments tagged with a language so each goes to the right voice.

Numbers are always English words, also inside Urdu replies, because most callers follow them
better. Code puts them in, never an engine.
"""
from __future__ import annotations

import calendar
import re
from collections.abc import Iterable
from dataclasses import dataclass

from bank.base import Transaction

# Urdu lines use feminine forms to match the default persona. A male persona needs them reworded.
REPLIES = {
    "greeting": {  # Urdu first, then English, because the caller hasn't spoken yet
        "ur": "السلام علیکم، {bank} میں خوش آمدید۔ میں {agent} ہوں، آپ کی کیا مدد کر سکتی ہوں؟ {english_too}",
    },
    "filler": {"en": "One moment, let me check.", "ur": "ایک لمحہ، میں چیک کر رہی ہوں۔"},
    "ask_request": {
        "en": "Sure, what would you like?",
        "ur": "جی، بتائیے آپ کیا چاہتے ہیں؟",
    },
    "say_again": {"en": "Sorry, could you say that again?", "ur": "معاف کیجیے، دوبارہ بتائیے؟"},
    "menu": {
        "en": "I can help with your balance, your recent transactions, or blocking your card. Tell me which one, "
              "or press {one} for balance, {two} for recent transactions, {three} to block your card.",
        "ur": "میں بیلنس، حالیہ ٹرانزیکشنز، یا کارڈ بلاک کرنے میں مدد کر سکتی ہوں۔ بول کر بتائیں، یا "
              "بیلنس کے لیے {one} دبائیں، ٹرانزیکشنز کے لیے {two}، اور کارڈ بلاک کرنے کے لیے {three}۔",
    },
    "reassure": {
        "en": "Don't worry, I'm here to block your card right away.",
        "ur": "فکر نہ کریں، میں ابھی آپ کا کارڈ بلاک کر رہی ہوں۔",
    },
    "ask_pin": {
        "en": "Please enter your four-digit PIN on the keypad. Don't say it out loud.",
        "ur": "براہ کرم اپنا پن کی پیڈ پر درج کریں۔ اسے بول کر نہ بتائیں۔",
    },
    "wrong_pin": {
        "en": "That PIN is not correct. Tries left: {tries}. Please try again on the keypad.",
        "ur": "یہ پن درست نہیں ہے۔ باقی کوششیں {tries}۔ براہ کرم کی پیڈ پر دوبارہ درج کریں۔",
    },
    "locked": {
        "en": "For your security, phone banking is now locked for this number after too many wrong PINs. "
              "Please visit your branch. Goodbye.",
        "ur": "بار بار غلط پن درج ہونے پر آپ کی حفاظت کے لیے اس نمبر پر فون بینکنگ بند کر دی گئی ہے۔ "
              "براہ کرم اپنی برانچ تشریف لے جائیں۔ خدا حافظ۔",
    },
    "session_expired": {
        "en": "Your session has expired. Please enter your four-digit PIN on the keypad again.",
        "ur": "آپ کا سیشن ختم ہو گیا ہے۔ براہ کرم اپنا پن کی پیڈ پر دوبارہ درج کریں۔",
    },
    "keypad_not_needed": {
        "en": "You don't need the keypad right now. Please tell me what you would like.",
        "ur": "ابھی کی پیڈ کی ضرورت نہیں۔ براہ کرم بتائیں آپ کیا چاہتے ہیں۔",
    },
    "balance": {"en": "Your balance is {amount}.", "ur": "آپ کا بیلنس {amount} ہے۔"},
    "transactions": {"en": "Your recent transactions: {rows}.", "ur": "آپ کی حالیہ ٹرانزیکشنز: {rows}۔"},
    "no_transactions": {"en": "You have no recent transactions.", "ur": "آپ کی کوئی حالیہ ٹرانزیکشن نہیں ہے۔"},
    "confirm_block": {
        "en": "Do you want to block your card ending {last4}, yes or no?",
        "ur": "کیا آپ کارڈ، جس کے آخر میں {last4} ہے، بلاک کرنا چاہتے ہیں، ہاں یا نہیں؟",
    },
    "card_blocked": {
        "en": "Your card ending {last4} is blocked. Your reference is {reference}.",
        "ur": "آپ کا کارڈ، جس کے آخر میں {last4} ہے، بلاک ہو گیا ہے۔ حوالہ نمبر {reference} ہے۔",
    },
    "not_blocked": {"en": "Okay, I have not blocked your card.", "ur": "ٹھیک ہے، میں نے آپ کا کارڈ بلاک نہیں کیا۔"},
    "replacement_card": {
        "en": "Your request for a new card is logged. Your ticket is {reference}.",
        "ur": "نئے کارڈ کی درخواست درج ہو گئی ہے۔ ٹکٹ نمبر {reference} ہے۔",
    },
    "offer_transactions": {
        "en": "Would you like to hear your recent transactions too?",
        "ur": "کیا آپ آخری ٹرانزیکشنز بھی سننا چاہیں گے؟",
    },
    "offer_balance": {
        "en": "Would you like to hear your balance too?",
        "ur": "کیا آپ اپنا بیلنس بھی سننا چاہیں گے؟",
    },
    "offer_replacement_card": {
        "en": "Would you like me to request a new card for you?",
        "ur": "کیا میں آپ کے لیے نئے کارڈ کی درخواست درج کر دوں؟",
    },
    "anything_else": {"en": "Anything else I can help with?", "ur": "کیا میں کسی اور کام میں مدد کر سکتی ہوں؟"},
    "goodbye": {"en": "Thank you for calling. Goodbye.", "ur": "کال کرنے کا شکریہ۔ خدا حافظ۔"},
    "handoff": {
        "en": "I'm sorry, I can't help with this. I'm transferring you to an agent.",
        "ur": "معذرت، میں اس میں مدد نہیں کر سکتی۔ میں آپ کو نمائندے سے ملا رہی ہوں۔",
    },
    "bank_down": {
        "en": "I'm sorry, I can't reach the bank's system right now. I'm transferring you to an agent.",
        "ur": "معذرت، اس وقت بینک کے سسٹم سے رابطہ نہیں ہو رہا۔ میں آپ کو نمائندے سے ملا رہی ہوں۔",
    },
    "block_not_confirmed": {
        "en": "I'm sorry, I could not confirm that your card is blocked. Please treat it as not blocked. "
              "I'm transferring you to an agent.",
        "ur": "معذرت، میں تصدیق نہیں کر سکی کہ آپ کا کارڈ بلاک ہوا ہے۔ اسے بلاک نہ سمجھیں۔ "
              "میں آپ کو نمائندے سے ملا رہی ہوں۔",
    },
}


@dataclass(frozen=True)
class Segment:
    lang: str  # "en" or "ur"
    text: str


def join(parts: Iterable[Segment]) -> list[Segment]:
    """Merge neighbours in the same language and drop stray punctuation, so each segment can be spoken."""
    out: list[Segment] = []
    for part in parts:
        if out and out[-1].lang == part.lang:
            out[-1] = Segment(part.lang, _tidy(f"{out[-1].text} {part.text}"))
        elif any(ch.isalnum() for ch in part.text):
            out.append(Segment(part.lang, _tidy(part.text).lstrip("،۔؛ ")))
    return out


def plain(segments: list[Segment]) -> str:
    return " ".join(s.text for s in segments)


def _tidy(text: str) -> str:
    return re.sub(r"\s+([.,;:?!،۔؛؟])", r"\1", " ".join(text.split()))


# ---- numbers

_ONES = """zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
seventeen eighteen nineteen""".split()
_TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()
SCALES = {
    "lakh": ((10**7, "crore"), (10**5, "lakh"), (1000, "thousand"), (100, "hundred")),
    "international": ((10**9, "billion"), (10**6, "million"), (1000, "thousand"), (100, "hundred")),
}


def number_words(n: int, style: str = "lakh") -> str:
    if n < 0:
        return f"minus {number_words(-n, style)}"
    for size, name in SCALES[style]:
        if n >= size:
            head, rest = divmod(n, size)
            words = f"{number_words(head, style)} {name}"
            return f"{words} {number_words(rest, style)}" if rest else words
    if n < 20:
        return _ONES[n]
    return _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")


def spell(code: str) -> str:
    """Read a code one character at a time: "4521" -> "four five two one"."""
    return " ".join(_ONES[int(ch)] if ch in "0123456789" else ch for ch in code if ch.isalnum())


@dataclass(frozen=True)
class Speaker:
    bank_name: str = "Demo Bank"
    agent_name: str = "Ayesha"
    number_style: str = "lakh"

    def __post_init__(self):
        if self.number_style not in SCALES:
            raise ValueError(f"number style must be one of {', '.join(SCALES)}")

    def say(self, key: str, language: str, **values: str | list[Segment]) -> list[Segment]:
        """Values are English unless they are already segments. Roman Urdu callers hear Urdu."""
        lang = "en" if language == "en" else "ur"
        parts: list[Segment] = []
        for i, piece in enumerate(re.split(r"\{(\w+)\}", REPLIES[key][lang])):
            value = values[piece] if i % 2 else [Segment(lang, piece)]
            parts += [Segment("en", value)] if isinstance(value, str) else value
        return join(parts)

    def greeting(self) -> list[Segment]:
        return self.say("greeting", "ur", bank=self.bank_name, agent=self.agent_name,
                        english_too="You can speak in English or Urdu.")

    def money(self, rupees: int) -> str:
        return f"{number_words(rupees, self.number_style)} rupee{'' if abs(rupees) == 1 else 's'}"

    def transactions(self, rows: list[Transaction], language: str) -> list[Segment]:
        out: list[Segment] = []
        for i, t in enumerate(rows):
            _, month, day = map(int, t.date.split("-"))
            date = f"{number_words(day)} {calendar.month_name[month]}"
            money = self.money(abs(t.amount))
            if language == "en":
                end = "" if i == len(rows) - 1 else ";"
                out.append(Segment("en", f"{date}, {t.description}, {money} {'in' if t.amount > 0 else 'out'}{end}"))
            else:
                out += [Segment("en", date), Segment("ur", t.description_ur), Segment("en", money),
                        Segment("ur", "جمع" if t.amount > 0 else "خرچ")]
        return out
