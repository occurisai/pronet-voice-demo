# Pronet voice agent demo

A bank phone agent that understands English, Urdu and Roman Urdu. A caller can ask for their balance or recent
transactions, or block their card, after entering a PIN on the keypad.

This is Step 1: typed text in, text out. Speech comes in Step 2. All customers, accounts and PINs are made up, and it
uses no paid service or API key.

Design: [Pronet voice agent: enterprise architecture and security plan](https://claude.ai/artifact/9awgK6o72uFmiEhKNBsTg6)

## Run it

You need Python 3.12.

```
python -m venv .venv
.venv\Scripts\activate          # Linux or macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
python cli.py                   # type a call
python server.py                # HTTP API, try it at http://localhost:8000/docs
python -m pytest                # tests
```

With Docker:

```
docker compose up --build       # http://localhost:8000/docs
```

Settings are optional. Copy `.env.example` to `.env` to change them for Docker.

### Dummy customers

| Caller number | PIN | Card |
|---|---|---|
| 03000000001 | 4821 | active |
| 03000000002 | 7305 | active |
| 03000000003 | 1968 | active |
| 03000000004 | 6240 | active |
| 03000000005 | 3517 | already blocked |

`python cli.py 03000000002` calls as the second customer. Things to say: "mera balance bata dein",
"میرا کارڈ بلاک کر دیں", "recent transactions". In the CLI, `/outage` switches the bank off and on, and `/trace` shows
the trace. The bank is in memory, so a restart undoes card blocks and PIN lockouts.

### API

| Request | Body |
|---|---|
| `POST /calls` | `{"caller_number": "03000000001"}` |
| `POST /calls/{call_id}/turns` | `{"text": "mera balance bata dein"}` |
| `POST /calls/{call_id}/keypad` | `{"digits": "4821"}` (the whole PIN at once) |
| `GET /calls/{call_id}/trace` | |

## How it works

```
text -> Redactor -> IntentEngine -> allow-list check -> Orchestrator -> BankAdapter
                                                             |
keypad PIN --------------------------------------------------+-> reply template, trace
```

- **`voice/orchestrator.py`** runs the fixed call flow and decides every action. Each call has its own state object.
- **`voice/redactor.py`** removes PINs, account and card numbers, CNICs, phone numbers, customer names and amounts.
  If it fails, no engine sees the text.
- **`voice/engines.py`** turns the cleaned text into `{intent, language, confidence}` and rejects anything else.
  `RulesEngine` is the default and runs locally. `ClaudeEngine` is a switched-off placeholder that makes no calls.
- **`voice/replies.py`** holds every sentence the agent can say. Code fills in the amounts.
- **`bank/base.py`** is the bank contract and **`bank/mock.py`** is the dummy bank. A PIN check returns a short-lived
  token that works for that customer's account only.

Safety rules the tests cover: three wrong PINs lock the caller's number across calls, a card is blocked only after an
explicit yes and only once, an outage never produces a guess, and two unclear requests in a row go to an agent.

## Known limits

- The redactor finds only names on the bank's customer list. It misses other names, addresses, misspelt names and
  unusual Roman Urdu spellings of numbers. Fix this before switching on a cloud engine.
- Calls, lockouts and traces are in memory, so run one copy only.
- "Transferring you to an agent" is a message. No real transfer happens yet.
- There is no login. Keep the server on localhost until one is added in the `Caddyfile`.
- `create_ticket` works in the bank adapter, but the call flow doesn't use it yet.
