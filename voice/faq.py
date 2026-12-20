"""Common questions callers ask a bank: how to open an account, branch timings, charges and so on.

The agent only recognises which topic a question is about, from the masked text, by keyword rules. What it says back
comes only from voice/faq_answers.json, where each answer is written and approved by the bank. A topic without an
approved answer gets "I don't have approved information on that yet", never a guess: these answers are the bank's
rules, fees and rates, which change and differ from bank to bank.

Topics are tried in order, so a narrower one (limits) wins over a wider one (transfers). They are only tried when the
agent's own requests (balance, card block and the rest) found nothing, so they never take one of those over.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import re

from .engines import fix_typos
from .redactor import normalize
from .replies import Segment

ANSWERS = Path(__file__).with_name("faq_answers.json")


@dataclass(frozen=True)
class Topic:
    name: str
    label: tuple[str, str, str]  # en, ur, roman: how the agent names it when it has no answer
    pattern: object


def _re(*patterns: str) -> re.Pattern:
    """Whole words. A * right after a letter means any ending; elsewhere it is the usual regex *."""
    joined = "|".join(patterns)
    return re.compile(r"\b(?:" + re.sub(r"(?<=(?<!\\)[^\W\d_])\*", r"\\w*", joined) + r")\b")


def _t(name, en, ur, roman, *patterns):
    return Topic(name, (en, ur, roman), _re(*patterns))


TOPICS = [
    _t("fraud_call", "calls asking for your PIN or code", "پن یا کوڈ مانگنے والی کالز", "PIN ya code maangne wali calls",
       r"(?:call|called|phone|message|sms)\w*\W+(?:\w+\W+){0,8}(?:otp|pin|password|card number|code)"
       "|fraud call|scam call|calling from the bank",
       r"(?:phone|call|fon)\w*\W+(?:\w+\W+){0,6}(?:pin|otp|code|password)\W+(?:\w+\W+){0,2}maang*|fraud call",
       r"فون\W+(?:\S+\W+){0,6}(?:پن|او ٹی پی|کوڈ)\W+(?:\S+\W+){0,2}مانگ*|فراڈ کال",
       # The redactor turns a PIN, password or code and what follows into [PIN]: after a call, it's this question.
       r"(?:call\w*|phone\w*|fon|sms|message|فون|کال)\W+(?:\S+\W+){0,6}\[pin(?=\])"),
    _t("documents", "documents for a new account", "نئے اکاؤنٹ کے کاغذات", "naye account ke kaghzat",
       r"documents?\W+(?:\w+\W+){0,4}(?:account|open*)|(?:account|open*)\W+(?:\w+\W+){0,4}documents?|what do i need to open",
       r"kag[h]?zat|kaa?g[h]?az|documents? chahiy*",
       r"(?:documents?|kag[h]?zat|cnic|id card)\W+(?:\w+\W+){0,6}(?:lag\w*|chahiy\w*|need\w*|required|zaroor\w*)"
       r"|(?:need|chahiy\w*)\W+(?:\w+\W+){0,3}(?:cnic|id card|documents?)",
       "کاغذات|دستاویزات"),
    _t("account_opening", "opening an account", "اکاؤنٹ کھولنا", "account kholna",
       r"open\w*\W+(?:\w+\W+){0,3}account|new account|account open*",
       r"account\W+(?:\w+\W+){0,2}(?:khul*|khol*|open*)|kh?aa?ta\W+(?:\w+\W+){0,3}(?:khul*|khol*)|naya account",
       r"اکاؤنٹ\W+(?:\S+\W+){0,2}(?:کھل*|کھول*)|کھاتہ\W+(?:\S+\W+){0,2}کھول*|نیا اکاؤنٹ"),
    _t("cheque_book", "cheque books", "چیک بک", "cheque book",
       r"cheque ?books?|check ?books?|chequebook", "چیک بک"),
    _t("branch_timings", "branch timings", "برانچ کے اوقات", "branch ke auqaat",
       r"(?:branch|bank)\W+(?:\w+\W+){0,3}(?:timings?|hours|open|close|khul*|band hot*)|banking hours"
       r"|what time\W+(?:\w+\W+){0,4}(?:open|close)|(?:open|closed?) on (?:saturday|sunday|friday)|kitne baje|timing",
       r"(?:برانچ|بینک)\W+(?:\S+\W+){0,2}(?:کب|کتنے بجے)|اوقات|ٹائمنگ"),
    _t("locations", "branch and ATM locations", "برانچ اور اے ٹی ایم کی جگہ", "branch aur ATM ki jagah",
       r"(?:nearest|closest|near me|qareeb|nearby)\W+(?:\w+\W+){0,4}(?:branch|atm)|(?:branch|atm)\W+(?:\w+\W+){0,3}(?:kahan|where|near|qareeb)"
       r"|where is (?:the |your )?(?:nearest )?(?:branch|atm)",
       r"قریب\w*\W+(?:\S+\W+){0,3}(?:اے ٹی ایم|برانچ)|(?:اے ٹی ایم|برانچ)\W+(?:\S+\W+){0,2}کہاں"),
    _t("password_reset", "app and online banking passwords", "ایپ اور آن لائن بینکنگ کا پاس ورڈ",
       "app aur online banking ka password",
       r"(?:forgot|reset|bhool*|change)\W+(?:\w+\W+){0,4}password|password\W+(?:\w+\W+){0,3}(?:bhool*|reset|forgot)|locked out of",
       "پاس ورڈ\\W+(?:\\S+\\W+){0,2}بھول*|پاس ورڈ",
       r"(?:app|online|internet|net|mobile|banking|ایپ|آن لائن|انٹرنیٹ)\W+(?:\S+\W+){0,3}\[pin(?=\])"),
    _t("internet_banking", "internet banking and the app", "انٹرنیٹ بینکنگ اور ایپ", "internet banking aur app",
       r"internet banking|online banking|net banking|mobile banking|mobile app|banking app|(?:app|application)\W+(?:\w+\W+){0,3}(?:download|install)"
       r"|(?:sign ?up|register)\W+(?:\w+\W+){0,3}(?:online|internet|app)",
       "انٹرنیٹ بینکنگ|آن لائن بینکنگ|موبائل ایپ|موبائل بینکنگ"),
    _t("card_unblock", "unblocking a card", "کارڈ دوبارہ چالو کرنا", "card dobara chalu karna",
       r"unblock|un-block|(?:card|it)\W+(?:\w+\W+){0,3}(?:working again|dobara chalu|khol (?:dein|do|den))"
       r"|blocked card\W+(?:\w+\W+){0,3}(?:working|again)|activate my card again",
       r"ان بلاک|کارڈ\W+(?:\S+\W+){0,2}دوبارہ"),
    _t("card_activation", "activating a new card", "نیا کارڈ ایکٹیویٹ کرنا", "naya card activate karna",
       r"activat\w*\W+(?:\w+\W+){0,3}card|card\W+(?:\w+\W+){0,3}activat*|(?:new card|card arrived)\W+(?:\w+\W+){0,6}(?:use|using|start)",
       "ایکٹیویٹ|ایکٹیو"),
    _t("card_pin", "card PINs", "کارڈ کا پن", "card ka PIN",
       r"(?:change|set|reset|forgot|forget|bhool*|badal*|new)\W+(?:\w+\W+){0,4}pin|pin\W+(?:\w+\W+){0,2}(?:change|badal*|bhool*|forgot)"
       r"|atm pin|card ka pin\W+(?:\w+\W+){0,2}bhool*",
       r"پن\W+(?:\S+\W+){0,2}(?:بدل*|تبدیل|بھول*)",
       r"(?:atm|card|debit|اے ٹی ایم|کارڈ)\W+(?:\S+\W+){0,3}\[pin(?=\])"),
    _t("international_use", "using your card abroad", "بیرون ملک کارڈ کا استعمال", "bairoon mulk card ka istemal",
       r"abroad|international\w*|outside pakistan|foreign|overseas|bahar mulk|bairoon|bahir mulk",
       r"(?:dubai|saudi\w*|uae|london|england|uk|usa|america|canada|europe|malaysia|turkey|qatar|umrah|hajj|travel\w*)"
       r"\W+(?:\w+\W+){0,5}(?:card|chal\w*|use|work\w*)|card\W+(?:\w+\W+){0,5}(?:dubai|saudi\w*|uae|london|umrah|hajj)",
       "بیرون ملک|انٹرنیشنل|باہر ملک"),
    _t("limits", "limits", "حد", "had",
       r"limits?|how much can i (?:transfer|withdraw|send|spend)|kitna nikal sakt*", r"لمٹ|حد کتنی|نکالنے کی حد"),
    _t("charges", "charges and fees", "چارجز اور فیس", "charges aur fees",
       r"charges?|fees?|annual fee|service charge|do you charge|kitne paise lagt*|kitna lagta",
       "چارجز|فیس|کٹوتی کتنی"),
    _t("profit_rates", "profit and interest rates", "منافع کی شرح", "munafe ki sharah",
       r"profit rate|interest rate|rate of return|savings rate|munafa|munafe|profit\W+(?:\w+\W+){0,3}savings|interest\W+(?:\w+\W+){0,2}(?:give|pay)"
       r"|how much profit|profit do you",
       "منافع|شرح سود|شرح منافع"),
    _t("loans", "loans and financing", "قرض اور فنانسنگ", "qarz aur financing",
       r"loans?|qarz\w*|qars\w*|financing|finance\W+(?:\w+\W+){0,2}(?:car|home|house)|(?:car|home|house) finance",
       "قرض|لون|فنانسنگ"),
    _t("transfers", "sending money", "رقم بھیجنا", "raqam bhejna",
       r"transfer\w*\W+(?:\w+\W+){0,3}money|money transfer|send money|raast|ibft|(?:paise|paisay|raqam)\W+(?:\w+\W+){0,4}bhej*"
       r"|how (?:do|can) i (?:send|transfer)",
       r"(?:پیسے|رقم)\W+(?:\S+\W+){0,3}بھیج*|راست"),
    _t("bills", "paying bills", "بل کی ادائیگی", "bill ki adaigi",
       r"bills?|bijli|electricity|top ?up|mobile load",
       r"بل\b|بجلی"),
    _t("update_details", "changing your phone number or address", "فون نمبر یا پتہ تبدیل کرنا",
       "phone number ya pata tabdeel karna",
       r"(?:change|update|badal*|tabdeel)\W+(?:\w+\W+){0,5}(?:number|mobile|address|email|phone)"
       r"|(?:number|mobile|address|email)\W+(?:\w+\W+){0,3}(?:change|update|badal*|tabdeel)",
       r"(?:نمبر|پتہ|پتا|ای میل)\W+(?:\S+\W+){0,2}(?:تبدیل|بدل*)"),
    _t("account_closure", "closing an account", "اکاؤنٹ بند کرنا", "account band karna",
       r"close\w*\W+(?:\w+\W+){0,3}account|(?:account|kh?aa?ta)\W+(?:\w+\W+){0,2}(?:band|close)",
       r"اکاؤنٹ\W+(?:\S+\W+){0,2}بند"),
    _t("dormant", "dormant accounts", "غیر فعال اکاؤنٹ", "ghair faal account",
       r"dormant|inactive|reactivat*|account\W+(?:\w+\W+){0,3}(?:frozen|freeze)",
       "غیر فعال"),
    _t("complaints", "making a complaint", "شکایت درج کرنا", "shikayat darj karna",
       r"(?:file|lodge|register|make|raise)\W+(?:\w+\W+){0,2}complaint|complaint\W+(?:\w+\W+){0,2}(?:kaise|darj|kese)"
       r"|shikayat\W+(?:\w+\W+){0,2}(?:kaise|darj|kese)",
       r"شکایت\W+(?:\S+\W+){0,2}(?:کیسے|درج)"),
    _t("helpline", "the helpline", "ہیلپ لائن", "helpline",
       r"helpline|help line|customer (?:service|care|support)\W+(?:\w+\W+){0,2}number|call cent(?:re|er)|contact number"
       r"|contact the bank|bank ka number",
       "ہیلپ لائن|کال سینٹر"),
    _t("zakat", "zakat deduction", "زکوٰۃ کی کٹوتی", "zakat ki katauti",
       r"zak[aā]+t|cz-?50", "زکوٰۃ|زکوۃ|زکات"),
]
BY_NAME = {t.name: t for t in TOPICS}


def topic(text: str) -> Topic | None:
    """The common question this masked text asks about, if any."""
    text = fix_typos(normalize(text))
    return next((t for t in TOPICS if t.pattern.search(text)), None)


@cache
def answers() -> dict[str, dict]:
    """Only approved answers: each needs the bank's wording in English, Urdu and Roman Urdu, and who approved it."""
    data = json.loads(ANSWERS.read_text(encoding="utf8"))
    approved = {}
    for name, entry in data.items():
        if name not in BY_NAME:
            raise ValueError(f"faq_answers.json: {name} is not a topic")
        if entry.get("status") != "approved":
            continue
        missing = [k for k in ("en", "ur", "roman", "approved_by", "approved_on") if not str(entry.get(k, "")).strip()]
        if missing:
            raise ValueError(f"faq_answers.json: {name} is approved but has no {', '.join(missing)}")
        approved[name] = entry
    return approved


def answer(name: str, language: str) -> list[Segment] | None:
    """The bank's approved answer in the caller's language, or None if there isn't one."""
    entry = answers().get(name)
    if entry is None:
        return None
    return [Segment("en", entry["en"])] if language == "en" else [Segment("ur", entry["ur"], roman=entry["roman"])]


def label(name: str, language: str) -> Segment:
    en, ur, roman = BY_NAME[name].label
    return Segment("en", en) if language == "en" else Segment("ur", ur, roman=roman)
