"""The real-bank adapter (bank/http.py) against the demo gateway, over real mutual TLS on localhost."""
import socket
import ssl
import threading
import time

import pytest
import uvicorn

from bank.base import BankUnavailable, PinLocked, SessionExpired, WrongPin
from bank.gateway_demo import create_gateway
from bank.http import HttpBank
from bank.mock import MockBank
from evals.http_gateway import authority, issue
from server import build_orchestrator

from .conftest import AYESHA, AYESHA_PIN, card_status, queued
from .test_calls import reply


@pytest.fixture(scope="module")
def certs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("certs")
    authority(folder, "bank-ca")
    authority(folder, "rogue-ca")
    issue(folder, "bank-ca", "gateway", "DNS:localhost,IP:127.0.0.1")
    issue(folder, "bank-ca", "agent")
    issue(folder, "rogue-ca", "intruder")
    issue(folder, "rogue-ca", "fake-gateway", "DNS:localhost,IP:127.0.0.1")
    return folder


def serve(app, certs, cert="gateway"):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error",
                                           ssl_certfile=str(certs / f"{cert}.pem"), ssl_keyfile=str(certs / f"{cert}-key.pem"),
                                           ssl_ca_certs=str(certs / "bank-ca.pem"), ssl_cert_reqs=ssl.CERT_REQUIRED))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    return server, f"https://127.0.0.1:{port}"


@pytest.fixture(scope="module")
def gateway(certs):
    bank = MockBank()
    server, url = serve(create_gateway(bank), certs)
    yield bank, url
    server.should_exit = True


def client(certs, url, who="agent", trust="bank-ca", changes=True):
    return HttpBank(url, str(certs / f"{trust}.pem"), str(certs / f"{who}.pem"), str(certs / f"{who}-key.pem"), changes)


def test_a_whole_call_through_the_real_adapter(certs, gateway):
    bank, url = gateway
    agent = build_orchestrator(client(certs, url))
    call, _ = agent.start(AYESHA)
    list(agent.turn(call, "what is my balance"))
    answer = reply(agent.keypad(call, AYESHA_PIN))
    assert f"{bank.get_balance(bank.verify_pin(AYESHA, AYESHA_PIN).token, call.grant.account):,}".replace(",", "") \
        in answer.replace(",", "")


def test_block_and_ticket_with_retry_keys(certs, gateway):
    bank, url = gateway
    http = client(certs, url)
    grant = http.verify_pin(AYESHA, AYESHA_PIN)
    first = http.block_card(grant.token, grant.account, "key-1")
    assert http.block_card(grant.token, grant.account, "key-1") == first and card_status(bank) == "blocked"
    ticket = http.create_ticket(grant.token, grant.account, "replacement card", "key-9")
    assert http.create_ticket(grant.token, grant.account, "replacement card", "key-9") == ticket


def test_refusals_map_to_what_the_agent_understands(certs, gateway):
    _, url = gateway
    http = client(certs, url)
    with pytest.raises(WrongPin) as wrong:
        http.verify_pin("03000000003", "0000")
    assert wrong.value.tries_left >= 1
    with pytest.raises(SessionExpired):
        http.get_balance("not-a-token", "PK00")
    for _ in range(5):
        try:
            http.verify_pin("03000000007", "0000")
        except WrongPin:
            pass
        except PinLocked:
            break
    with pytest.raises(PinLocked):
        http.verify_pin("03000000007", "0000")


def test_read_only_until_changes_are_switched_on(certs, gateway):
    bank, url = gateway
    http = client(certs, url, changes=False)
    grant = http.verify_pin("03000000002", bank and __import__("bank.generate", fromlist=["PERSONAS"]).PERSONAS[1]["pin"])
    with pytest.raises(BankUnavailable):
        http.block_card(grant.token, grant.account, "key")
    assert http.get_balance(grant.token, grant.account) >= 0


def test_no_client_certificate_from_the_bank_no_connection(certs, gateway):
    _, url = gateway
    with pytest.raises(BankUnavailable):
        client(certs, url, who="intruder").verify_pin(AYESHA, AYESHA_PIN)


def test_a_gateway_with_someone_elses_certificate_is_not_trusted(certs):
    server, url = serve(create_gateway(MockBank()), certs, cert="fake-gateway")
    try:
        with pytest.raises(BankUnavailable):
            client(certs, url).verify_pin(AYESHA, AYESHA_PIN)
    finally:
        server.should_exit = True


def test_a_bank_that_is_down_sends_the_caller_to_a_person(certs):
    server, url = serve(create_gateway(MockBank(outage=True)), certs)
    try:
        agent = build_orchestrator(client(certs, url))
        call, _ = agent.start(AYESHA)
        list(agent.turn(call, "what is my balance"))
        answer = reply(agent.keypad(call, AYESHA_PIN))
        assert "Rs" not in answer and queued(call, "bank_down")
    finally:
        server.should_exit = True


def test_settings_must_be_complete_and_https(monkeypatch):
    monkeypatch.setenv("BANK_URL", "http://bank")
    for name in ("BANK_CA_FILE", "BANK_CERT_FILE", "BANK_KEY_FILE"):
        monkeypatch.setenv(name, "x.pem")
    with pytest.raises(ValueError, match="https"):
        HttpBank.from_env()
    monkeypatch.delenv("BANK_KEY_FILE")
    with pytest.raises(ValueError, match="BANK_KEY_FILE"):
        HttpBank.from_env()
