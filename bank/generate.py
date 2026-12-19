"""Builds demo_bank.sqlite: 100 made-up customers of a made-up bank.

    python -m bank.generate

EVERYTHING HERE IS FAKE. No real person, account or transaction was used. The same seed always
gives the same data. Fake on purpose: CNICs start with 00000, phone numbers are 03000000001 to
03000000100, and the bank code in every IBAN is DEMO.
"""
from __future__ import annotations

import hashlib
import random
import sqlite3
from datetime import date, timedelta
from itertools import accumulate
from pathlib import Path

DATABASE = Path(__file__).with_name("demo_bank.sqlite")
SEED = 2026
START, END = date(2026, 6, 19), date(2026, 12, 18)
NOTICE = "SYNTHETIC DEMO DATA. Every customer, account, card, loan and transaction is made up."

SCHEMA = """
CREATE TABLE about (notice TEXT NOT NULL);
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_ur TEXT NOT NULL, city TEXT NOT NULL,
    cnic TEXT NOT NULL UNIQUE, phone TEXT NOT NULL UNIQUE, pin_salt TEXT NOT NULL, pin_hash TEXT NOT NULL);
CREATE TABLE accounts (iban TEXT PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers, kind TEXT NOT NULL,
    status TEXT NOT NULL, balance INTEGER NOT NULL);
CREATE TABLE cards (id INTEGER PRIMARY KEY, iban TEXT NOT NULL REFERENCES accounts, kind TEXT NOT NULL,
    last4 TEXT NOT NULL, status TEXT NOT NULL, expiry TEXT NOT NULL, credit_limit INTEGER, block_reference TEXT);
CREATE TABLE transactions (id INTEGER PRIMARY KEY, iban TEXT NOT NULL REFERENCES accounts, date TEXT NOT NULL,
    kind TEXT NOT NULL, description TEXT NOT NULL, description_ur TEXT NOT NULL, description_roman TEXT NOT NULL,
    amount INTEGER NOT NULL);
CREATE INDEX transactions_by_account ON transactions (iban, date);
CREATE TABLE loans (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers,
    iban TEXT NOT NULL REFERENCES accounts, kind TEXT NOT NULL, principal INTEGER NOT NULL,
    installment INTEGER NOT NULL, months_left INTEGER NOT NULL, next_due TEXT NOT NULL);
CREATE TABLE problems (id INTEGER PRIMARY KEY, iban TEXT NOT NULL REFERENCES accounts, kind TEXT NOT NULL,
    date TEXT NOT NULL, place TEXT NOT NULL, amount INTEGER NOT NULL);
CREATE TABLE tickets (reference TEXT PRIMARY KEY, iban TEXT NOT NULL REFERENCES accounts, summary TEXT NOT NULL,
    status TEXT NOT NULL, opened TEXT NOT NULL);
CREATE TABLE card_blocks (iban TEXT NOT NULL REFERENCES accounts, date TEXT NOT NULL);
"""

WOMEN = """Ayesha عائشہ|Zainab زینب|Mehwish مہوش|Nadia نادیہ|Rabia رابعہ|Fatima فاطمہ|Maryam مریم|Hira حرا|Sadia سعدیہ
Amna آمنہ|Khadija خدیجہ|Saima صائمہ|Bushra بشریٰ|Farah فرح|Sidra سدرہ|Iqra اقرا|Samina ثمینہ|Uzma عظمیٰ|Nimra نمرہ
Anum انعم|Lubna لبنیٰ|Shazia شازیہ|Humaira حمیرا|Kinza کنزہ|Rukhsana رخسانہ"""
MEN = """Bilal بلال|Hamza حمزہ|Kamran کامران|Imran عمران|Faisal فیصل|Asad اسد|Danish دانش|Fahad فہد|Waqas وقاص
Junaid جنید|Adnan عدنان|Shahzad شہزاد|Tariq طارق|Naveed نوید|Saqib ثاقب|Zeeshan ذیشان|Kashif کاشف|Umair عمیر|Salman سلمان
Yasir یاسر|Haris حارث|Atif عاطف|Nabeel نبیل|Rashid راشد|Waleed ولید"""
FAMILIES = """Khan خان|Ahmed احمد|Qureshi قریشی|Malik ملک|Siddiqui صدیقی|Raza رضا|Chaudhry چوہدری|Sheikh شیخ|Mirza مرزا
Hussain حسین|Ansari انصاری|Abbasi عباسی|Bhatti بھٹی|Awan اعوان|Baig بیگ|Bukhari بخاری|Cheema چیمہ|Farooqi فاروقی
Gondal گوندل|Hashmi ہاشمی|Javed جاوید|Khokhar کھوکھر|Lodhi لودھی|Memon میمن|Niazi نیازی"""

