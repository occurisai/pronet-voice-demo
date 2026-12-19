import re

import pytest

from bank.base import Transaction
from voice.replies import REPLIES, Segment, Speaker, number_words, plain, spell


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


def test_money_and_codes():
    assert Speaker().money(1) == "one rupee"
    assert Speaker(number_style="international").money(252300).startswith("two hundred fifty-two thousand")
    assert spell("4521") == "four five two one"
    assert spell("CB-5D0") == "C B five D zero"
    with pytest.raises(ValueError):
        Speaker(number_style="roman")


def test_urdu_reply_has_english_amount_segment():
    assert Speaker().say("balance", "roman_ur", amount="two lakh rupees") == [
        Segment("ur", "آپ کا بیلنس", "Aap ka balance"), Segment("en", "two lakh rupees"), Segment("ur", "ہے۔", "hai.")]
    assert Speaker().say("balance", "en", amount="two lakh rupees") == [
        Segment("en", "Your balance is two lakh rupees.")]


def test_greeting_is_one_clean_sentence_then_an_english_line():
    greeting = Speaker(bank_name="Example Bank", agent_name="Sara").greeting()
    assert plain(greeting, roman=True).splitlines() == [
        "Assalam-o-Alaikum, Example Bank mein khush aamdeed. Main Sara hoon, aap ki kya madad kar sakti hoon?",
        "(You can also speak in English.)"]
    first, second = plain(greeting).splitlines()
    assert first.startswith("السلام علیکم") and second == "(You can also speak in English.)"


def test_roman_reply_reads_as_one_sentence():
    speaker = Speaker()
    assert plain(speaker.say("balance", "ur", amount="two lakh rupees"), roman=True) == (
        "Aap ka balance two lakh rupees hai.")
    rows = [Transaction("2026-12-17", "Top-up", "لوڈ", "mobile load", -1035),
            Transaction("2026-12-01", "Salary", "تنخواہ", "tankhwah", 95000)]
    assert plain(speaker.say("transactions", "ur", rows=speaker.transactions(rows, "ur")), roman=True) == (
        "Aap ki haaliya transactions: seventeen December mobile load one thousand thirty-five rupees kharch, "
        "one December tankhwah ninety-five thousand rupees jama.")


@pytest.mark.parametrize("language", ["en", "ur"])
@pytest.mark.parametrize("key", REPLIES)
def test_every_segment_can_go_to_one_voice(key, language):
    if language not in REPLIES[key]:
        pytest.skip("the greeting is always Urdu")
    names = re.findall(r"\{(\w+)\}", REPLIES[key][language])
    rows = Speaker().transactions([Transaction("2026-12-17", "Top-up", "لوڈ", "load", -1035)] * 2, language)
    values = {n: rows if n == "rows" else "four five" for n in names}
    segments = Speaker().say(key, language, **values)
    for segment in segments:
        assert bool(re.search(r"[\u0600-\u06ff]", segment.text)) == (segment.lang == "ur")
        assert not (segment.lang == "ur" and re.search(r"[A-Za-z]", segment.text))
        assert not any(ch.isnumeric() for ch in segment.text + segment.roman)
        assert segment.roman.isascii() and bool(segment.roman) == (segment.lang == "ur")
    assert all(a.lang != b.lang for a, b in zip(segments, segments[1:]))
