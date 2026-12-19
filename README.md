# Pronet voice agent demo

A bank phone agent that understands English, Urdu and Roman Urdu. A caller can ask for their balance or recent
transactions, or block their card, after entering a PIN on the keypad.

Call it from a web page: hold a button and talk, and it answers aloud. Speech runs on this machine's CPU. All
customers, accounts and PINs are made up, and it uses no paid service or API key.

Design: [Pronet voice agent: enterprise architecture and security plan](https://claude.ai/artifact/9awgK6o72uFmiEhKNBsTg6)

## Run it

You need Python 3.12.

```
python -m venv .venv
.venv\Scripts\activate          # Linux or macOS: source .venv/bin/activate
pip install -r requirements-dev.txt -r requirements-voice.txt
python server.py                # the call page: http://localhost:8000
python cli.py                   # or type a call in the terminal
python -m pytest                # tests, which need no speech models
```

With Docker:

```
docker compose up --build       # http://localhost:8000
```

The first start downloads about 900 MB of speech models into `models/` (a volume in Docker) and prepares the fixed
sentences, which takes several minutes. Later starts take under a minute. For text only, set `VOICE=0`; then
`requirements-voice.txt` isn't needed. The browser allows the microphone only on localhost or over HTTPS.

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
| `POST /calls/{call_id}/audio` | the recording itself, in any common audio format |
| `POST /calls/{call_id}/keypad` | `{"digits": "4821"}` (the whole PIN at once) |
| `GET /calls/{call_id}/trace` | |

Turns and keypad entries answer with one JSON object per line. If the bank has to be asked, a `"type": "filler"` line
("One moment, let me check.") arrives first, to be played while the lookup runs. The last line is always the
`"type": "reply"`. Each line has `text` to show, and `segments`, one per voice. Add
`"speak": true` to any JSON body to also get `audio`, a WAV file in base64. Recordings always get a spoken answer, after
a `"type": "heard"` line with the transcript. A segment has a `spoken` form ("one lakh eighty-four thousand rupees") and a `display` form ("Rs 1,84,000"), made from
the same value. Urdu segments also have a `roman` version for display.

## How it works

```
speech -> SpeechToText -> text -> Redactor -> IntentEngine -> allow-list check -> Orchestrator -> BankAdapter
                                                             |
keypad PIN --------------------------------------------------+-> reply template, trace -> TextToSpeech
```

- **`voice/orchestrator.py`** runs the fixed call flow and decides every action. Each call has its own state object.
- **`voice/redactor.py`** removes PINs, account and card numbers, CNICs, phone numbers, customer names and amounts.
  If it fails, no engine sees the text.
- **`voice/engines.py`** turns the cleaned text into `{intent, language, confidence}` and rejects anything else.
  `RulesEngine` is the default and runs locally. `ClaudeEngine` is a switched-off placeholder that makes no calls.
- **`voice/replies.py`** holds every sentence the agent can say. Callers hear their own language and can switch
  mid-call. Code fills in the amounts, always as English words.
- **`voice/speech.py`** holds the two voice slots. `Whisper` (faster-whisper) turns speech into text. `MmsVoice` speaks
  each segment in the voice for its language and joins them into one WAV. Fixed sentences are prepared in advance.
- **`static/index.html`** is the call page. PINs go in by keypad only: audio sent at the PIN step is thrown away.
- **`bank/base.py`** is the bank contract and **`bank/mock.py`** is the dummy bank, on SQLite. A PIN check
  returns a short-lived token that works for that customer's accounts only.

Safety rules the tests cover: three wrong PINs lock the caller's number across calls, a card is blocked only after an
explicit yes and only once, and an outage never produces a guess. If a request isn't understood, the agent asks again, then offers keypad choices,
then hands over to a person.

## Speech models

Twenty phrases (7 English, 9 Urdu, 4 mixed), spoken by the MMS voices and cut to 8 kHz phone quality. "Understood" means
the call flow got the right request. Measured with `python benchmark_stt.py tiny base small medium` on a laptop
i7-1165G7, CPU only, while another program was using about four of its eight threads, so a quiet machine is faster.

| Model | Understood | Wrong words | Time per phrase |
|---|---|---|---|
| tiny | 12/20 | 48% | 1.0 s |
| base | 9/20 | 46% | 1.3 s |
| **small** (default) | 14/20 | 40% | 3.1 s |
| medium | 16/20 | 25% | 8.0 s |

Treat this as a rough guide. Robot voices are harder to understand than people, and a few keyword rules were loosened
after seeing these transcripts. Repeat it with real recordings before choosing: `python benchmark_stt.py small
--recordings DIR`. Short answers ("jee haan", "nahi") and mixed sentences are the weak spot.

With `small`, the first sound comes about 3 to 4.5 seconds after the caller stops talking, and the full answer after 3 to
5 seconds. A list of transactions takes about 9, with the filler playing from second 3.

## Known limits

- **The voices are for demos only.** Meta's MMS voices are licensed CC-BY-NC 4.0, which forbids commercial use. Replace
  `MmsVoice` before charging anyone. Whisper is MIT licensed.

- The redactor finds only names on the bank's customer list. It misses other names, addresses, misspelt names and
  unusual Roman Urdu spellings of numbers. Fix this before switching on a cloud engine.
- Calls, lockouts and traces are in memory, so run one copy only.
- "Transferring you to an agent" is a message. No real transfer happens yet.
- There is no login. Keep the server on localhost until one is added in the `Caddyfile`.
- The Urdu lines are written for a female agent and need a review by a native speaker before a real customer hears them.