# English, Urdu, Roman Urdu
WORDS = {
    "opening": ("Opening balance", "ابتدائی بیلنس", "ibtidai balance"),
    "salary": ("Salary", "تنخواہ", "tankhwah"),
    "wages": ("Raast transfer, wages", "راست سے اجرت", "Raast se ujrat"),
    "profit": ("Profit on savings", "بچت پر منافع", "bachat par munafa"),
    "raast_in": ("Raast transfer in", "راست ٹرانسفر موصول", "Raast transfer mosool"),
    "ibft_in": ("IBFT transfer in", "آئی بی ایف ٹی ٹرانسفر موصول", "IBFT transfer mosool"),
    "raast_out": ("Raast transfer", "راست ٹرانسفر", "Raast transfer"),
    "ibft_out": ("IBFT transfer", "آئی بی ایف ٹی ٹرانسفر", "IBFT transfer"),
    "atm": ("ATM withdrawal", "اے ٹی ایم وڈرال", "ATM withdrawal"),
    "rent": ("House rent", "مکان کا کرایہ", "makaan ka kiraya"),
    "school": ("School fees", "اسکول کی فیس", "school ki fees"),
    "fuel": ("Fuel", "پیٹرول", "petrol"),
    "grocery": ("Grocery store", "کریانہ اسٹور", "kiryana store"),
    "daraz": ("Daraz shopping", "دراز شاپنگ", "Daraz shopping"),
    "foodpanda": ("Foodpanda order", "فوڈ پانڈا آرڈر", "Foodpanda order"),
    "jazz": ("Jazz mobile load", "جاز موبائل لوڈ", "Jazz mobile load"),
    "zong": ("Zong mobile load", "زونگ موبائل لوڈ", "Zong mobile load"),
    "telenor": ("Telenor mobile load", "ٹیلی نار موبائل لوڈ", "Telenor mobile load"),
    "ufone": ("Ufone mobile load", "یوفون موبائل لوڈ", "Ufone mobile load"),
    "kelectric": ("K-Electric bill", "کے الیکٹرک کا بل", "K-Electric ka bill"),
    "lesco": ("LESCO bill", "لیسکو کا بل", "LESCO ka bill"),
    "iesco": ("IESCO bill", "آئیسکو کا بل", "IESCO ka bill"),
    "ssgc": ("SSGC gas bill", "سوئی سدرن گیس کا بل", "SSGC gas ka bill"),
    "sngpl": ("SNGPL gas bill", "سوئی ناردرن گیس کا بل", "SNGPL gas ka bill"),
    "ptcl": ("PTCL bill", "پی ٹی سی ایل کا بل", "PTCL ka bill"),
    "car_loan": ("Car loan installment", "گاڑی کے قرض کی قسط", "gaari ke qarz ki qist"),
    "house_loan": ("House loan installment", "گھر کے قرض کی قسط", "ghar ke qarz ki qist"),
    "personal_loan": ("Personal loan installment", "ذاتی قرض کی قسط", "zaati qarz ki qist"),
}
CITIES = {"Karachi": ("kelectric", "ssgc"), "Lahore": ("lesco", "sngpl"), "Kasur": ("lesco", "sngpl"),
          "Islamabad": ("iesco", "sngpl"), "Rawalpindi": ("iesco", "sngpl"), "Jhelum": ("iesco", "sngpl")}

