"""Strips customer data before any intent engine sees the text.

Fails closed: every digit and every run of number words goes, whether or not it is
recognised, and `redact` raises if anything numeric or any customer name is left.

Names outside the bank's list are found by a list of common Pakistani names (lexicon.txt) and by how people say them
("mera naam ... hai", "main ... bol raha hoon", "... sahab", "Mr ..."). Places by a list of cities and areas and by
their shape ("...abad", "... town", "... colony") and what follows "my address is". All of it is word lists, so a rare
name said with no clue around it can still pass: keep the cloud engine off until a tested entity detector is added.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from functools import cache
from pathlib import Path

LEXICON = Path(__file__).with_name("lexicon.txt")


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


_SCALES = _words("hundred thousand lakh lakhs lac lacs lack million crore crores karor karod hazar hazaar hajar hajaar hzar"
                 " hzaar ہزار لاکھ کروڑ ملین")
_CURRENCY = _words("rs pkr rupee rupees rupay rupaye rupya روپے روپیہ روپیے روپیوں")
_NUMBERS = _SCALES | _words("""
zero two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety double triple
sifar teen char chaar panch paanch chhe chay saat aath ath das gyara gyarah barah baara chauda chaudah
pandra pandrah solah satra satrah athara atharah unnis unees ikkis bais tais chaubis pachis pachees
derh dedh dhai adhai paune paunay sarhe saarhe
tees chalis chalees pachas pachaas sattar assi nabbe
paanj panj aat chhey chhay chhe nao dus bis
ikkees ikis baees baais teyees teis tees chaubees chobees pachchees pacchees chhabbees chabees sattaees sataees athaees
atthaees untees ikattees ikatees battees batees taintees tentees chauntees chontees paintees pentees chhattees chatees
saintees sentees artees adtees untalees ikattalees iktalees bayalees byalees taintalees tentalees chawalees chuwalees
paintalees pentalees chhiyalees chiyalees saintalees sentalees artalees adtalees unchaas unchas ikyawan ikawan bawan
baawan tirpan trepan chawan chouwan pachpan chhappan chappan sattawan satawan athawan athaavan unsath ikasath iksath
basath baasath tirsath tresath chausath chonsath painsath pensath chhiyasath chiyasath sarsath arsath adsath unhattar
ikhattar ikahattar bahattar tihattar chauhattar pachhattar pichattar chhihattar satattar sathattar athattar unasi
unnasi ikyasi bayasi tirasi chaurasi pachasi chhiyasi sattasi athasi nawasi navasi nawway nabbay ikyanve ikanwe banve
baanwe tiranve chauranve pachanve chhiyanve sattanve athanve ninyanve ninanwe
صفر تین چار پانچ سات آٹھ دس گیارہ بارہ تیرہ چودہ پندرہ سولہ سترہ اٹھارہ انیس بیس اکیس بائیس تئیس
چوبیس پچیس چھبیس ستائیس اٹھائیس انتیس تیس اکتیس بتیس تینتیس چونتیس پینتیس چھتیس سینتیس اڑتیس
انتالیس چالیس اکتالیس بیالیس تینتالیس چوالیس پینتالیس چھیالیس سینتالیس اڑتالیس انچاس پچاس اکاون
باون ترپن چون پچپن چھپن ستاون اٹھاون انسٹھ ساٹھ اکسٹھ باسٹھ تریسٹھ چونسٹھ پینسٹھ چھیاسٹھ سڑسٹھ
اڑسٹھ انہتر ستر اکہتر تہتر چوہتر پچہتر چھہتر ستتر اٹھہتر اناسی اکیاسی بیاسی تراسی چوراسی پچاسی
چھیاسی ستاسی اٹھاسی نواسی نوے اکانوے بانوے ترانوے چورانوے پچانوے چھیانوے ستانوے اٹھانوے ننانوے
ڈیڑھ ڈھائی پونے ساڑھے
زیرو ون ٹو تھری فور فائیو سکس سیون ایٹ نائن
""")


def _spellings(word: str) -> set[str]:
    """Ways Roman Urdu writes the same number: chh or ch, double letters or single, ee or i, aa or a."""
    found = {word}
    for old, new in (("chh", "ch"), ("ee", "i"), ("aa", "a"), ("tt", "t"), ("dd", "d"), ("bb", "b"), ("pp", "p"),
                     ("kk", "k"), ("ss", "s"), ("hh", "h"), ("w", "v"), ("v", "w")):
        found |= {f.replace(old, new) for f in found}
    return found


# Long words only, so a short variant can't turn into an everyday word.
_NUMBERS |= {v for w in list(_NUMBERS) if w.isascii() and len(w) >= 6 for v in _spellings(w) if len(v) >= 5}


def _canon(word: str) -> str:
    """One spelling for the many ways Roman Urdu writes a number: long vowels short, double letters single."""
    word = word.replace("chh", "ch").replace("aa", "a").replace("ee", "i").replace("ii", "i").replace("oo", "u")
    word = re.sub(r"([bcdfghjklmnpqrstvwxyz])\1", r"\1", word).replace("w", "v")
    return word


# Long words only, so a short spelling can't be mistaken for an everyday word.
_BY_CANON = {_canon(w): w for w in sorted(_NUMBERS) if w.isascii() and len(w) >= 5}


def _respell(text: str) -> str:
    """Write a number word spelt an unusual way ("baaees", "bayaasi") as one the lists know."""
    return re.sub(r"\b[a-z]{5,}\b", lambda m: _BY_CANON.get(_canon(m[0]), m[0]) if m[0] not in _NUMBERS else m[0], text)


# Also everyday words ("kar do", "کر دو", "bara" = big), so they only count next to another number.
_AMBIGUOUS = _words("""
one a oh to too for and aur ek aik do no nau so sau sat che bara tera sola bees sawa saath chey
ایک دو نو سو چھ چھے بہتر اسی اور سوا
""")


def _any(words: Iterable[str]) -> str:
    return "(?:" + "|".join(sorted(map(re.escape, words), key=len, reverse=True)) + ")"


_MARK = r"\[(?!NAME|PLACE)[A-Z]+\]"  # placeholder for a number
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


@cache
def lexicon() -> dict[str, frozenset[str]]:
    found: dict[str, set[str]] = {}
    part = ""
    for line in LEXICON.read_text(encoding="utf8").splitlines():
        if line.startswith("["):
            part = line.strip("[]")
        elif line.strip() and not line.startswith("#"):
            found.setdefault(part, set()).update(normalize(line).split())
    return {k: frozenset(v) for k, v in found.items()}


# Words that are never part of a name or a place, so a pattern stops there.
_STOP = _words("""hai hain ho hoon hun tha thi the and aur or i is am here speaking calling bol baat kar rah raha rahi rahe
from card cards account balance ka ki ke ko se mein me mera meri mere my me please ji sir madam haan han nahi no yes
the a an to for of in on at it this that my your we you he she they kya mujhe main hum apna apni wahan send deliver
bhej bhejna bhejein bhej dein block naya new number no. house flat makan gali street road plot sector phase lost
ہے ہیں ہوں تھا تھی اور یا میں میرا میری میرے کا کی کے کو سے بول رہا رہی رہے بات کر جی کارڈ اکاؤنٹ بیلنس نیا""")
# After "my mother": the words that say what about her, not her name.
_NOT_NAMES = _words("""ka ki ke ko ne has have had is was needs wants lost asked said account card balance and aur also bhi
ne se""")
_HONORIFIC_AFTER = r"(?:sahab|sahib|saab|sahiba|baji|aapa|bhai jaan|صاحب|صاحبہ|باجی|آپا)"
_HONORIFIC_BEFORE = r"(?:mr|mrs|miss|ms|dr|janab|jinab|محترم|محترمہ|جناب)\.?"
_WORD = r"[^\W\d_][\w'-]*"
_INTRO = re.compile(rf"\b(?:my name is|name is|mera naam|naam hai mera|میرا نام|نام ہے میرا)\s+((?:{_WORD}\s*){{1,3}})")
_SPEAKING = re.compile(rf"(?:^|\b)(?:main|mai|mein|میں)\s+((?:{_WORD}\s+){{1,3}})(?=(?:bol|baat kar|بول|بات کر)\s+rah|(?:بول|بات کر)\s+رہ)")
_BEFORE = re.compile(rf"\b{_HONORIFIC_BEFORE}\s+((?:{_WORD}\s*){{1,2}})")
_AFTER = re.compile(rf"(?:^|\s)({_WORD})\s+{_HONORIFIC_AFTER}(?=\s|$|[,.?])")
_FAMILY = re.compile(rf"\b(?:my|mere|meri|mera)\s+(?:mother|father|wife|husband|son|daughter|brother|sister|ammi|abbu|amma|abba"
                     rf"|walida|walid|biwi|beti|beta|bhai|behen|behan|shohar)\s+({_WORD})")
# "This is Adeel Khokhar": a word just before a known name, after the caller says who they are, is a name too.
_INTRO_BEFORE_NAME = re.compile(rf"\b(?:this is|i am|i'm|it's|main|mera naam)\s+({_WORD})(?=\s+\[NAME\])")
_ADDRESS = re.compile(r"\b(?:my address is|my address|address is|address hai|mera address|mera pata|میرا پتہ|میرا ایڈریس|ایڈریس)"
                      r"\s+((?:\S+\s*){1,8})")
_PLACE_SHAPE = re.compile(rf"\b(?:{_WORD})?abad\b|\b({_WORD})[\s-]+(?:town|colony|nagar|road|bazar|bazaar|chowk|mohalla|scheme|society|cantt|cantonment|ٹاؤن|کالونی|روڈ|بازار|چوک|محلہ|سوسائٹی)\b"
                         r"|\S+\s?آباد")
_PLACE_WORDS = re.compile(r"\b(?:town|colony|nagar|road|bazar|bazaar|chowk|mohalla|scheme|society|cantt|cantonment|block [a-z])\b|ٹاؤن|کالونی|روڈ|بازار|چوک|محلہ")


def _names_in(match: re.Match, label: str) -> str:
    """Replace the captured words up to the first word that can't be part of a name."""
    words = match[1].split()
    kept = []
    for word in words:
        if word.strip(",.") in _STOP or word.startswith("["):
            break
        kept.append(word)
    if not kept:
        return match[0]
    start = match.start(1) - match.start(0)
    head, tail = match[0][:start], match[0][start:]
    return head + tail.replace(" ".join(kept), label, 1)


