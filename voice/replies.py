"""Everything the agent can say. Amounts are put in by code, never by an engine."""
from __future__ import annotations

from bank.base import Transaction

MONTHS = {"en": "January February March April May June July August September October November December".split(),
          "ur": "جنوری فروری مارچ اپریل مئی جون جولائی اگست ستمبر اکتوبر نومبر دسمبر".split()}

REPLIES = {
    "greeting": {  # both languages, because the caller hasn't spoken yet
        "en": "Assalam-o-alaikum, welcome to Demo Bank. How can I help you? "
              "السلام علیکم، ڈیمو بینک میں خوش آمدید۔ میں آپ کی کیا مدد کر سکتا ہوں؟",
    },
    "ask_request": {
        "en": "What would you like: your balance, recent transactions, or to block your card?",
        "ur": "آپ کیا چاہتے ہیں: بیلنس، حالیہ ٹرانزیکشنز، یا کارڈ بلاک کروانا؟",
    },
    "unclear": {
        "en": "Sorry, I didn't understand. You can ask for your balance, recent transactions, or to block your card.",
        "ur": "معذرت، میں سمجھ نہیں سکا۔ آپ بیلنس، حالیہ ٹرانزیکشنز، یا کارڈ بلاک کرنے کا کہہ سکتے ہیں۔",
    },
    "ask_pin": {
        "en": "Please enter your 4-digit PIN on the keypad. Don't say it out loud.",
        "ur": "براہ کرم اپنا 4 ہندسوں کا پن کی پیڈ پر درج کریں۔ اسے بول کر نہ بتائیں۔",
    },
    "wrong_pin": {
        "en": "That PIN is not correct. Tries left: {tries}. Please try again on the keypad.",
        "ur": "یہ پن درست نہیں ہے۔ باقی کوششیں: {tries}۔ براہ کرم کی پیڈ پر دوبارہ درج کریں۔",
    },
    "locked": {
        "en": "For your security, phone banking is locked for this number after 3 wrong PINs. "
              "Please visit your branch. Goodbye.",
        "ur": "آپ کی حفاظت کے لیے 3 غلط پن کے بعد اس نمبر پر فون بینکنگ بند کر دی گئی ہے۔ "
              "براہ کرم اپنی برانچ تشریف لے جائیں۔ خدا حافظ۔",
    },
    "session_expired": {
        "en": "Your session has expired. Please enter your 4-digit PIN on the keypad again.",
        "ur": "آپ کا سیشن ختم ہو گیا ہے۔ براہ کرم اپنا 4 ہندسوں کا پن کی پیڈ پر دوبارہ درج کریں۔",
    },
    "keypad_not_needed": {
        "en": "You don't need the keypad right now. Please tell me what you would like.",
        "ur": "ابھی کی پیڈ کی ضرورت نہیں۔ براہ کرم بتائیں آپ کیا چاہتے ہیں۔",
    },
    "balance": {"en": "Your balance is PKR {amount}.", "ur": "آپ کا بیلنس {amount} روپے ہے۔"},
    "transactions": {"en": "Your recent transactions: {rows}.", "ur": "آپ کی حالیہ ٹرانزیکشنز: {rows}۔"},
    "no_transactions": {"en": "You have no recent transactions.", "ur": "آپ کی کوئی حالیہ ٹرانزیکشن نہیں ہے۔"},
    "confirm_block": {
        "en": "Blocking your card stops all payments with it. Do you want to block it? Please say yes or no.",
        "ur": "کارڈ بلاک کرنے سے اس کی تمام ادائیگیاں رک جائیں گی۔ کیا آپ کارڈ بلاک کرنا چاہتے ہیں؟ ہاں یا نہیں کہیں۔",
    },
    "card_blocked": {
        "en": "Your card ending in {last4} is blocked. Your reference is {reference}.",
        "ur": "آپ کا کارڈ جس کے آخری ہندسے {last4} ہیں، بلاک ہے۔ آپ کا حوالہ نمبر {reference} ہے۔",
    },
    "not_blocked": {"en": "Okay, I have not blocked your card.", "ur": "ٹھیک ہے، میں نے آپ کا کارڈ بلاک نہیں کیا۔"},
    "anything_else": {"en": "Anything else?", "ur": "کیا کوئی اور کام ہے؟"},
    "goodbye": {"en": "Thank you for calling. Goodbye.", "ur": "کال کرنے کا شکریہ۔ خدا حافظ۔"},
    "handoff": {
        "en": "I'm sorry, I can't help with this. I'm transferring you to an agent.",
        "ur": "معذرت، میں اس میں مدد نہیں کر سکتا۔ میں آپ کو نمائندے سے ملا رہا ہوں۔",
    },
    "bank_down": {
        "en": "I'm sorry, I can't reach the bank's system right now. I'm transferring you to an agent.",
        "ur": "معذرت، اس وقت بینک کے سسٹم سے رابطہ نہیں ہو رہا۔ میں آپ کو نمائندے سے ملا رہا ہوں۔",
    },
    "block_not_confirmed": {
        "en": "I'm sorry, I could not confirm that your card is blocked. Please treat it as not blocked. "
              "I'm transferring you to an agent.",
        "ur": "معذرت، میں تصدیق نہیں کر سکا کہ آپ کا کارڈ بلاک ہوا ہے۔ اسے بلاک نہ سمجھیں۔ "
              "میں آپ کو نمائندے سے ملا رہا ہوں۔",
    },
}


def say(key: str, language: str, **values: object) -> str:
    """Roman Urdu callers hear Urdu."""
    options = REPLIES[key]
    return options.get("en" if language == "en" else "ur", options["en"]).format(**values)


def amount(value: int) -> str:
    return f"{value:,}"


def transaction_rows(rows: list[Transaction], language: str) -> str:
    def line(t: Transaction) -> str:
        _, month, day = t.date.split("-")
        money = amount(abs(t.amount))
        if language == "en":
            return f"{int(day)} {MONTHS['en'][int(month) - 1]}, {t.description}, PKR {money} {'in' if t.amount > 0 else 'out'}"
        kind = "جمع" if t.amount > 0 else "خرچ"
        return f"{int(day)} {MONTHS['ur'][int(month) - 1]}، {t.description_ur}، {money} روپے {kind}"
    return ("; " if language == "en" else "؛ ").join(map(line, rows))