# Spending that varies with income, and the step its amounts are rounded to
EVERYDAY = {"atm": 500, "grocery": 5, "fuel": 100, "daraz": 1, "raast_out": 500, "ibft_out": 500}

# The people in demo-accounts.md. `last` replaces their newest transactions, as (date, kind, amount).
PERSONAS = [
    dict(name="Ayesha Khan", pin="4821", city="Karachi", kinds=["salary"], income=145000, balance=184250, last4="9013",
         last=[("2026-12-09", "kelectric", -11885), ("2026-12-14", "atm", -10000), ("2026-12-17", "jazz", -1000)]),
    dict(name="Bilal Ahmed", pin="7305", city="Lahore", kinds=["current"], income=90000, balance=52900, last4="9024"),
    dict(name="Hamza Qureshi", pin="1968", city="Rawalpindi", kinds=["asaan"], income=38000, balance=9475, last4="9035",
         last=[("2026-12-14", "grocery", -1830), ("2026-12-16", "atm", -3000), ("2026-12-17", "jazz", -200)]),
    dict(name="Zainab Malik", pin="6240", city="Islamabad", kinds=["savings"], income=400000, balance=12847300,
         last4="9046"),
    dict(name="Kamran Siddiqui", pin="3517", city="Karachi", kinds=["current"], income=80000, balance=26380,
         last4="9057",
         last=[("2026-12-12", "ssgc", -1084), ("2026-12-14", "grocery", -3560), ("2026-12-16", "atm", -5000)]),
    dict(name="Mehwish Raza", pin="5182", city="Lahore", kinds=["current", "savings"], income=210000, balance=137600,
         last4="9068"),
    dict(name="Imran Chaudhry", pin="2746", city="Lahore", kinds=["salary"], income=230000, balance=318450, last4="9079",
         loan="car_loan", last=[("2026-12-10", "car_loan", None), ("2026-12-13", "fuel", -6200),
                                ("2026-12-16", "lesco", -18340)]),
    dict(name="Nadia Sheikh", pin="8093", city="Kasur", kinds=["savings"], income=0, balance=41200, last4="9081"),
    dict(name="Faisal Mirza", pin="6471", city="Islamabad", kinds=["current"], income=180000, balance=264900,
         last4="9092", last=[("2026-12-11", "ibft_in", 85000), ("2026-12-15", "raast_out", -20000),
                             ("2026-12-18", "raast_in", 42500)]),
    dict(name="Rabia Hussain", pin="9356", city="Karachi", kinds=["salary"], income=165000, balance=73820, last4="9104",
         credit_limit=300000, last=[("2026-12-12", "foodpanda", -1850), ("2026-12-15", "daraz", -7499),
                                    ("2026-12-17", "foodpanda", -2240)]),
]


def hash_pin(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 100_000).hex()


def iban(number: int) -> str:
    """A valid check digit for the made-up bank code DEMO."""
    body = f"DEMO{number:016}"
    digits = "".join(str(int(ch, 36)) for ch in f"{body}PK00")
    return f"PK{98 - int(digits) % 97:02}{body}"


def _names(text: str) -> list[tuple[str, str]]:
    return [tuple(pair.split()) for pair in text.replace("\n", "|").split("|")]


def _months() -> list[date]:
    return [date(2026, m, 1) for m in range(START.month, END.month + 1)]


