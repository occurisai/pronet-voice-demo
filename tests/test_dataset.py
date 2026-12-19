"""Checks on the made-up bank in demo_bank.sqlite."""
import re
import sqlite3
from collections import Counter

import pytest

from bank.generate import DATABASE, SEED, build
from bank.mock import MockBank

from .conftest import ROOT


@pytest.fixture(scope="module")
def db():
    connection = sqlite3.connect(DATABASE)
    yield connection
    connection.close()


def column(db, query):
    return [row[0] for row in db.execute(query)]


def test_file_matches_the_generator(db):
    assert list(build(":memory:").iterdump()) == list(db.iterdump()), f"run python -m bank.generate (seed {SEED})"


def test_labelled_as_fake(db):
    assert "SYNTHETIC" in column(db, "SELECT notice FROM about")[0]
    assert "All of this is fake" in (ROOT / "demo-accounts.md").read_text(encoding="utf-8")


def test_counts(db):
    assert column(db, "SELECT COUNT(*) FROM customers") == [100]
    assert column(db, "SELECT COUNT(*) FROM (SELECT 1 FROM accounts GROUP BY customer_id HAVING COUNT(*) = 2)") == [20]
    assert column(db, "SELECT COUNT(DISTINCT customer_id) FROM loans") == [30]
    assert set(column(db, "SELECT kind FROM accounts")) == {"current", "savings", "asaan", "salary"}
    assert column(db, "SELECT COUNT(*) FROM accounts WHERE status = 'dormant'") == [5]
    assert column(db, "SELECT COUNT(*) FROM cards WHERE status = 'blocked' AND block_reference IS NOT NULL") == [6]
    assert column(db, "SELECT COUNT(*) FROM cards WHERE kind = 'credit' AND credit_limit > 0")[0] >= 10


def test_every_account_has_one_debit_card(db):
    assert set(column(db, "SELECT COUNT(c.id) FROM accounts a LEFT JOIN cards c ON c.iban = a.iban AND c.kind = 'debit'"
                          " GROUP BY a.iban")) == {1}


def test_ibans_are_well_formed(db):
    ibans = column(db, "SELECT iban FROM accounts")
    for iban in ibans:
        assert re.fullmatch(r"PK\d\dDEMO\d{16}", iban)
        assert int("".join(str(int(ch, 36)) for ch in iban[4:] + iban[:4])) % 97 == 1
    assert len({iban[-4:] for iban in ibans[:11]}) == 11  # demo customers are told apart by the last four digits


def test_balances_equal_the_transactions_and_never_go_negative(db):
    for iban, balance in db.execute("SELECT iban, balance FROM accounts").fetchall():
        total = 0
        for amount in column(db, f"SELECT amount FROM transactions WHERE iban = '{iban}' ORDER BY date, id"):
            total += amount
            assert total >= 0
        assert total == balance


def test_active_accounts_cover_six_months(db):
    for first, last in db.execute("SELECT MIN(date), MAX(date) FROM transactions JOIN accounts USING (iban)"
                                  " WHERE status = 'active' GROUP BY iban"):
        assert first == "2026-06-18" and "2026-12-01" <= last <= "2026-12-18"


def test_identities_cannot_belong_to_anyone(db):
    cnics, phones = column(db, "SELECT cnic FROM customers"), column(db, "SELECT phone FROM customers")
    assert len(set(cnics)) == len(set(phones)) == 100
    assert all(re.fullmatch(r"00000-0000\d{3}-\d", c) for c in cnics)  # real CNICs never start with 0
    assert all(re.fullmatch(r"030000000\d\d|03000000100", p) for p in phones)


def test_loan_installments_are_paid_from_the_account(db):
    paid = Counter(column(db, "SELECT l.id FROM loans l JOIN transactions t ON t.iban = l.iban AND t.kind = l.kind"
                              " AND t.amount = -l.installment"))
    assert len(paid) == 30 and min(paid.values()) >= 5


def test_demo_accounts_list_is_right(db):
    rows = re.findall(r"^\| (03\d{9}) \| (\d{4}) \| ([A-Za-z ]+), ([A-Za-z]+) \|",
                      (ROOT / "demo-accounts.md").read_text(encoding="utf-8"), re.M)
    assert len(rows) == 10
    bank = MockBank()
    for phone, pin, name, city in rows:
        assert bank.verify_pin(phone, pin).accounts
        assert db.execute("SELECT name, city FROM customers WHERE phone = ?", (phone,)).fetchone() == (name, city)
