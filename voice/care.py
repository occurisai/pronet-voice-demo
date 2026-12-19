"""Notices upset callers and callers who need things slower, repeated, or a person. Plain word lists, no model.

The sound check is a rough guess (a heuristic, not emotion recognition). It only makes the agent hand over sooner.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

import numpy as np

from .engines import _re
from .redactor import normalize

_DISTRESS = _re(
    "help me|please help|emergency|panick*|scared|terrified|desperate|crying|worried sick|freaking out|so upset"
    "|in tears|hospital|accident|ambulance|threaten*|kidnap*|everything is gone|all my money|lost everything|i(?:'m| am) begging"
    "|can't breathe|ruined|scammed|furious|fed up|sick of this",
    "madad kar*|meri madad|bach[ao]*o|pareshan*|ghabra*|dar lag*|dar rah*|ro rah[aie]|rona|aspatal|haspatal|hadsa"
    "|barbaad*|barbad*|lut ga\\w*|tabah|khuda ke liye|khuda ka wasta|allah ke wast[ae]y?|sab kuch chala|sare paise|saare paise|dhamk*"
    "|fraud ho gaya|tang aa",
    "مدد کر*|میری مدد|بچاؤ|پریشان*|گھبرا*|ڈر لگ*|ڈر رہ*|رو رہ[اےی]|ہسپتال|اسپتال|حادثہ|برباد*|لٹ گی*|تباہ|خدا کے لیے|خدا کا واسطہ"
    "|اللہ کے واسطے|سارے پیسے|دھمک*|فراڈ ہو گیا|تنگ آ")
# "Can you help me with my balance" is a polite opening, and "don't worry" is the opposite of distress.
_CALM = _re("(?:can|could|would) you (?:please )?help me|please help me (?:with|check|find)|not worried|no emergency|"
            "help me (?:with|check|understand|find)", "madad kar (?:dein|sakt*) (?:gi|ge|hain)?|pareshan* nah*|koi pareshani nah*|meri madad kar dein",
            "مدد کر سکت*|پریشان* نہیں|کوئی پریشانی نہیں|میری مدد کر دیں")

_REPEAT = _re("repeat|say (?:that|it) again|again please|come again|one more time|pardon|what did you say|didn't (?:hear|catch|get) (?:that|you|it)",
              "dobara (?:bol*|bata*|kah*|suna*|keh*)|phir se (?:bol*|bata*|kah*|suna*|keh*)|kya kaha|samajh nahi* aa\\w*|suna nahi*|sunai nahi*|ek (?:baar|dafa) (?:aur|phir)",
              "دوبارہ (?:بول*|بتا*|کہ*|سنا*)|پھر سے (?:بول*|بتا*|کہ*|سنا*)|کیا کہا|سمجھ نہیں آ*|سنائی نہیں|ایک (?:بار|دفعہ) (?:اور|پھر)")
_SLOWER = _re("slow(?:er|ly)?|slow down|too fast|not so fast", "ahist[ae]|aahist[ae]|ahsta|dheere|dheeray|araam se|itni? tez|bohat tez|bahut tez",
              "آہستہ|دھیرے|آرام سے|اتن[ای] تیز|بہت تیز")
_PERSON = _re("(?:real|actual) (?:person|human)|human|agent|representative|operator|manager|supervisor|(?:talk|speak) (?:to|with) (?:a |some)(?:one|body|person)"
              "|customer service", "insaan|numaind[ae]*|namaind[ae]*|(?:kisi|asli) (?:bande|aadmi|shakhs|officer|afsar|se baat)|bande se",
              "انسان|نمائند*|مینیجر|آپریٹر|کسی (?:بندے|آدمی|افسر|سے بات)")
# Asking about a manager or an agent isn't asking for one.
_NOT_PERSON = _re("who is the manager|manager(?:'s)? name|travel agent|estate agent|are you (?:a )?(?:human|real)*|am i (?:talking|speaking) to|is this (?:a )?(?:real|human)", "manager ka naam|aap insaan",
                  "مینیجر کا نام|آپ انسان|کیا آپ")


_PEOPLE = ("brother|sister|mother|father|mom|dad|wife|husband|son|daughter|friend|boss|neighbou?r|uncle|aunt|cousin|bhai|behen|behan"
           "|ammi|abbu|maa|walid|walida|biwi|shohar|bet[aei]|dost|chacha|mamu|khala|kisi aur|doosre|someone else|somebody else"
           "|بھائی|بہن|امی|ابو|والد|والدہ|بیوی|شوہر|بیٹ[اےی]|دوست|چچا|ماموں|خالہ|کسی اور|دوسرے")
_THINGS = "accounts?|balance|bank balance|transactions?|statement|khat[ae]|اکاؤنٹ|بیلنس|ٹرانزیکشنز?|سٹیٹمنٹ|اسٹیٹمنٹ|کھات[اےہ]"
_OTHERS = re.compile(rf"\b(?:{_PEOPLE})(?:'s| k[aie]| ک[اےی]) (?:\w+ )?(?:{_THINGS})\b(?! (?:se|سے)\b)"
                     rf"|\b(?:{_THINGS}) (?:of|for) (?:my |his |her )?(?:{_PEOPLE})\b")


def about_someone_else(text: str) -> bool:
    return bool(_OTHERS.search(normalize(text)))


def is_distressed(text: str) -> bool:
    text = normalize(text)
    return bool(_DISTRESS.search(_CALM.sub(" ", text)))


def wants(text: str) -> Literal["person", "slower", "repeat", ""]:
    text = normalize(text)
    if _PERSON.search(text) and not _NOT_PERSON.search(text):
        return "person"
    return "slower" if _SLOWER.search(text) else "repeat" if _REPEAT.search(text) else ""


_SALAAM = _re("a?s+al+a+m*", "salam|salaam|adaab", "السلام|اسلام علیکم|سلام|آداب")
_HELLO = _re("hello|hi|hey|helo|good (?:morning|afternoon|evening)|can you hear me|anyone there", "kaise hain|kaisi hain|aap kaise*|kya haal",
             "ہیلو|ہیلوں|ہائے|کیسے ہیں|کیسی ہیں|کیا حال")
_WHO = _re("who are you|what are you|your name|(?:are|r) you (?:a |an )?(?:robot|bot|computer|machine|ai|human|real|recording)*|is this (?:a )?(?:robot|bot|recording|ai)|am i (?:talking|speaking) to (?:a |an )?(?:real |actual )*(?:robot|bot|computer|machine|ai|human|person|someone real)"
           "|am i (?:talking|speaking) to (?:a |an )?(?:robot|bot|computer|machine|ai|human)",
           "kaun (?:ho|hain|bol*)|aap ka naam|tumhara naam|(?:aap|tum|kya) (?:kya )?(?:aap |tum )?(?:insaan|robot|computer|machine|ai)",
           "کون (?:ہو|ہیں|بول*)|آپ کا نام|تمہارا نام|(?:آپ|تم) (?:انسان|روبوٹ|کمپیوٹر|مشین)")
_ABLE = _re("what can you do|how can you help|what (?:services|else can)", "kya kya kar sakt*|kya kar sakt*", "کیا کیا کر سکت*|کیا کر سکت*")
_THANKS = _re("thanks|thank you|thankyou|great|perfect|nice", "shukriya|shukria|meherbani|mehrbani|jazakallah", "شکریہ|مہربانی|جزاک اللہ|تھینک یو|تھینکس")
# Real banking requests this agent doesn't do. Saying so beats asking the caller to repeat a clear sentence.
_CANNOT = _re("send|transfer|pay|bills?|loans?|financing|branch*|timings?|opening hours|interest|profit rate|cheque*|check ?book|insurance|open (?:an? )?(?:new )?account"
              "|exchange rate|dollar rate|credit card|(?:change|reset|forgot) (?:my )?pin|update my|complain*|raast|easypaisa|jazzcash|top ?up|email",
              "(?:paise|paisay|raqam|rupay|rupaye) (?:bhej|transfer)*|bhej*|qarz*|shikayat|khulta|khulti|kholna|band hota|bijli|munafa",
              "بھیج*|ٹرانسفر|قرض*|لون|برانچ|شکایت|چیک بک|منافع|بجلی|بل|ڈالر")


def small_talk(text: str) -> Literal["salaam", "hello", "who", "able", "thanks", "cannot", ""]:
    """What a caller says that isn't a request this agent can do, but still deserves a proper answer."""
    text = normalize(text)
    for kind, pattern in (("who", _WHO), ("able", _ABLE), ("cannot", _CANNOT), ("salaam", _SALAAM), ("hello", _HELLO), ("thanks", _THANKS)):
        if pattern.search(text):
            return kind
    return ""


