# The core banking API the agent calls (a proposal)

`bank/http.py` calls this API. It is a proposal: once Pronet names the first bank and its middleware, either the bank
offers these six calls or a thin service in front of its core does. `python -m bank.gateway_demo` serves it from the
made-up customers, so a bank's team can see it working.

**Transport:** HTTPS with mutual TLS. The bank issues our client certificate and we trust only its certificate authority.
**Tokens:** `POST /v1/pin-checks` returns a token for one customer's accounts that lasts minutes. Every other call sends
`Authorization: Bearer <token>`. **Changes** send `Idempotency-Key`: the same key twice does the change once.

| Call | Body or query | Answer |
|---|---|---|
| `POST /v1/pin-checks` | `{"caller_number": "03XXXXXXXXX", "pin": "...."}` | `{"token", "card_last4", "accounts": [{"number", "kind", "dormant"}]}`, the main account first |
| `GET /v1/accounts/{account}/balance` | | `{"balance": 184250, "currency": "PKR"}` in whole rupees |
| `GET /v1/accounts/{account}/transactions` | `?limit=3` | `{"transactions": [{"date", "description", "description_ur", "description_roman", "amount"}]}`, newest first, money out negative |
| `POST /v1/accounts/{account}/card-blocks` | header `Idempotency-Key` | `{"card_last4", "reference"}` |
| `POST /v1/accounts/{account}/tickets` | `{"summary": "replacement card"}`, header `Idempotency-Key` | `{"reference"}` |
| `GET /v1/accounts/{account}/background` | | `{"problem": {"kind", "date", "where", "amount"} or null, "tickets": [{"reference", "summary", "status", "opened"}], "blocked_on": date or null}` |

| Refusal | Status and body | The agent says |
|---|---|---|
| Wrong PIN | `422 {"error": "wrong_pin", "tries_left": 2}` | how many tries are left |
| PIN locked | `423` | locked, call the helpline |
| Token expired | `401` | asks for the PIN again |
| Not this customer's account | `403` | never happens in a normal call |
| Anything else, or no answer | `5xx`, a timeout | the bank isn't answering, and a person |

Questions for the bank: does its PIN service accept a PIN from a phone channel this way, how long do its tokens last, and
which reference format does it use for blocks and tickets?
