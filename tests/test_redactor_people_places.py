"""Names outside the bank's list, places and Roman Urdu number spellings (19 December 2026)."""
import pytest

from bank.mock import MockBank
from voice.engines import Barrier, RulesEngine
from voice.redactor import Redactor, find_people_and_places


@pytest.fixture(scope="module")
def redact():
    return Redactor(MockBank().customer_names()).redact


@pytest.mark.parametrize("text, gone", [
    ("my name is Usman Tariq and I want my balance", ["usman", "tariq"]),
    ("main Waqar Hussain bol raha hoon", ["waqar", "hussain"]),
    ("Tahir sahab ka account hai mera", ["tahir"]),
    ("I'm calling for my mother Zahida, she lost her card", ["zahida"]),
    ("card Wah Cantt bhej dein", ["wah", "cantt"]),
    ("mera pata hai makan number 5 gali 3 Samanabad Lahore", ["samanabad", "lahore"]),
    ("میں نسرین بول رہی ہوں", ["نسرین"]),
    ("do lakh pachattar hazar ki transaction thi", ["pachattar", "hazar"]),
])
def test_gone(redact, text, gone):
    out = redact(text)
    assert not [g for g in gone if g in out], out


@pytest.mark.parametrize("text", [
    "mujhe pata hai mera card kahan hai",
    "main bol raha hoon",
    "my mother lost her card",
    "card block kar do",
    "mera balance bata dein",
    "send me a new card",
])
def test_everyday_words_stay(redact, text):
    assert redact(text) == text.lower()


def test_an_address_keeps_the_request_after_it(redact):
    assert redact("my address is Model Town Lahore, send the card there").endswith("send the card there")


def test_requests_are_still_understood_with_names_and_places_removed():
    barrier = Barrier(Redactor(MockBank().customer_names()), RulesEngine())
    for text, intent in [("my name is Usman Tariq and I want my balance", "balance"),
                         ("main Waqar Hussain bol raha hoon, card block karna hai", "card_block"),
                         ("mera naam Sadia Parveen hai naya card Johar Town bhej dein", "replacement_card")]:
        assert barrier.understand(text).result.intent == intent, text


def test_a_place_mark_is_not_a_number_mark():
    assert find_people_and_places("main lahore mein hoon") == "main [PLACE] mein hoon"


@pytest.mark.parametrize("text, gone", [
    ("pin satasi baaees hai", ["baaees"]),
    ("teen lac bayaasi hazaar balance hai", ["bayaasi"]),
    ("This is Adeel Khokhar, I want my transactions", ["adeel"]),
])
def test_found_by_the_second_unseen_set(redact, text, gone):
    out = redact(text)
    assert not [g for g in gone if g in out], out


@pytest.mark.parametrize("text", ["this is ridiculous", "i am worried about my card", "main pareshan hoon"])
def test_a_word_after_this_is_is_only_a_name_next_to_one(redact, text):
    assert "[NAME]" not in redact(text)
