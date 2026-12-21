"""The check that each line in the cloned voice says the right words."""
import pytest

from evals.prepare_voice import GOOD, digits, likeness

BALANCE = "آپ کا بیلنس one lakh eighty-four thousand two hundred fifty rupees ہے۔"


@pytest.mark.parametrize("words, number", [
    ("one lakh eighty-four thousand two hundred fifty rupees", "184250 rupees"), ("eight thousand rupees.", "8000 rupees."),
    ("ending four four one seven", "ending 4 4 1 7"), ("ten", "10"), ("no numbers", "no numbers")])
def test_number_words_become_digits(words, number):
    assert digits(words).split() == number.split()


@pytest.mark.parametrize("wanted, heard", [
    (BALANCE, ["آپ کا بیلنس 1,84,250 رپے ہے"]), (BALANCE, ["اپ کا بیلنس ون لاک ایٹی فور تاؤنز ٹو ہنڈ ففٹی روپیز ہے۔"]),
    ("ذرا خیال رکھیں۔", ["زرا خیال رکھیں"]),
    ("Your balance is eight thousand rupees.", ["آپ کا", "Your balance is Rs. 8,000."])])
def test_the_right_words_are_good(wanted, heard):
    assert likeness(wanted, heard) >= GOOD


@pytest.mark.parametrize("wanted, heard", [
    (BALANCE, ["آپ کا بیلنس 1,04,250 رپے ہے"]), ("آخری درخواست کا وقت غلط ہے۔", ["آخری درخواست کا"]),
    ("Your card is blocked.", ["Your car is"]), ("خدا حافظ۔", [])])
def test_wrong_words_are_not(wanted, heard):
    assert likeness(wanted, heard) < GOOD