def _history(rng: random.Random, kind: str, income: int, city: str, loan: tuple[str, int] | None) -> list[tuple]:
    """(date, kind, amount) for six months."""
    rows: list[tuple[date, str, int]] = []
    sim = rng.choice(["jazz", "zong", "telenor", "ufone"])
    power, gas = CITIES[city]
    renting, schooling = rng.random() < 0.5, rng.random() < 0.5

    def add(month: date, day: int, what: str, amount: float, step: int = 1) -> None:
        when = month + timedelta(days=day - 1)
        if START <= when <= END:
            rows.append((when, what, round(amount / step) * step))

    def some(month: date, times: int, what: str, low: float, high: float, step: int = 1) -> None:
        for _ in range(times):
            add(month, rng.randint(1, 28), what, -rng.uniform(low, high), step)

    for month in _months():
        if kind == "savings":
            add(month, 3, rng.choice(["raast_in", "ibft_in"]), income * rng.uniform(0.2, 0.3), 500)
            add(month, 28, "profit", income * 0.02)
            some(month, 1, "atm", income * 0.05, income * 0.1, 500)
            some(month, rng.randint(0, 1), "raast_out", income * 0.05, income * 0.1, 500)
            continue
        if kind == "asaan":
            for day in (4, 18):
                add(month, day, "wages", income * rng.uniform(0.47, 0.53), 100)
        elif kind == "salary":
            add(month, 1, "salary", income)
        else:
            add(month, 2, "ibft_in", income * rng.uniform(0.6, 0.75), 500)
            add(month, 17, "raast_in", income * rng.uniform(0.25, 0.4), 500)
        summer = 1.5 if month.month in (6, 7, 8) else 1.0
        add(month, rng.randint(8, 12), power, -income * rng.uniform(0.035, 0.05) * summer)
        add(month, rng.randint(13, 18), gas, -income * rng.uniform(0.008, 0.018))
        if renting:
            add(month, 5, "rent", -income * 0.2, 500)
        if schooling:
            add(month, 7, "school", -income * 0.1, 100)
        if loan:
            add(month, 10, loan[0], -loan[1])
        if kind != "asaan":
            add(month, 15, "ptcl", -rng.choice([2750, 3300, 4150]))
            some(month, rng.randint(1, 2), "daraz", income * 0.008, income * 0.04)
            some(month, rng.randint(1, 4), "foodpanda", 750, 3200, 10)
            some(month, rng.randint(2, 4), "fuel", income * 0.015, income * 0.03, 100)
        some(month, rng.randint(1, 2), "atm", income * 0.05, income * 0.1, 500)
        some(month, rng.randint(1, 3), sim, 200, 1500, 50)
        some(month, rng.randint(2, 3), "grocery", income * 0.02, income * 0.05, 5)
        some(month, rng.randint(0, 2), rng.choice(["raast_out", "ibft_out"]), income * 0.03, income * 0.08, 500)
    if kind != "savings":
        # Stretch everyday spending so about 92% of the income is used, as in a normal household.
        everyday = sum(-a for _, what, a in rows if what in EVERYDAY)
        spent, earned = sum(-a for *_, a in rows if a < 0), sum(a for *_, a in rows if a > 0)
        stretch = max(0.5, min(3.0, 1 + (0.92 * earned - spent) / everyday))
        rows = [(when, what, round(a * stretch / EVERYDAY[what]) * EVERYDAY[what] if what in EVERYDAY else a)
                for when, what, a in rows]
    return sorted(rows)


def _lowest(rows: list[tuple]) -> int:
    return min(accumulate((r[2] for r in rows), initial=0))


