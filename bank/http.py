"""A core banking adapter over HTTPS with mutual TLS. The API it calls is a proposal in bank/CONTRACT.md: until Pronet
names the bank and its middleware, it is what we ask a bank to offer, or what a thin service in front of its core offers.

    BANK_URL=https://bank-gateway.example:8443
    BANK_CA_FILE=certs/bank-ca.pem         # the bank's certificate authority, so only the real bank is trusted
    BANK_CERT_FILE=certs/agent.pem         # our certificate, issued by the bank
    BANK_KEY_FILE=certs/agent-key.pem      # its private key. Never commit it
    BANK_CHANGES=0                         # 1 lets the agent block cards and open tickets. Read-only until then

PINs go in a request body over mutual TLS, to the bank's own PIN service, and are never kept or logged here.
Tokens come from the bank, last minutes, and cover one customer's accounts. The guard in front (bank/guard.py) adds
the timeout, the circuit breaker and the rate limit; the client timeout here is a second line.
"""
from __future__ import annotations

import os
import ssl

import httpx

from .base import (Account, AccessDenied, Background, BankUnavailable, CardBlock, Grant, PinLocked, Problem,
                   SessionExpired, Ticket, Transaction, WrongPin)


class HttpBank:
    def __init__(self, url: str, ca_file: str, cert_file: str, key_file: str, changes: bool = False,
                 timeout: float = 5, transport: httpx.BaseTransport | None = None):
        self.changes = changes
        tls = ssl.create_default_context(cafile=ca_file)  # only the bank's own certificate authority
        tls.load_cert_chain(cert_file, key_file)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        self._http = httpx.Client(base_url=url, verify=tls, timeout=timeout, transport=transport, follow_redirects=False)

    @classmethod
    def from_env(cls) -> HttpBank:
        missing = [n for n in ("BANK_URL", "BANK_CA_FILE", "BANK_CERT_FILE", "BANK_KEY_FILE") if not os.getenv(n)]
        if missing:
            raise ValueError(f"set {', '.join(missing)} in .env for the real bank")
        if not os.environ["BANK_URL"].startswith("https://"):
            raise ValueError("BANK_URL must be https")
        return cls(os.environ["BANK_URL"], os.environ["BANK_CA_FILE"], os.environ["BANK_CERT_FILE"],
                   os.environ["BANK_KEY_FILE"], os.getenv("BANK_CHANGES") == "1",
                   float(os.getenv("BANK_TIMEOUT_SECONDS") or 3) + 1)

    def customer_names(self) -> list[str]:
        """A real bank won't hand over every customer's name, so the redactor gets the common Pakistani names it knows
        (voice/lexicon.txt), in Roman letters, as its list. Its phrases ("mera naam ...") still apply on top."""
        from voice.redactor import lexicon
        return sorted(n for n in lexicon()["names"] if n.isascii())

    # ---- operations

    def verify_pin(self, caller_number: str, pin: str) -> Grant:
        body = self._send("POST", "/v1/pin-checks", json={"caller_number": caller_number, "pin": pin})
        return Grant(body["token"], tuple(Account(a["number"], a["kind"], a.get("dormant", False)) for a in body["accounts"]),
                     body["card_last4"])

    def get_balance(self, token: str, account: str) -> int:
        return int(self._send("GET", f"/v1/accounts/{account}/balance", token=token)["balance"])

    def list_transactions(self, token: str, account: str, limit: int = 3) -> list[Transaction]:
        body = self._send("GET", f"/v1/accounts/{account}/transactions", token=token, params={"limit": limit})
        return [Transaction(t["date"], t["description"], t.get("description_ur") or t["description"],
                            t.get("description_roman") or t["description"], int(t["amount"])) for t in body["transactions"]]

    def block_card(self, token: str, account: str, idempotency_key: str) -> CardBlock:
        self._allow_changes()
        body = self._send("POST", f"/v1/accounts/{account}/card-blocks", token=token, key=idempotency_key)
        return CardBlock(body["card_last4"], body["reference"])

    def create_ticket(self, token: str, account: str, summary: str, idempotency_key: str) -> str:
        self._allow_changes()
        return self._send("POST", f"/v1/accounts/{account}/tickets", token=token, key=idempotency_key,
                          json={"summary": summary})["reference"]

    def get_background(self, token: str, account: str) -> Background:
        body = self._send("GET", f"/v1/accounts/{account}/background", token=token)
        problem = body.get("problem")
        return Background(Problem(problem["kind"], problem["date"], problem.get("where", ""), int(problem["amount"]))
                          if problem else None,
                          tuple(Ticket(t["reference"], t["summary"], t["status"], t["opened"]) for t in body.get("tickets", [])),
                          body.get("blocked_on"))

    # ---- plumbing

    def _allow_changes(self) -> None:
        if not self.changes:
            raise BankUnavailable("changes at the bank aren't switched on yet")

    def _send(self, method: str, path: str, token: str | None = None, key: str | None = None, **kwargs) -> dict:
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if key:
            headers["Idempotency-Key"] = key
        try:
            response = self._http.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError as e:  # timeouts, refused connections, TLS failures
            raise BankUnavailable(f"bank not reachable: {type(e).__name__}") from None
        if response.status_code < 300:
            return response.json()
        try:
            detail = response.json()
        except ValueError:
            detail = {}
        match response.status_code, detail.get("error"):
            case 401, _:
                raise SessionExpired("session expired")
            case 403, _:
                raise AccessDenied("not this customer's account")
            case 422, "wrong_pin":
                raise WrongPin(int(detail.get("tries_left", 0)))
            case 423, _:
                raise PinLocked("PIN locked")
            case _:
                raise BankUnavailable(f"bank answered {response.status_code}")
