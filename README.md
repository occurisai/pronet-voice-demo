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

Settings are optional: the bank name, the agent's name, and whether large numbers are read as "two lakh fifty-two
thousand" or "two hundred fifty-two thousand". Copy `.env.example` to `.env` to change them for Docker. Without
Docker, set them as environment variables.

### Demo customers

[demo-accounts.md](demo-accounts.md) lists ten customers with their PINs and what each one shows. They come from a bank
of 100 made-up customers with six months of transactions, cards and loans. **All of it is fake**, made by
`python -m bank.generate`, which always gives the same data.

Things to say: "mera balance bata dein", "mera card block kar do", "recent transactions". The CLI shows Urdu in Roman
letters, because PowerShell can't show right-to-left text properly. Add `--script urdu` for Urdu script. In the CLI,
`/outage` switches the bank off and on, and `/trace` shows the trace. A restart undoes card blocks and PIN lockouts.

### API

| Request | Body |
|---|---|
| `POST /calls` | `{"caller_number": "03000000001"}` |
| `POST /calls/{call_id}/turns` | `{"text": "mera balance bata dein"}` |
| `POST /calls/{call_id}/keypad` | `{"digits": "4821"}` (the whole PIN at once) |
| `GET /calls/{call_id}/trace` | |

Turns and keypad entries answer with one JSON object per line. If the bank has to be asked, a `"type": "filler"` line
("One moment, let me check.") arrives first, to be played while the lookup runs. The last line is always the
`"type": "reply"`. Each line has `text` to show, and `segments` so Step 2 can send every piece to the right voice. A
segment has a `spoken` form ("one lakh eighty-four thousand rupees") and a `display` form ("Rs 1,84,000"), made from
the same value. Urdu segments also have a `roman` version for display.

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
- **`voice/replies.py`** holds every sentence the agent can say. Callers hear their own language and can switch
  mid-call. Code fills in the amounts, always as English words.
- **`bank/base.py`** is the bank contract and **`bank/mock.py`** is the dummy bank, on SQLite. A PIN check
  returns a short-lived token that works for that customer's accounts only.

Safety rules the tests cover: three wrong PINs lock the caller's number across calls, a card is blocked only after an
explicit yes and only once, and an outage never produces a guess. If a request isn't understood, the agent asks again, then offers keypad choices,
then hands over to a person.

## Known limits

- The redactor finds only names on the bank's customer list. It misses other names, addresses, misspelt names and
  unusual Roman Urdu spellings of numbers. Fix this before switching on a cloud engine.
- Calls, lockouts and traces are in memory, so run one copy only.
- "Transferring you to an agent" is a message. No real transfer happens yet.
- There is no login. Keep the server on localhost until one is added in the `Caddyfile`.
- The Urdu lines are written for a female agent and need a review by a native speaker before a real customer hears them.