# Where a word from the name list means something else: ملک is the surname Malik, but also "country".
_NOT_A_NAME = re.compile(r"(?:بیرون|اندرون|باہر|بیرونی|دوسرے)\s+ملک|ملک\s+(?:سے باہر|میں|کے باہر)")


def _known(text: str) -> str:
    words = lexicon()
    names, places = words.get("names", frozenset()), words.get("places", frozenset())
    # Two-word places in Urdu are written apart ("اسلام آباد").
    text = re.sub(r"\S+", lambda m: "[PLACE]" if m[0].strip(",.?!،۔") in places else
                  "[NAME]" if m[0].strip(",.?!،۔'s").removesuffix("'s") in names else m[0], text)
    return text


def find_people_and_places(text: str) -> str:
    text = _INTRO.sub(lambda m: _names_in(m, "[NAME]"), text)
    text = _SPEAKING.sub(lambda m: _names_in(m, "[NAME]"), text)
    text = _BEFORE.sub(lambda m: _names_in(m, "[NAME]"), text)
    text = _AFTER.sub(lambda m: m[0] if m[1] in _STOP else m[0].replace(m[1], "[NAME]", 1), text)
    text = _FAMILY.sub(lambda m: m[0] if m[1].strip(",.") in _STOP | _NOT_NAMES else m[0][:m.start(1) - m.start(0)] + "[NAME]", text)
    # By shape first, so "Wah Cantt" goes as a whole before "cantt" alone is known.
    text = _PLACE_SHAPE.sub(lambda m: "[PLACE]" if not (m[1] and m[1] in _STOP) else m[0], text)
    text = _known(text)
    text = _INTRO_BEFORE_NAME.sub(lambda m: m[0] if m[1] in _STOP else m[0][:m.start(1) - m.start(0)] + "[NAME]", text)
    text = _ADDRESS.sub(lambda m: m[0][:m.start(1) - m.start(0)] + _address(m[1]), text)
    text = _PLACE_WORDS.sub("[PLACE]", text)
    return re.sub(r"\[(NAME|PLACE)\](?:[\s,-]+\[\1\])+", r"[\1]", text)


