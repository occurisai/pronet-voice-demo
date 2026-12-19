import re

import pytest

from bank.base import Transaction
from voice.replies import REPLIES, Segment, Speaker, code, number, number_digits, number_words, plain


@pytest.mark.parametrize("n, lakh, international", [
    (0, "zero", "zero"),
    (15, "fifteen", "fifteen"),
    (40, "forty", "forty"),
    (99, "ninety-nine", "ninety-nine"),
    (1005, "one thousand five", "one thousand five"),
    (99999, "ninety-nine thousand nine hundred ninety-nine", "ninety-nine thousand nine hundred ninety-nine"),
    (100000, "one lakh", "one hundred thousand"),
    (252300, "two lakh fifty-two thousand three hundred", "two hundred fifty-two thousand three hundred"),
    (10000000, "one crore", "ten million"),
    (123456789, "twelve crore thirty-four lakh fifty-six thousand seven hundred eighty-nine",
     "one hundred twenty-three million four hundred fifty-six thousand seven hundred eighty-nine"),
    (25000000000, "two thousand five hundred crore", "twenty-five billion"),
    (-250, "minus two hundred fifty", "minus two hundred fifty"),
])
def test_number_words(n, lakh, international):
    assert number_words(n) == lakh
    assert number_words(n, "international") == international


@pytest.mark.parametrize("n, lakh, international", [
    (0, "0", "0"), (999, "999", "999"), (1035, "1,035", "1,035"), (10035, "10,035", "10,035"),
    (100000, "1,00,000", "100,000"), (184250, "1,84,250", "184,250"), (123456789, "12,34,56,789", "123,456,789"),
    (-250000, "-2,50,000", "-250,000"),
])
def test_number_digits(n, lakh, international):
    assert number_digits(n) == lakh
    assert number_digits(n, "international") == international


def test_money_and_codes():
    assert Speaker().money(1) == Segment("en", "one rupee", "Rs 1")
    assert Speaker().money(252300) == Segment(
        "en", "two lakh fifty-two thousand three hundred rupees", "Rs 2,52,300")
    assert Speaker(number_style="international").money(252300) == Segment(
        "en", "two hundred fifty-two thousand three hundred rupees", "Rs 252,300")
    assert code("4521") == Segment("en", "four five two one", "4521")
    assert code("CBCC-582A") == Segment("en", "C B C C, five eight two A", "CBCC-582A")
    assert number(4, "digits") == Segment("en", "four digits", "4 digits")
    with pytest.raises(ValueError):
        Speaker(number_style="roman")


def test_urdu_reply_has_english_amount_segment():
    speaker = Speaker()
    assert speaker.say("balance", "roman_ur", amount=speaker.money(200000)) == [
        Segment("ur", "آپ کا بیلنس", roman="Aap ka balance"), Segment("en", "two lakh rupees", "Rs 2,00,000"),
        Segment("ur", "ہے۔", roman="hai.")]
    assert speaker.say("balance", "en", amount=speaker.money(200000)) == [
        Segment("en", "Your balance is two lakh rupees.", "Your balance is Rs 2,00,000.")]


def test_greeting_is_one_clean_sentence_then_an_english_line():
    greeting = Speaker(bank_name="Example Bank", agent_name="Sara").greeting()
    assert plain(greeting, roman=True).splitlines() == [
        "Assalam-o-Alaikum, Example Bank mein khush aamdeed. Main Sara hoon, aap ki kya madad kar sakti hoon?",
        "(You can also speak in English.)"]
    first, second = plain(greeting).splitlines()
    assert first.startswith("السلام علیکم") and second == "(You can also speak in English.)"


def test_roman_reply_reads_as_one_sentence():
    speaker = Speaker()
    assert plain(speaker.say("balance", "ur", amount=speaker.money(200000)), roman=True) == (
        "Aap ka balance Rs 2,00,000 hai.")
    rows = [Transaction("2026-12-17", "Top-up", "لوڈ", "mobile load", -1035),
            Transaction("2026-12-01", "Salary", "تنخواہ", "tankhwah", 95000)]
    def say(language):
        return speaker.say("transactions", language, count=number(2, "transactions"),
                           rows=speaker.transactions(rows, language))
    assert plain(say("ur"), roman=True) == (
        "Aap ki aakhri 2 transactions: 17 Dec, mobile load, Rs 1,035. 1 Dec, tankhwah, Rs 95,000 jama.")
    assert plain(say("en")) == (
        "Your last 2 transactions: 17 Dec, Top-up, Rs 1,035. 1 Dec, Salary, Rs 95,000 received.")
    assert [s.spoken for s in say("en")] == [
        "Your last two transactions: Seventeen December, Top-up, one thousand thirty-five rupees. "
        "One December, Salary, ninety-five thousand rupees received."]


@pytest.mark.parametrize("language", ["en", "ur"])
@pytest.mark.parametrize("key", REPLIES)
def test_every_segment_can_go_to_one_voice(key, language):
    if language not in REPLIES[key]:
        pytest.skip("the greeting is always Urdu")
    names = re.findall(r"\{(\w+)\}", REPLIES[key][language])
    rows = Speaker().transactions([Transaction("2026-12-17", "Top-up", "لوڈ", "load", -1035)] * 2, language)
    values = {n: rows if n == "rows" else number(45) for n in names}
    segments = Speaker().say(key, language, **values)
    for segment in segments:
        assert bool(re.search(r"[\u0600-\u06ff]", segment.spoken)) == (segment.lang == "ur")
        assert not (segment.lang == "ur" and re.search(r"[A-Za-z]", segment.spoken))
        assert not any(ch.isnumeric() for ch in segment.spoken)
        assert segment.roman.isascii() and bool(segment.roman) == (segment.lang == "ur")
    assert all(a.lang != b.lang for a, b in zip(segments, segments[1:]))
    if names:
        assert any(ch.isnumeric() for ch in plain(segments))