def build(path: Path | str = DATABASE) -> sqlite3.Connection:
    rng = random.Random(SEED)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.execute("INSERT INTO about VALUES (?)", (NOTICE,))

    women, men, families = _names(WOMEN), _names(MEN), _names(FAMILIES)
    urdu = dict(women + men + families)
    female = {name for name, _ in women}
    people = [p["name"] for p in PERSONAS]
    others = [f"{first} {family}" for first, _ in women + men for family, _ in families]
    people += rng.sample([n for n in others if n not in people], 100 - len(people))
    last4s = iter(rng.sample([n for n in range(1000, 9000)], 400))
    borrowers = {7, *rng.sample(range(11, 101), 29)}
    second_account = {6, *rng.sample(range(11, 101), 19)}
    dormant = {8, *rng.sample(sorted(set(range(11, 101)) - borrowers), 4)}
    blocked = {5, *rng.sample(range(11, 101), 5)}

    for number, name in enumerate(people, 1):
        persona = PERSONAS[number - 1] if number <= len(PERSONAS) else {}
        first, family = name.split()
        city = persona.get("city") or rng.choice(list(CITIES))
        pin, salt = persona.get("pin") or f"{rng.randrange(10000):04}", f"{rng.getrandbits(128):032x}"
        gender = rng.choice("2468" if first in female else "13579")  # the last CNIC digit is even for women
        db.execute("INSERT INTO customers VALUES (?,?,?,?,?,?,?,?)", (
            number, name, f"{urdu[first]} {urdu[family]}", city, f"00000-{number:07}-{gender}",
            f"0300{number:07}", salt, hash_pin(pin, salt)))

        kinds = persona.get("kinds") or [rng.choices(["salary", "current", "savings", "asaan"], [40, 25, 15, 20])[0]]
        if number in borrowers and kinds[0] in ("savings", "asaan"):
            kinds = ["salary"]
        if number in second_account and len(kinds) == 1:
            kinds = [kinds[0], "current" if kinds[0] == "savings" else "savings"]
        income = persona.get("income") or (
            rng.randrange(28000, 45000, 500) if kinds[0] == "asaan" else rng.choice(
                [rng.randrange(50000, 120000, 1000), rng.randrange(100000, 260000, 5000),
                 rng.randrange(250000, 600000, 10000)]))

        for position, kind in enumerate(kinds):
            account = iban(990100001714 if number == 1 else 10**11 + number * 10**7 + rng.randrange(10**6) * 10 + position)
            loan = None
            if number in borrowers and position == 0:
                what = persona.get("loan") or rng.choice(["car_loan", "house_loan", "personal_loan"])
                months_left = rng.randint(6, 84 if what == "house_loan" else 42)
                loan = (what, round(income * rng.uniform(0.1, 0.16) / 50) * 50)

            if number in dormant and position == 0:
                rows = [(date(2025, 2, 3), "atm", -5000), (date(2025, 3, 12), "raast_in", 8000)]
                opened, status = date(2025, 1, 2), "dormant"
            else:
                rows = _history(rng, kind, income, city, loan)
                opened, status = START - timedelta(days=1), "active"
            last = [(date.fromisoformat(d), k, a if a is not None else -loan[1]) for d, k, a in persona.get("last", [])]
            if last:
                bills = {k for _, k, _ in last if k in ("kelectric", "lesco", "ssgc", "car_loan")}
                rows = [r for r in rows if r[0] < last[0][0] and not (r[1] in bills and r[0].month == END.month)] + last

            opening = -_lowest(rows) + rng.randrange(2000, max(income, 20000))
            target = persona.get("balance") if position == 0 else None
            if target is not None:
                opening = target - sum(r[2] for r in rows)
                spare = opening + _lowest(rows)
                if spare < 0:  # too much was saved to end at this balance, so some was sent elsewhere
                    totals = list(accumulate(r[2] for r in rows))
                    recovered = 1 + max(i for i, total in enumerate(totals) if opening + total < 0)
                    rows.insert(recovered + 1, (rows[recovered][0], "ibft_out", spare - 1500))
                    opening -= spare - 1500
            rows.insert(0, (opened, "opening", opening))
            assert _lowest(rows) == 0 and opening > 0, f"account {number} is overdrawn"

            db.execute("INSERT INTO accounts VALUES (?,?,?,?,?)",
                       (account, number, kind, status, sum(r[2] for r in rows)))
            db.executemany("INSERT INTO transactions (iban, date, kind, description, description_ur, description_roman,"
                           " amount) VALUES (?,?,?,?,?,?,?)",
                           [(account, when.isoformat(), what, *WORDS[what], amount) for when, what, amount in rows])
            if loan:
                db.execute("INSERT INTO loans (customer_id, iban, kind, principal, installment, months_left, next_due)"
                           " VALUES (?,?,?,?,?,?,?)",
                           (number, account, loan[0], loan[1] * (months_left + rng.randint(6, 18)), loan[1], months_left,
                            "2027-01-10"))
            is_blocked = number in blocked and position == 0
            debit = persona["last4"] if persona and position == 0 else str(next(last4s))
            card = "INSERT INTO cards (iban, kind, last4, status, expiry, credit_limit, block_reference) VALUES (?,?,?,?,?,?,?)"
            db.execute(card, (account, "debit", debit, "blocked" if is_blocked else "active",
                              f"{rng.randint(2027, 2031)}-{rng.randint(1, 12):02}", None,
                              f"CB{number:02X}-{rng.getrandbits(16):04X}" if is_blocked else None))
            limit = persona.get("credit_limit") or (not persona and position == 0 and income >= 100000
                                                    and rng.random() < 0.4 and round(income * 2 / 50000) * 50000)
            if limit and position == 0:
                db.execute(card, (account, "credit", str(next(last4s)), "active",
                                  f"{rng.randint(2027, 2031)}-{rng.randint(1, 12):02}", limit, None))
    _background(db)
    db.commit()
    return db


