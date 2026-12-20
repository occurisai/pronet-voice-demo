from pathlib import Path

import pytest

from bank.mock import MockBank
from server import build_orchestrator

SEEDED = {t[0] for t in MockBank()._db.execute("SELECT reference FROM tickets")}
ROOT = Path(__file__).parents[1]

# Made-up customers, see demo-accounts.md
AYESHA, AYESHA_PIN = "03000000001", "4821"
BILAL, BILAL_PIN = "03000000002", "7305"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("CLAUDE_ENGINE_ENABLED", "ANTHROPIC_API_KEY", "MOCK_BANK_DOWN", "BANK_NAME", "AGENT_NAME", "NUMBER_STYLE",
                 "SUPERVISOR_LOGINS", "SESSION_SECRET", "SESSION_HOURS", "LOGIN_TRIES", "LOGIN_PAUSE_MINUTES",
                 "BANK_TIMEOUT_SECONDS", "BANK_FAILURES_TO_OPEN", "BANK_OPEN_SECONDS", "BANK_CALLS_PER_SECOND",
                 "PHONE_PORT", "PHONE_HOST", "PHONE_SILENCE_MS", "PHONE_BARGE_IN", "PHONE_ALLOWED_HOSTS",
                 "BANK", "BANK_URL", "BANK_CA_FILE", "BANK_CERT_FILE", "BANK_KEY_FILE", "BANK_CHANGES", "OPEN_CALL_PAGE",
                 "DEMO_DOMAIN", "REDIS_URL", "CALL_TTL_SECONDS"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def bank():
    return MockBank()


@pytest.fixture
def agent(bank):
    return build_orchestrator(bank)


def card_status(bank, number=AYESHA):
    return bank._one("SELECT cards.status FROM cards JOIN accounts USING (iban) JOIN customers ON customers.id = customer_id"
                     " WHERE phone = ? AND cards.kind = 'debit' ORDER BY cards.id", number)[0]


def tickets(bank):
    return [tuple(row) for row in bank._db.execute("SELECT reference, summary FROM tickets")
            if row[0] not in SEEDED]


def queued(call, reason=None):
    """Sent to a person: waiting in the supervisor's queue, with the agent's bank access gone."""
    reasons = [e["reason"] for e in call.trace if e["event"] == "queued"]
    return call.step == "waiting" and call.grant is None and bool(reasons) and (reason is None or reasons[-1] == reason)
