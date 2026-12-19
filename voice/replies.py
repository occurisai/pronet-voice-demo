"""Everything the agent can say, as segments tagged with a language so each goes to the right voice.

Urdu segments carry Urdu script for speech and the browser, plus Roman Urdu for screens that
can't show right-to-left text. Both versions of a line keep their {values} in the same order.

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
    "greeting": {
        "ur": "السلام علیکم، {bank} میں خوش آمدید۔ میں {agent} ہوں، آپ کی کیا مدد کر سکتی ہوں؟",
        "roman": "Assalam-o-Alaikum, {bank} mein khush aamdeed. Main {agent} hoon, aap ki kya madad kar sakti hoon?",
    },
    "filler": {
        "en": "One moment, let me check.",
        "ur": "ایک لمحہ، میں چیک کر رہی ہوں۔",
        "roman": "Ek lamha, main check kar rahi hoon.",
    },
    "ask_request": {
        "en": "Sure, what would you like?",
        "ur": "جی، بتائیے آپ کیا چاہتے ہیں؟",
        "roman": "Ji, bataiye aap kya chahte hain?",
    },
    "say_again": {
        "en": "Sorry, could you say that again?",
        "ur": "معاف کیجیے، دوبارہ بتائیے؟",
        "roman": "Maaf kijiye, dobara bataiye?",
    },
    "menu": {
        "en": "I can help with your balance, your recent transactions, or blocking your card. Tell me which one, "
              "or press {one} for balance, {two} for recent transactions, {three} to block your card.",
        "ur": "میں بیلنس، حالیہ ٹرانزیکشنز، یا کارڈ بلاک کرنے میں مدد کر سکتی ہوں۔ بول کر بتائیں، یا "
              "بیلنس کے لیے {one} دبائیں، ٹرانزیکشنز کے لیے {two}، اور کارڈ بلاک کرنے کے لیے {three}۔",
        "roman": "Main balance, haaliya transactions, ya card block karne mein madad kar sakti hoon. Bol kar batayein, ya "
                 "balance ke liye {one} dabayein, transactions ke liye {two}, aur card block karne ke liye {three}.",
    },
    "reassure": {
        "en": "Don't worry, I'm here to block your card right away.",
        "ur": "فکر نہ کریں، میں ابھی آپ کا کارڈ بلاک کر رہی ہوں۔",
        "roman": "Fikar na karein, main abhi aap ka card block kar rahi hoon.",
    },
    "ask_pin": {
        "en": "Please enter your four-digit PIN on the keypad. Don't say it out loud.",
        "ur": "براہ کرم اپنا پن کی پیڈ پر درج کریں۔ اسے بول کر نہ بتائیں۔",
        "roman": "Barah-e-karam apna PIN keypad par darj karein. Isay bol kar na batayein.",
    },
    "wrong_pin": {
        "en": "That PIN is not correct. Tries left: {tries}. Please try again on the keypad.",
        "ur": "یہ پن درست نہیں ہے۔ آپ {tries} بار اور کوشش کر سکتے ہیں۔ براہ کرم کی پیڈ پر دوبارہ درج کریں۔",
        "roman": "Yeh PIN durust nahi hai. Aap {tries} baar aur koshish kar sakte hain. Barah-e-karam keypad par dobara darj karein.",
    },
    "locked": {
        "en": "For your security, phone banking is now locked for this number after too many wrong PINs. "
              "Please visit your branch. Goodbye.",
        "ur": "بار بار غلط پن درج ہونے پر آپ کی حفاظت کے لیے اس نمبر پر فون بینکنگ بند کر دی گئی ہے۔ "
              "براہ کرم اپنی برانچ تشریف لے جائیں۔ خدا حافظ۔",
        "roman": "Baar baar ghalat PIN darj hone par aap ki hifazat ke liye is number par phone banking band kar di gayi hai. "
                 "Barah-e-karam apni branch tashreef le jayein. Khuda hafiz.",
    },
    "session_expired": {
        "en": "Your session has expired. Please enter your four-digit PIN on the keypad again.",
        "ur": "آپ کا سیشن ختم ہو گیا ہے۔ براہ کرم اپنا پن کی پیڈ پر دوبارہ درج کریں۔",
        "roman": "Aap ka session khatam ho gaya hai. Barah-e-karam apna PIN keypad par dobara darj karein.",
    },
    "keypad_not_needed": {
        "en": "You don't need the keypad right now. Please tell me what you would like.",
        "ur": "ابھی کی پیڈ کی ضرورت نہیں۔ براہ کرم بتائیں آپ کیا چاہتے ہیں۔",
        "roman": "Abhi keypad ki zaroorat nahi. Barah-e-karam batayein aap kya chahte hain.",
    },
    "balance": {
        "en": "Your balance is {amount}.",
        "ur": "آپ کا بیلنس {amount} ہے۔",
        "roman": "Aap ka balance {amount} hai.",
    },
    "transactions": {
        "en": "Your recent transactions: {rows}.",
        "ur": "آپ کی حالیہ ٹرانزیکشنز: {rows}۔",
        "roman": "Aap ki haaliya transactions: {rows}.",
    },
    "no_transactions": {
        "en": "You have no recent transactions.",
        "ur": "آپ کی کوئی حالیہ ٹرانزیکشن نہیں ہے۔",
        "roman": "Aap ki koi haaliya transaction nahi hai.",
    },
    "confirm_block": {
        "en": "Do you want to block your card ending {last4}, yes or no?",
        "ur": "کیا آپ کارڈ، جس کے آخر میں {last4} ہے، بلاک کرنا چاہتے ہیں، ہاں یا نہیں؟",
        "roman": "Kya aap card, jis ke aakhir mein {last4} hai, block karna chahte hain, haan ya nahi?",
    },
    "card_blocked": {
        "en": "Your card ending {last4} is blocked. Your reference is {reference}.",
        "ur": "آپ کا کارڈ، جس کے آخر میں {last4} ہے، بلاک ہو گیا ہے۔ حوالہ نمبر {reference} ہے۔",
        "roman": "Aap ka card, jis ke aakhir mein {last4} hai, block ho gaya hai. Hawala number {reference} hai.",
    },
    "not_blocked": {
        "en": "Okay, I have not blocked your card.",
        "ur": "ٹھیک ہے، میں نے آپ کا کارڈ بلاک نہیں کیا۔",
        "roman": "Theek hai, main ne aap ka card block nahi kiya.",
    },
    "replacement_card": {
        "en": "Your request for a new card is logged. Your ticket is {reference}.",
        "ur": "نئے کارڈ کی درخواست درج ہو گئی ہے۔ ٹکٹ نمبر {reference} ہے۔",
        "roman": "Naye card ki darkhwast darj ho gayi hai. Ticket number {reference} hai.",
    },
    "offer_transactions": {
        "en": "Would you like to hear your recent transactions too?",
        "ur": "کیا آپ آخری ٹرانزیکشنز بھی سننا چاہیں گے؟",
        "roman": "Kya aap aakhri transactions bhi sunna chahenge?",
    },
    "offer_balance": {
        "en": "Would you like to hear your balance too?",
        "ur": "کیا آپ اپنا بیلنس بھی سننا چاہیں گے؟",
        "roman": "Kya aap apna balance bhi sunna chahenge?",
    },
    "offer_replacement_card": {
        "en": "Would you like me to request a new card for you?",
        "ur": "کیا میں آپ کے لیے نئے کارڈ کی درخواست درج کر دوں؟",
        "roman": "Kya main aap ke liye naye card ki darkhwast darj kar doon?",
    },
    "anything_else": {
        "en": "Anything else I can help with?",
        "ur": "کیا میں کسی اور کام میں مدد کر سکتی ہوں؟",
        "roman": "Kya main kisi aur kaam mein madad kar sakti hoon?",
    },
    "goodbye": {
        "en": "Thank you for calling. Goodbye.",
        "ur": "کال کرنے کا شکریہ۔ خدا حافظ۔",
        "roman": "Call karne ka shukriya. Khuda hafiz.",
    },
    "handoff": {
        "en": "I'm sorry, I can't help with this. I'm transferring you to an agent.",
        "ur": "معذرت، میں اس میں مدد نہیں کر سکتی۔ میں آپ کو نمائندے سے ملا رہی ہوں۔",
        "roman": "Maazrat, main is mein madad nahi kar sakti. Main aap ko numainde se mila rahi hoon.",
    },
    "bank_down": {
        "en": "I'm sorry, I can't reach the bank's system right now. I'm transferring you to an agent.",
        "ur": "معذرت، اس وقت بینک کے سسٹم سے رابطہ نہیں ہو رہا۔ میں آپ کو نمائندے سے ملا رہی ہوں۔",
        "roman": "Maazrat, is waqt bank ke system se raabta nahi ho raha. Main aap ko numainde se mila rahi hoon.",
    },
    "block_not_confirmed": {
        "en": "I'm sorry, I could not confirm that your card is blocked. Please treat it as not blocked. "
              "I'm transferring you to an agent.",
        "ur": "معذرت، میں تصدیق نہیں کر سکی کہ آپ کا کارڈ بلاک ہوا ہے۔ اسے بلاک نہ سمجھیں۔ "
              "میں آپ کو نمائندے سے ملا رہی ہوں۔",
        "roman": "Maazrat, main tasdeeq nahi kar saki ke aap ka card block hua hai. Isay block na samjhein. "
                 "Main aap ko numainde se mila rahi hoon.",
    },
}


@dataclass(frozen=True)
class Segment:
    lang: str  # "en" or "ur"
    text: str
    roman: str = ""  # Urdu only: the same words in Roman letters
    own_line: bool = False  # shown on a line of its own


def join(parts: Iterable[Segment]) -> list[Segment]:
    """Merge neighbours in the same language and drop stray punctuation, so each segment can be spoken."""
    out: list[Segment] = []
    for part in parts:
        if out and out[-1].lang == part.lang:
            out[-1] = Segment(part.lang, _tidy(f"{out[-1].text} {part.text}"), _tidy(f"{out[-1].roman} {part.roman}"))
        elif any(ch.isalnum() for ch in part.text):
            out.append(Segment(part.lang, _tidy(part.text).lstrip("،۔؛ "), _tidy(part.roman).lstrip(".,; ")))
    return out


def plain(segments: list[Segment], roman: bool = False) -> str:
    def show(s: Segment) -> str:
        text = s.roman if roman and s.lang == "ur" else s.text
        return f"\n({text})" if s.own_line else f" {text}"
    return "".join(map(show, segments)).strip()


def _tidy(text: str) -> str:
    return re.sub(r"[،,]([.۔])", r"\1", re.sub(r"\s+([.,;:?!،۔؛؟])", r"\1", " ".join(text.split())))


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
        pieces = re.split(r"\{(\w+)\}", REPLIES[key][lang])
        roman = re.split(r"\{(\w+)\}", REPLIES[key]["roman"]) if lang == "ur" else [""] * len(pieces)
        parts: list[Segment] = []
        for i, (piece, roman_piece) in enumerate(zip(pieces, roman, strict=True)):
            value = values[piece] if i % 2 else [Segment(lang, piece, roman_piece)]
            parts += [Segment("en", value)] if isinstance(value, str) else value
        return join(parts)

    def greeting(self) -> list[Segment]:
        """One Urdu sentence, then an English line by itself, because the caller hasn't spoken yet."""
        return [*self.say("greeting", "ur", bank=self.bank_name, agent=self.agent_name),
                Segment("en", "You can also speak in English.", own_line=True)]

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
                out += [Segment("en", date), Segment("ur", t.description_ur, t.description_roman),
                        Segment("en", money),
                        Segment("ur", "جمع،", "jama,") if t.amount > 0 else Segment("ur", "خرچ،", "kharch,")]
        return out
