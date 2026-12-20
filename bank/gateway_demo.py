"""The API in bank/CONTRACT.md, served from the demo bank. It shows a bank or Pronet what to build, and the tests call
it over mutual TLS. Not for production: it holds made-up customers only.

    python -m bank.gateway_demo --cert server.pem --key server-key.pem --ca bank-ca.pem --port 8443
"""
from __future__ import annotations

import argparse
import ssl
from dataclasses import asdict

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .base import AccessDenied, BankError, BankUnavailable, PinLocked, SessionExpired, WrongPin
from .mock import MockBank


class PinCheck(BaseModel):
    caller_number: str = Field(pattern=r"^03[0-9]{9}$")
    pin: str = Field(min_length=1, max_length=12)


class NewTicket(BaseModel):
    summary: str = Field(max_length=100)


def create_gateway(bank: MockBank | None = None) -> FastAPI:
    bank = bank or MockBank()
    app = FastAPI(title="Demo core banking gateway", docs_url=None, redoc_url=None)

    def token(authorization: str) -> str:
        return authorization.removeprefix("Bearer ").strip()

    @app.exception_handler(BankError)
    def refused(_: Request, e: BankError):
        match e:
            case WrongPin():
                return JSONResponse({"error": "wrong_pin", "tries_left": e.tries_left}, 422)
            case PinLocked():
                return JSONResponse({"error": "pin_locked"}, 423)
            case SessionExpired():
                return JSONResponse({"error": "session_expired"}, 401)
            case AccessDenied():
                return JSONResponse({"error": "access_denied"}, 403)
            case BankUnavailable():
                return JSONResponse({"error": "unavailable"}, 503)
        return JSONResponse({"error": "unavailable"}, 503)

    @app.post("/v1/pin-checks")
    def pin_check(body: PinCheck):
        grant = bank.verify_pin(body.caller_number, body.pin)
        return {"token": grant.token, "card_last4": grant.card_last4,
                "accounts": [{"number": a.number, "kind": a.kind, "dormant": a.dormant} for a in grant.accounts]}

    @app.get("/v1/accounts/{account}/balance")
    def balance(account: str, authorization: str = Header()):
        return {"balance": bank.get_balance(token(authorization), account), "currency": "PKR"}

    @app.get("/v1/accounts/{account}/transactions")
    def transactions(account: str, limit: int = 3, authorization: str = Header()):
        return {"transactions": [asdict(t) for t in bank.list_transactions(token(authorization), account, min(limit, 10))]}

    @app.post("/v1/accounts/{account}/card-blocks")
    def block(account: str, authorization: str = Header(), idempotency_key: str = Header()):
        return asdict(bank.block_card(token(authorization), account, idempotency_key))

    @app.post("/v1/accounts/{account}/tickets")
    def ticket(account: str, body: NewTicket, authorization: str = Header(), idempotency_key: str = Header()):
        return {"reference": bank.create_ticket(token(authorization), account, body.summary, idempotency_key)}

    @app.get("/v1/accounts/{account}/background")
    def background(account: str, authorization: str = Header()):
        b = bank.get_background(token(authorization), account)
        return {"problem": asdict(b.problem) if b.problem else None, "tickets": [asdict(t) for t in b.tickets],
                "blocked_on": b.blocked_on}

    return app


def main() -> None:
    import uvicorn
    parser = argparse.ArgumentParser()
    for name in ("cert", "key", "ca"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--port", type=int, default=8443)
    args = parser.parse_args()
    uvicorn.run(create_gateway(), host="127.0.0.1", port=args.port, ssl_certfile=args.cert, ssl_keyfile=args.key,
                ssl_ca_certs=args.ca, ssl_cert_reqs=ssl.CERT_REQUIRED)


if __name__ == "__main__":
    main()