@dataclass(frozen=True)
class Sound:
    loudness: float  # decibels
    pitch: float  # Hz


def measure(samples: np.ndarray, rate: int = 16000) -> Sound | None:
    """Typical loudness and pitch of the voiced parts, or None if there is too little voice."""
    size, step = rate // 25, rate // 50
    frames = [samples[i:i + size] for i in range(0, len(samples) - size, step)]
    if not frames:
        return None
    power = np.array([float((f ** 2).mean()) for f in frames])
    loud = [f for f, p in zip(frames, power) if p > power.max() / 30 and p > 1e-6]
    low, high = rate // 400, rate // 70
    pitches = []
    for frame in loud:
        frame = frame - frame.mean()
        match = np.correlate(frame, frame, "full")[size - 1:]
        best = low + int(match[low:high].argmax())
        if match[best] > 0.4 * match[0]:
            pitches.append(rate / best)
    if len(pitches) < 10:
        return None
    return Sound(10 * float(np.log10(np.mean([(f ** 2).mean() for f in loud]))), float(np.median(pitches)))


def sounds_raised(now: Sound | None, usual: Sound | None) -> bool:
    """Clearly higher and louder than the same caller's first words."""
    return bool(now and usual and now.pitch >= usual.pitch * 1.2 and now.loudness >= usual.loudness + 3)