def _address(words: str) -> str:
    """Everything after "my address is" until a word about the request itself."""
    parts = words.split(" ")
    lead = 0
    while lead < len(parts) and parts[lead].strip(",.:") in _words("hai is ہے"):
        lead += 1
    if lead:
        return " ".join(parts[:lead] + [_address(" ".join(parts[lead:]))]) if parts[lead:] else words
    for i, word in enumerate(parts):
        if word.strip(",.") in _REQUEST:
            return " ".join(["[PLACE]", *parts[i:]])
    return "[PLACE]"


_REQUEST = _words("""card balance block bhej bhejna bhej dein send deliver please hai ہے aur and transactions statement
kardo kar karo dein چاہیے کارڈ بیلنس بھیج""")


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
        # Phrases such as بیرون ملک ("abroad") are set aside first, so a surname spelt the same isn't taken from them.
        kept: list[str] = []
        text = _NOT_A_NAME.sub(lambda m: kept.append(m[0]) or f" keptphrase{chr(97 + len(kept) - 1)} ", text)
        text = self._names.sub("[NAME]", text)
        text = _respell(text)
        text = _DIGITS.sub(_label, text)
        text = find_people_and_places(text)
        text = re.sub(rf"\S*[a-z]+({_MARK})", r"\1", text)  # letters glued to a number, such as an IBAN prefix
        text = _RUN.sub(_run_label, text)
        text = _SINGLE.sub("[NUMBER]", text)
        text = _SECRET.sub("[PIN]", text)
        if any(ch.isnumeric() for ch in text) or self._names.search(text):
            raise RedactionError("customer data left after redaction")
        return re.sub(r" ?keptphrase([a-z]) ?", lambda m: f" {kept[ord(m[1]) - 97]} ", text).strip().replace("  ", " ")