def _background(db: sqlite3.Connection) -> None:
    """Recent problems, requests and card blocks, with a generator of their own so that the rest stays the same."""
    rng = random.Random(SEED + 1)
    main = dict(db.execute("SELECT customer_id, iban FROM accounts GROUP BY customer_id HAVING MIN(rowid)"))
    balance = dict(db.execute("SELECT iban, balance FROM accounts"))
    problem = "INSERT INTO problems (iban, kind, date, place, amount) VALUES (?, ?, ?, ?, ?)"
    ticket = "INSERT INTO tickets VALUES (?, ?, ?, ?, ?)"
    db.execute(problem, (main[10], "declined_funds", "2026-12-18", "Daraz", 89999))  # Rabia
    db.execute(problem, (main[9], "transfer_failed", "2026-12-18", "Demo Bank Two", 25000))  # Faisal
    db.execute(ticket, ("TK4D-91C2", main[2], "replacement card", "open", "2026-12-12"))  # Bilal
    db.execute(ticket, ("TK7A-20B5", main[4], "wrong charge", "open", "2026-12-15"))  # Zainab
    for number in range(11, 101):
        when = (END - timedelta(days=rng.randint(0, 6))).isoformat()
        kind = rng.choice(["declined_funds", "declined_limit", "transfer_failed", "", "", ""])
        if kind:
            amount = balance[main[number]] + 5000 if kind == "declined_funds" else rng.randrange(5000, 60000, 500)
            place = "Demo Bank Two" if kind == "transfer_failed" else rng.choice(["Daraz", "Imtiaz Store", "PSO pump"])
            db.execute(problem, (main[number], kind, when, place, amount))
        elif rng.random() < 0.4:
            db.execute(ticket, (f"TK{number:02X}-{rng.getrandbits(16):04X}", main[number],
                                rng.choice(["replacement card", "wrong charge"]), rng.choice(["open", "sent"]), when))
    for (iban,) in db.execute("SELECT iban FROM cards WHERE kind = 'debit' AND status = 'blocked' ORDER BY id").fetchall():
        db.execute("INSERT INTO card_blocks VALUES (?, ?)", (iban, (END - timedelta(days=rng.randint(1, 9))).isoformat()))


if __name__ == "__main__":
    DATABASE.unlink(missing_ok=True)
    built = build()
    for table in ("customers", "accounts", "cards", "transactions", "loans", "problems", "tickets"):
        print(table, built.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    built.close()
