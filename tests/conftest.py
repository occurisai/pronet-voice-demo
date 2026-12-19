import pytest

from bank.mock import MockBank
from server import build_orchestrator

# Dummy customers from bank/accounts.json
AYESHA, AYESHA_PIN = "03000000001", "4821"
BILAL, BILAL_PIN = "03000000002", "7305"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("CLAUDE_ENGINE_ENABLED", "ANTHROPIC_API_KEY", "MOCK_BANK_DOWN", "BANK_NAME", "AGENT_NAME", "NUMBER_STYLE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def bank():
    return MockBank()


@pytest.fixture
def agent(bank):
    return build_orchestrator(bank)
