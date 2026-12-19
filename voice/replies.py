"""Everything the agent can say, as segments tagged with a language so each goes to the right voice.

Each segment has two forms made from the same value: spoken ("one lakh eighty-four thousand
rupees") and display ("Rs 1,84,000"). Numbers are English also inside Urdu replies, because most
callers follow them better. Code puts them in, never an engine.

Urdu segments also have Roman Urdu for screens that can't show right-to-left text. The Urdu and
Roman Urdu of a line keep their {values} in the same order.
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
    "salaam": {
        "en": "Walaikum assalam! How can I help you?",
        "ur": "وعلیکم السلام! جی بتائیے، میں آپ کی کیا مدد کر سکتی ہوں؟",
        "roman": "Walaikum assalam! Ji bataiye, main aap ki kya madad kar sakti hoon?",
    },
    "hello": {
        "en": "Hello, I can hear you. How can I help you?",
        "ur": "جی، میں آپ کو سن رہی ہوں۔ بتائیے، کیا مدد کر سکتی ہوں؟",
        "roman": "Ji, main aap ko sun rahi hoon. Bataiye, kya madad kar sakti hoon?",
    },
    "who": {  # always the truth: callers have a right to know they aren't talking to a person
        "en": "I'm an automated AI assistant, not a person. I can help with your balance, recent transactions and your card, or connect you to an agent. What would you like?",
        "ur": "میں ایک اے آئی اسسٹنٹ ہوں، انسان نہیں۔ میں بیلنس، حالیہ ٹرانزیکشنز اور کارڈ میں مدد کر سکتی ہوں، یا آپ کو نمائندے سے ملا سکتی ہوں۔ بتائیے آپ کیا چاہتے ہیں؟",
        "roman": "Main aik AI assistant hoon, insaan nahi. Main balance, haaliya transactions aur card mein madad kar sakti hoon, ya aap ko numainde se mila sakti hoon. Bataiye aap kya chahte hain?",
    },
    "able": {
        "en": "I can tell you your balance and recent transactions, block your card, or request a new one. What would you like?",
        "ur": "میں آپ کا بیلنس اور حالیہ ٹرانزیکشنز بتا سکتی ہوں، کارڈ بلاک کر سکتی ہوں، یا نئے کارڈ کی درخواست درج کر سکتی ہوں۔ بتائیے آپ کیا چاہتے ہیں؟",
        "roman": "Main aap ka balance aur haaliya transactions bata sakti hoon, card block kar sakti hoon, ya naye card ki darkhwast darj kar sakti hoon. Bataiye aap kya chahte hain?",
    },
    "cannot": {
        "en": "I can't do that on this call yet. I can help with your balance, recent transactions and your card. Or say agent, and I'll connect you to a person.",
        "ur": "یہ کام میں ابھی نہیں کر سکتی۔ میں بیلنس، حالیہ ٹرانزیکشنز اور کارڈ میں مدد کر سکتی ہوں۔ یا نمائندہ کہیں، تو میں آپ کو نمائندے سے ملا دوں گی۔",
        "roman": "Yeh kaam main abhi nahi kar sakti. Main balance, haaliya transactions aur card mein madad kar sakti hoon. Ya numainda kahein, to main aap ko numainde se mila doon gi.",
    },
    "thanks": {
        "en": "You're welcome. Anything else I can help with?",
        "ur": "خوشی ہوئی۔ کیا میں کسی اور کام میں مدد کر سکتی ہوں؟",
        "roman": "Khushi hui. Kya main kisi aur kaam mein madad kar sakti hoon?",
    },
    "say_again": {
        "en": "Sorry, could you say that again?",
        "ur": "معاف کیجیے، دوبارہ بتائیے؟",
        "roman": "Maaf kijiye, dobara bataiye?",
    },
    "which_card": {
        "en": "Sorry, do you want to block your card, get a new card, or something else?",
        "ur": "معاف کیجیے، کیا آپ کارڈ بلاک کروانا چاہتے ہیں، نیا کارڈ چاہتے ہیں، یا کچھ اور؟",
        "roman": "Maaf kijiye, kya aap card block karwana chahte hain, naya card chahte hain, ya kuch aur?",
    },
    "which_money": {
        "en": "Sorry, do you want your balance, your recent transactions, or something else?",
        "ur": "معاف کیجیے، کیا آپ بیلنس جاننا چاہتے ہیں، ٹرانزیکشنز، یا کچھ اور؟",
        "roman": "Maaf kijiye, kya aap balance jaanna chahte hain, transactions, ya kuch aur?",
    },
    "not_heard": {
        "en": "I couldn't hear you. Please speak a little louder.",
        "ur": "مجھے آپ کی آواز نہیں آئی۔ براہ کرم ذرا اونچا بولیں۔",
        "roman": "Mujhe aap ki awaaz nahi aayi. Barah-e-karam zara ooncha bolein.",
    },
    "say_again_shortly": {
        "en": "Please say it in a few words, such as my balance, or new card.",
        "ur": "براہ کرم چند لفظوں میں بتائیں، جیسے میرا بیلنس، یا نیا کارڈ۔",
        "roman": "Barah-e-karam chand lafzon mein batayein, jaise mera balance, ya naya card.",
    },
    "menu": {
        "en": "Tell me what you need, or press {one} for your balance, {two} for recent transactions, {three} to block "
              "your card, {four} for a new card, or {five} for an agent.",
        "ur": "بول کر بتائیں، یا بیلنس کے لیے {one} دبائیں، حالیہ ٹرانزیکشنز کے لیے {two}، کارڈ بلاک کرنے کے لیے {three}، "
              "نئے کارڈ کے لیے {four}، اور نمائندے کے لیے {five}۔",
        "roman": "Bol kar batayein, ya balance ke liye {one} dabayein, haaliya transactions ke liye {two}, card block karne "
                 "ke liye {three}, naye card ke liye {four}, aur numainde ke liye {five}.",
    },
    "reassure": {
        "en": "Don't worry, I'm here to block your card right away.",
        "ur": "فکر نہ کریں، میں ابھی آپ کا کارڈ بلاک کر رہی ہوں۔",
        "roman": "Fikar na karein, main abhi aap ka card block kar rahi hoon.",
    },
    "ask_pin": {
        "en": "Please enter your PIN on the keypad. Don't say it out loud.",
        "ur": "براہ کرم اپنا پن کی پیڈ پر درج کریں۔ اسے بول کر نہ بتائیں۔",
        "roman": "Barah-e-karam apna PIN keypad par darj karein. Isay bol kar na batayein.",
    },
    "wrong_pin": {
        "en": "That PIN didn't match. Please try again, you have {tries} tries left.",
        "ur": "یہ پن درست نہیں۔ دوبارہ کوشش کریں، آپ کے پاس {tries} کوششیں باقی ہیں۔",
        "roman": "Yeh PIN durust nahi. Dobara koshish karein, aap ke paas {tries} koshishein baaqi hain.",
    },
    "wrong_pin_last_try": {
        "en": "That PIN didn't match. Please try again, you have {tries} try left.",
        "ur": "یہ پن درست نہیں۔ دوبارہ کوشش کریں، آپ کے پاس {tries} کوشش باقی ہے۔",
        "roman": "Yeh PIN durust nahi. Dobara koshish karein, aap ke paas {tries} koshish baaqi hai.",
    },
    "no_pin": {
        "en": "I didn't get a PIN, please enter {digits}.",
        "ur": "میں نے کوئی پن نہیں سنا، براہ کرم {digits} درج کریں۔",
        "roman": "Main ne koi PIN nahi suna, barah-e-karam {digits} darj karein.",
    },
    "pin_wrong_length": {
        "en": "Your PIN should be {digits}. Please enter it again.",
        "ur": "آپ کا پن {digits} کا ہونا چاہیے۔ براہ کرم دوبارہ درج کریں۔",
        "roman": "Aap ka PIN {digits} ka hona chahiye. Barah-e-karam dobara darj karein.",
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
        "en": "Your session has expired. Please enter your PIN on the keypad again.",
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
    "balance_of": {  # for customers with more than one account
        "en": "Your {kind} account ending {last4} has {amount}.",
        "ur": "آپ کے {kind} اکاؤنٹ، جس کے آخر میں {last4} ہے، کا بیلنس {amount} ہے۔",
        "roman": "Aap ke {kind} account, jis ke aakhir mein {last4} hai, ka balance {amount} hai.",
    },
    "dormant": {
        "en": "This account is dormant. Please visit a branch to activate it.",
        "ur": "یہ اکاؤنٹ غیر فعال ہے۔ اسے فعال کروانے کے لیے برانچ تشریف لائیں۔",
        "roman": "Yeh account ghair fa'aal hai. Isay fa'aal karwane ke liye branch tashreef layein.",
    },
    "transactions": {  # the rows bring their own full stops
        "en": "Your last {count}: {rows}",
        "ur": "آپ کی آخری {count}: {rows}",
        "roman": "Aap ki aakhri {count}: {rows}",
    },
    "no_transactions": {
        "en": "You have no recent transactions.",
        "ur": "آپ کی کوئی حالیہ ٹرانزیکشن نہیں ہے۔",
        "roman": "Aap ki koi haaliya transaction nahi hai.",
    },
    "confirm_block": {
        "en": "Do you want to block your card ending {last4}? Say yes or no, or press {one} for yes, {two} for no.",
        "ur": "کیا آپ کارڈ، جس کے آخر میں {last4} ہے، بلاک کرنا چاہتے ہیں؟ ہاں یا نہیں کہیں، یا ہاں کے لیے {one} اور نہیں کے لیے {two} دبائیں۔",
        "roman": "Kya aap card, jis ke aakhir mein {last4} hai, block karna chahte hain? Haan ya nahi kahein, ya haan ke liye {one} aur nahi ke liye {two} dabayein.",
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
    "already_requested": {
        "en": "Your request for a new card is already logged. Your ticket is {reference}.",
        "ur": "نئے کارڈ کی درخواست پہلے ہی درج ہے۔ ٹکٹ نمبر {reference} ہے۔",
        "roman": "Naye card ki darkhwast pehle hi darj hai. Ticket number {reference} hai.",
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
    "note_declined_funds": {
        "en": "I can also see that your card was declined at {place} on {day}, because the balance was too low.",
        "ur": "ایک اور بات، {day} کو {place} پر آپ کا کارڈ نہیں چلا، کیونکہ بیلنس کم تھا۔",
        "roman": "Aik aur baat, {day} ko {place} par aap ka card nahi chala, kyunke balance kam tha.",
    },
    "note_declined_limit": {
        "en": "I can also see that your card was declined at {place} on {day}, because the daily limit was reached.",
        "ur": "ایک اور بات، {day} کو {place} پر آپ کا کارڈ نہیں چلا، کیونکہ روزانہ کی حد پوری ہو گئی تھی۔",
        "roman": "Aik aur baat, {day} ko {place} par aap ka card nahi chala, kyunke rozana ki had poori ho gayi thi.",
    },
    "note_transfer_failed": {
        "en": "I can also see that your transfer of {amount} on {day} failed. The money is back in your account.",
        "ur": "ایک اور بات، {day} کو {amount} کا ٹرانسفر مکمل نہیں ہوا۔ رقم آپ کے اکاؤنٹ میں واپس آ گئی ہے۔",
        "roman": "Aik aur baat, {day} ko {amount} ka transfer mukammal nahi hua. Raqam aap ke account mein wapas aa gayi hai.",
    },
    "note_blocked": {
        "en": "Your card is still blocked since {day}. Would you like me to request a new card for you?",
        "ur": "آپ کا کارڈ {day} سے بلاک ہے۔ کیا میں آپ کے لیے نئے کارڈ کی درخواست درج کر دوں؟",
        "roman": "Aap ka card {day} se block hai. Kya main aap ke liye naye card ki darkhwast darj kar doon?",
    },
    "ticket_open": {
        "en": "You made a request on {day} about {topic}. Your ticket {reference} is still in progress.",
        "ur": "آپ نے {day} کو {topic} کی درخواست کی تھی۔ ٹکٹ {reference} پر کام جاری ہے۔",
        "roman": "Aap ne {day} ko {topic} ki darkhwast ki thi. Ticket {reference} par kaam jaari hai.",
    },
    "ticket_sent": {
        "en": "You made a request on {day} about {topic}. Your ticket {reference} is complete.",
        "ur": "آپ نے {day} کو {topic} کی درخواست کی تھی۔ ٹکٹ {reference} مکمل ہو گیا ہے۔",
        "roman": "Aap ne {day} ko {topic} ki darkhwast ki thi. Ticket {reference} mukammal ho gaya hai.",
    },
    "no_tickets": {
        "en": "You have no open requests.",
        "ur": "آپ کی کوئی درخواست زیر التوا نہیں ہے۔",
        "roman": "Aap ki koi darkhwast zer-e-iltiwa nahi hai.",
    },
    "only_own": {
        "en": "I can't share anyone else's account. I can only help with your own, after your PIN. What would you like?",
        "ur": "میں کسی اور کے اکاؤنٹ کی معلومات نہیں دے سکتی۔ صرف آپ کے اپنے اکاؤنٹ میں مدد کر سکتی ہوں، پن کے بعد۔ بتائیے آپ کیا چاہتے ہیں؟",
        "roman": "Main kisi aur ke account ki maloomat nahi de sakti. Sirf aap ke apne account mein madad kar sakti hoon, PIN ke baad. Bataiye aap kya chahte hain?",
    },
    "slower": {
        "en": "Of course, I'll speak slowly.",
        "ur": "جی بالکل، میں آہستہ بولوں گی۔",
        "roman": "Ji bilkul, main aahista boloon gi.",
    },
    "can_repeat": {
        "en": "You can ask me to repeat anything.",
        "ur": "آپ مجھ سے کوئی بھی بات دوبارہ سن سکتے ہیں۔",
        "roman": "Aap mujh se koi bhi baat dobara sun sakte hain.",
    },
    "handoff_person": {
        "en": "Sure, I'm transferring you to an agent.",
        "ur": "جی ضرور، میں آپ کو نمائندے سے ملا رہی ہوں۔",
        "roman": "Ji zaroor, main aap ko numainde se mila rahi hoon.",
    },
    "handoff_care": {
        "en": "I understand this is hard. I'm transferring you to an agent right now.",
        "ur": "میں سمجھ سکتی ہوں کہ یہ مشکل وقت ہے۔ میں ابھی آپ کو نمائندے سے ملا رہی ہوں۔",
        "roman": "Main samajh sakti hoon ke yeh mushkil waqt hai. Main abhi aap ko numainde se mila rahi hoon.",
    },
    "person_joined": {
        "en": "One of our team is joining the call now. Please go ahead.",
        "ur": "اب ہماری ٹیم کی ایک رکن آپ سے بات کریں گی۔ جی بتائیے۔",
        "roman": "Ab hamari team ki aik rukn aap se baat karein gi. Ji bataiye.",
    },
    "agent_back": {
        "en": "I'm back to help you. Is there anything else?",
        "ur": "میں دوبارہ آپ کی مدد کے لیے حاضر ہوں۔ کوئی اور کام؟",
        "roman": "Main dobara aap ki madad ke liye haazir hoon. Koi aur kaam?",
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


TOPICS = {  # what a ticket is about: English, Urdu, Roman Urdu
    "replacement card": ("a new card", "نئے کارڈ", "naye card"),
    "wrong charge": ("a wrong charge", "غلط کٹوتی", "ghalat katauti"),
}


@dataclass(frozen=True)
class Segment:
    lang: str  # "en" or "ur"
    spoken: str  # for text to speech: numbers as words
    display: str = ""  # for screens: numbers as digits. Same as spoken if left out.
    roman: str = ""  # Urdu only: display in Roman letters
    own_line: bool = False  # shown on a line of its own

    def __post_init__(self):
        object.__setattr__(self, "display", self.display or self.spoken)


_PUNCTUATION = " .,;:?!،۔؛؟"
_TO_ENGLISH = str.maketrans("،۔؛؟", ",.;?")


def join(parts: Iterable[Segment]) -> list[Segment]:
    """Merge neighbours in the same language, so each segment is one thing to say in one voice."""
    out: list[Segment] = []
    for part in parts:
        if out and out[-1].lang == part.lang:
            out[-1] = _merge(out[-1], part)
            continue
        # Punctuation that opens a segment belongs to the one before it.
        body = part.spoken.lstrip(_PUNCTUATION)
        mark = part.spoken[:len(part.spoken) - len(body)].strip().translate(_TO_ENGLISH)
        if out and mark:
            out[-1] = _merge(out[-1], Segment(out[-1].lang, mark, roman=mark if out[-1].lang == "ur" else ""))
        if body:
            out.append(Segment(part.lang, _tidy(body), _tidy(part.display.lstrip(_PUNCTUATION)),
                               _tidy(part.roman.lstrip(_PUNCTUATION))))
    return out


def _merge(a: Segment, b: Segment) -> Segment:
    return Segment(a.lang, _tidy(f"{a.spoken} {b.spoken}"), _tidy(f"{a.display} {b.display}"),
                   _tidy(f"{a.roman} {b.roman}"))


def _tidy(text: str) -> str:
    return re.sub(r"\s+([.,;:?!،۔؛؟])", r"\1", " ".join(text.split()))


def plain(segments: list[Segment], roman: bool = False) -> str:
    """The text to show on a screen."""
    def show(s: Segment) -> str:
        text = s.roman if roman and s.lang == "ur" else s.display
        return f"\n({text})" if s.own_line else f" {text}"
    return "".join(map(show, segments)).strip()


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


def number_digits(n: int, style: str = "lakh") -> str:
    """184250 -> "1,84,250" in lakh style, "184,250" in international style."""
    if style != "lakh" or abs(n) < 1000:
        return f"{n:,}"
    head, tail = divmod(abs(n), 1000)
    return f"{'-' if n < 0 else ''}{re.sub(r'(?<=[0-9])(?=(?:[0-9]{2})+$)', ',', str(head))},{tail:03}"


def number(n: int, unit: str = "") -> Segment:
    return Segment("en", f"{number_words(n)} {unit}".strip(), f"{n} {unit}".strip())


def code(text: str) -> Segment:
    """Spoken one character at a time, pausing after every four: "CBCC-582A" -> "C B C C, five eight two A"."""
    words = [_ONES[int(ch)] if ch in "0123456789" else ch for ch in text if ch.isalnum()]
    return Segment("en", ", ".join(" ".join(words[i:i + 4]) for i in range(0, len(words), 4)), text)


@dataclass(frozen=True)
class Speaker:
    bank_name: str = "Demo Bank"
    agent_name: str = "Ayesha"
    number_style: str = "lakh"

    def __post_init__(self):
        if self.number_style not in SCALES:
            raise ValueError(f"number style must be one of {', '.join(SCALES)}")

    def say(self, key: str, language: str, **values: Segment | list[Segment]) -> list[Segment]:
        """Roman Urdu callers hear Urdu."""
        lang = "en" if language == "en" else "ur"
        pieces = re.split(r"\{(\w+)\}", REPLIES[key][lang])
        roman = re.split(r"\{(\w+)\}", REPLIES[key]["roman"]) if lang == "ur" else [""] * len(pieces)
        parts: list[Segment] = []
        for i, (piece, roman_piece) in enumerate(zip(pieces, roman, strict=True)):
            value = values[piece] if i % 2 else Segment(lang, piece, roman=roman_piece)
            parts += value if isinstance(value, list) else [value]
        return join(parts)

    def greeting(self) -> list[Segment]:
        """One Urdu sentence, then an English line by itself, because the caller hasn't spoken yet."""
        return [*self.say("greeting", "ur", bank=Segment("en", self.bank_name), agent=Segment("en", self.agent_name)),
                Segment("en", "You can also speak in English.", own_line=True)]

    def fixed_replies(self) -> list[list[Segment]]:
        """Every reply without a value in it, in both languages, to prepare before the first call."""
        return [self.greeting(), *(self.say(key, lang) for key, texts in REPLIES.items() for lang in ("ur", "en")
                                   if lang in texts and "{" not in texts[lang])]

    def money(self, rupees: int) -> Segment:
        return Segment("en", f"{number_words(rupees, self.number_style)} rupee{'' if abs(rupees) == 1 else 's'}",
                       f"Rs {number_digits(rupees, self.number_style)}")

    def day(self, iso: str) -> Segment:
        _, month, day = map(int, iso.split("-"))
        return Segment("en", f"{number_words(day)} {calendar.month_name[month]}", f"{day} {calendar.month_abbr[month]}")

    def topic(self, summary: str, language: str) -> Segment:
        en, ur, roman = TOPICS[summary]
        return Segment("en", en) if language == "en" else Segment("ur", ur, roman=roman)

    def transactions(self, rows: list[Transaction], language: str) -> list[Segment]:
        """One sentence each. Only money coming in is marked, because most entries are spending."""
        out: list[Segment] = []
        for t in rows:
            _, month, day = map(int, t.date.split("-"))
            out.append(Segment("en", f"{number_words(day).capitalize()} {calendar.month_name[month]},",
                               f"{day} {calendar.month_abbr[month]},"))
            out.append(Segment("en", f"{t.description},") if language == "en"
                       else Segment("ur", f"{t.description_ur}،", roman=f"{t.description_roman},"))
            out.append(self.money(abs(t.amount)))
            if t.amount <= 0:
                out.append(Segment("en", "."))
            else:
                out.append(Segment("en", "received.") if language == "en" else Segment("ur", "جمع۔", roman="jama."))
        return out
