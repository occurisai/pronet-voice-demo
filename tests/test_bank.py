from concurrent.futures import ThreadPoolExecutor

import pytest

from bank.base import AccessDenied, BankUnavailable, PinLocked, SessionExpired, WrongPin
from bank.mock import MockBank

from .conftest import AYESHA, AYESHA_PIN, BILAL, BILAL_PIN, card_status, tickets

OPERATIONS = [
    lambda b, token, account: b.get_balance(token, account),
    lambda b, token, account: b.list_transactions(token, account),
    lambda b, token, account: b.block_card(token, account, "key"),
    lambda b, token, account: b.create_ticket(token, account, "help", "key"),
]


def test_pins_are_stored_hashed(bank):
    rows = bank._db.execute("SELECT * FROM customers").fetchall()
    assert all("pin" not in row.keys() and len(row["pin_hash"]) == 64 for row in rows)


def test_second_account_of_the_same_customer_is_allowed(bank):
    grant = bank.verify_pin("03000000006", "5182")
    assert [a.kind for a in grant.accounts] == ["current", "savings"]
    assert all(bank.get_balance(grant.token, a.number) > 0 for a in grant.accounts)


@pytest.mark.parametrize("operation", OPERATIONS)
def test_other_customers_account_is_refused(bank, operation):
    ayesha, bilal = bank.verify_pin(AYESHA, AYESHA_PIN), bank.verify_pin(BILAL, BILAL_PIN)
    with pytest.raises(AccessDenied):
        operation(bank, ayesha.token, bilal.account)
    assert card_status(bank, BILAL) == "active" and not tickets(bank)


@pytest.mark.parametrize("operation", OPERATIONS)
def test_made_up_or_expired_token_is_refused(bank, operation):
    grant = bank.verify_pin(AYESHA, AYESHA_PIN)
    with pytest.raises(SessionExpired):
        operation(bank, "made-up", grant.account)
    bank.session_seconds = 0
    expired = bank.verify_pin(AYESHA, AYESHA_PIN)
    with pytest.raises(SessionExpired):
        operation(bank, expired.token, expired.account)


@pytest.mark.parametrize("operation", OPERATIONS)
def test_outage_stops_every_operation(bank, operation):
    grant = bank.verify_pin(AYESHA, AYESHA_PIN)
    bank.outage = True
    with pytest.raises(BankUnavailable):
        operation(bank, grant.token, grant.account)


def test_outage_does_not_use_up_a_pin_try(bank):
    bank.outage = True
    for _ in range(5):
        with pytest.raises(BankUnavailable):
            bank.verify_pin(AYESHA, "0000")
    bank.outage = False
    assert bank.verify_pin(AYESHA, AYESHA_PIN)


def test_unknown_number_looks_like_a_customer_with_a_wrong_pin(bank):
    def answers(number):
        seen = []
        for _ in range(4):
            with pytest.raises((WrongPin, PinLocked)) as e:
                bank.verify_pin(number, "0000")
            seen.append((e.type, getattr(e.value, "tries_left", None)))
        return seen
    assert answers("03999999999") == answers(AYESHA)


def test_parallel_guesses_get_only_three_tries(bank):
    def guess(_):
        try:
            bank.verify_pin(AYESHA, "0000")
        except (WrongPin, PinLocked) as e:
            return type(e)
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(guess, range(8))).count(WrongPin) == 2
    with pytest.raises(PinLocked):
        bank.verify_pin(AYESHA, AYESHA_PIN)


def test_block_card_is_idempotent(bank):
    grant = bank.verify_pin(AYESHA, AYESHA_PIN)
    first = bank.block_card(grant.token, grant.account, "key-1")
    assert bank.block_card(grant.token, grant.account, "key-1") == first
    assert bank.block_card(grant.token, grant.account, "key-2") == first  # already blocked, same reference


def test_create_ticket(bank):
    grant = bank.verify_pin(AYESHA, AYESHA_PIN)
    reference = bank.create_ticket(grant.token, grant.account, "help", "key-1")
    assert tickets(bank) == [(reference, "help")]


def test_retried_ticket_is_created_once(bank):
    grant = bank.verify_pin(AYESHA, AYESHA_PIN)
    first = bank.create_ticket(grant.token, grant.account, "help", "key-1")
    assert bank.create_ticket(grant.token, grant.account, "help", "key-1") == first
    assert tickets(bank) == [(first, "help")]
    second = bank.create_ticket(grant.token, grant.account, "help", "key-2")
    assert second != first and len(tickets(bank)) == 2


def test_changes_do_not_leak_between_banks(bank):
    grant = bank.verify_pin(AYESHA, AYESHA_PIN)
    bank.block_card(grant.token, grant.account, "key")
    assert card_status(bank) == "blocked" and card_status(MockBank()) == "active"
