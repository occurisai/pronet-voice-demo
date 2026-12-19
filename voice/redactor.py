"""Strips customer data before any intent engine sees the text.

Fails closed: every digit and every run of number words goes, whether or not it is
recognised, and `redact` raises if anything numeric or any customer name is left.

shortcut: names outside the bank's list, addresses and unusual Roman Urdu number spellings
are not detected, add a local entity detector before a cloud engine is switched on.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable


class RedactionError(Exception):
    """Message must never contain the text."""


# Arabic letter forms that speech-to-text and keyboards mix with the Urdu ones.
_LETTERS = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ه": "ہ", "ة": "ہ", "’": "'", "‘": "'"})


def normalize(text: str) -> str:
    """Lower case, ASCII digits, one spelling per Urdu letter, no diacritics or invisible characters."""
    text = unicodedata.normalize("NFKC", text).translate(_LETTERS)
    out = []
    for ch in text:
        kind = unicodedata.category(ch)
        if kind == "Nd":
            ch = str(unicodedata.digit(ch))
        elif kind in ("Mn", "Cf"):
            continue
        out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip().lower()


def _words(text: str) -> set[str]:
    return set(normalize(text).split())


_SCALES = _words("hundred thousand lakh lac lacs million crore hazar hazaar ہزار لاکھ کروڑ ملین")
_CURRENCY = _words("rs pkr rupee rupees rupay rupaye rupya روپے روپیہ روپیے روپیوں")
_NUMBERS = _SCALES | _words("""
zero two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety double triple
sifar teen char chaar panch paanch chhe chay saat aath ath das gyara gyarah barah baara chauda chaudah
pandra pandrah solah satra satrah athara atharah unnis unees ikkis bais tais chaubis pachis pachees
derh dedh dhai adhai paune paunay sarhe saarhe
tees chalis chalees pachas pachaas sattar assi nabbe
صفر تین چار پانچ سات آٹھ دس گیارہ بارہ تیرہ چودہ پندرہ سولہ سترہ اٹھارہ انیس بیس اکیس بائیس تئیس
چوبیس پچیس چھبیس ستائیس اٹھائیس انتیس تیس اکتیس بتیس تینتیس چونتیس پینتیس چھتیس سینتیس اڑتیس
انتالیس چالیس اکتالیس بیالیس تینتالیس چوالیس پینتالیس چھیالیس سینتالیس اڑتالیس انچاس پچاس اکاون
باون ترپن چون پچپن چھپن ستاون اٹھاون انسٹھ ساٹھ اکسٹھ باسٹھ تریسٹھ چونسٹھ پینسٹھ چھیاسٹھ سڑسٹھ
اڑسٹھ انہتر ستر اکہتر تہتر چوہتر پچہتر چھہتر ستتر اٹھہتر اناسی اکیاسی بیاسی تراسی چوراسی پچاسی
چھیاسی ستاسی اٹھاسی نواسی نوے اکانوے بانوے ترانوے چورانوے پچانوے چھیانوے ستانوے اٹھانوے ننانوے
ڈیڑھ ڈھائی پونے ساڑھے
زیرو ون ٹو تھری فور فائیو سکس سیون ایٹ نائن
""")
# Also everyday words ("kar do", "کر دو", "bara" = big), so they only count next to another number.
_AMBIGUOUS = _words("""
one a oh to too for and aur ek aik do no nau so sau sat che bara tera sola bees sawa saath chey
ایک دو نو سو چھ چھے بہتر اسی اور سوا
""")


def _any(words: Iterable[str]) -> str:
    return "(?:" + "|".join(sorted(map(re.escape, words), key=len, reverse=True)) + ")"


_MARK = r"\[(?!NAME)[A-Z]+\]"  # placeholder for a number
_DIGITS = re.compile(
    rf"(?P<cur>\b{_any(_CURRENCY)}\b\.?\s*)?(?P<num>\+?\d(?:[\d\s.,/()-]*\d)?)"
    rf"(?P<unit>\s*(?:k\b|\b{_any(_SCALES | _CURRENCY)}\b))*")
_RUN = re.compile(rf"(?:\b{_any(_NUMBERS | _AMBIGUOUS)}\b|{_MARK})"
                  rf"(?:[\s,.-]+(?:\b{_any(_NUMBERS | _AMBIGUOUS | _CURRENCY)}\b|{_MARK}))+")
_SINGLE = re.compile(rf"\b{_any(_NUMBERS)}\b")
_AMOUNT_WORD = re.compile(rf"\b{_any(_SCALES | _CURRENCY)}\b")
_SURE = re.compile(rf"\b{_any(_NUMBERS)}\b|{_MARK}")
# What follows "my PIN is" goes even if it isn't recognised as a number.
_SECRET = re.compile(r"\b(?:pin|password|passcode|otp|cvv|پن|پاس ورڈ|او ٹی پی)\b"
                     rf"(?:(?:\s+\S+){{0,2}}?\s+{_MARK}|(?:\s+\S+){{0,6}})")


def _label(match: re.Match) -> str:
    raw = match["num"]
    digits = re.sub(r"\D", "", raw)
    if match["cur"] or match["unit"] or re.fullmatch(r"\d{1,3}(,\d{2,3})+(\.\d+)?", raw):
        return "[AMOUNT]"
    if re.fullmatch(r"(?:0|92|0092)3\d{9}", digits):
        return "[PHONE]"
    if len(digits) == 13:
        return "[CNIC]"
    if len(digits) == 16:
        return "[CARD]"
    if len(digits) >= 8:
        return "[ACCOUNT]"
    return "[PIN]" if len(digits) == 4 else "[NUMBER]"


def _run_label(match: re.Match) -> str:
    run = match[0]
    if not _SURE.search(run) and len(run.split()) < 3:
        return run  # "do a", "so do": ordinary words
    marks = set(re.findall(_MARK, run))
    if _AMOUNT_WORD.search(run) or marks == {"[AMOUNT]"}:
        return "[AMOUNT]"
    return marks.pop() if len(marks) == 1 else "[NUMBER]"


class Redactor:
    def __init__(self, names: Iterable[str]):
        parts: set[str] = set()
        for name in map(normalize, names):
            parts |= {name.replace(" ", ""), *name.split()}
        if not parts:
            raise RedactionError("no customer names loaded")
        self._names = re.compile(rf"\b{_any(parts)}\b(?:\s+{_any(parts)}\b)*")

    def redact(self, text: str) -> str:
        text = normalize(text)
        text = self._names.sub("[NAME]", text)
        text = _DIGITS.sub(_label, text)
        text = re.sub(rf"\S*[a-z]+({_MARK})", r"\1", text)  # letters glued to a number, such as an IBAN prefix
        text = _RUN.sub(_run_label, text)
        text = _SINGLE.sub("[NUMBER]", text)
        text = _SECRET.sub("[PIN]", text)
        if any(ch.isnumeric() for ch in text) or self._names.search(text):
            raise RedactionError("customer data left after redaction")
        return text
