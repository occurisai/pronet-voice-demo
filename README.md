# Pronet voice agent demo

A bank phone agent that understands English, Urdu and Roman Urdu. A caller can ask for their balance or recent
transactions, block their card, ask for a new one, or check an open request, after entering a PIN on the keypad.

New to the project? Start with [HANDOVER.md](HANDOVER.md).

The [supervisor page](http://localhost:8000/supervisor) shows live calls with one-click takeover, and callers the agent sent to a
person waiting in a queue. It scores each call against rules, and has analytics and a savings calculator. Its 500 past calls
and its starting costs are made up. It needs a login: run `python -m auth add NAME` and put the line in `SUPERVISOR_LOGINS` in
`.env`. Without one it opens only on this computer.

It handles several requests in one sentence, remembers open requests from earlier calls, and brings up a declined card or a
failed transfer by itself. Upset callers and callers who ask for a person are handed over. It repeats or slows down when
asked, and an elderly mode speaks slowly with more patience.

Call it from a web page: hold a button and talk, and it answers aloud. It understands speech on this machine's CPU. All
customers, accounts and PINs are made up, and it uses no paid service.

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

The first start downloads about 1.5 GB of speech models into `models/` (a volume in Docker) and prepares the fixed
sentences, which takes several minutes. Later starts take under a minute. For text only, set `VOICE=0`; then
`requirements-voice.txt` isn't needed. The browser allows the microphone only on localhost or over HTTPS.

### The natural voice (Azure, free tier)

Without this, a robotic voice on this machine speaks. With it, Microsoft's Uzma voice speaks every reply, and **the text of every
reply, made-up balances included, goes to Microsoft**. What callers say stays here.

1. In the [Azure portal](https://portal.azure.com), create a **Speech** resource with pricing tier **Free F0**.
2. Open its **Keys and Endpoint** page. Copy `.env.example` to `.env` and fill in `AZURE_SPEECH_KEY` with KEY 1 and
   `AZURE_SPEECH_REGION` with the region, such as `eastus`. Git ignores `.env`. Never share the key.
3. Start the server again.

The free tier allows 500,000 characters a month and 20 replies a minute. If Azure is slow, full or down, the robotic voice
takes over for a minute and the trace shows `fallback`. The trace also counts the characters used. Fixed sentences are
made once per start. Set `TTS_PROVIDER=mms` to keep everything on this machine.

Settings are optional: the bank name, the agent's name, and whether large numbers are read as "two lakh fifty-two
thousand" or "two hundred fifty-two thousand". Copy `.env.example` to `.env` to change them.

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
| `WS /calls/{call_id}/live` | what a supervisor says to the caller. Closing it hangs up |
| `WS /supervisor/live` | every live call, masked, waiting callers first. Needs a login |
| `POST /login`, `POST /logout` | the supervisor login form: `name`, `password` |
| `POST /calls/{call_id}/takeover`, `/handback` | |
| `POST /calls/{call_id}/say` | `{"text": "How can I help?"}` |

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
  `RulesEngine` (keywords) decides clear cases, and `MeaningEngine` in `voice/meaning.py` decides the rest by comparing
  them with the phrases in `voice/examples.txt`. Both run on this machine. `ClaudeEngine` is a switched-off placeholder that makes no calls.
- **`voice/replies.py`** holds every sentence the agent can say. Callers hear their own language and can switch
  mid-call. Code fills in the amounts, always as English words.
- **`voice/speech.py`** holds the two voice slots. `Whisper` (faster-whisper) turns speech into text. `MmsVoice` speaks
  each segment in the voice for its language and joins them into one WAV. Fixed sentences are prepared in advance.
- **`voice/azure.py`** sends a whole reply to Azure as one request, and uses `MmsVoice` if that fails.
- **`static/index.html`** is the call page. PINs go in by keypad only: audio sent at the PIN step is thrown away.
- **`bank/base.py`** is the bank contract and **`bank/mock.py`** is the dummy bank, on SQLite. A PIN check
  returns a short-lived token that works for that customer's accounts only.

- **`voice/care.py`** notices upset callers, requests about somebody else's account, and "repeat", "slower" or "a person,
  please". These are word lists. The raised-voice check is only a rough guess.
- **`desk.py`** and `static/supervisor.html` are the supervisor page. **`voice/quality.py`** scores a call from its masked trace, and
  **`voice/insights.py`** counts calls and works out savings. `bank/past_calls.jsonl` is made by `python -m evals.make_calls`.
- **`voice/features.json`** switches features on and off. `python -m evals.run` writes it: a feature that misses its pass
  mark is switched off, and the call page says "Not ready for Zia" until everything shown passes.

Safety rules the tests cover: three wrong PINs lock the caller's number across calls, a card is blocked only after an
explicit yes and only once, and an outage never produces a guess. If a request isn't understood, the agent asks again, about the nearest
thing, then offers keypad choices, then hands over to a person.

## How well it works

[evals/REPORT.md](evals/REPORT.md) has the scores, the pass marks and every failure. To repeat them:

```
pip install -r requirements-eval.txt
python -m evals.run             # typed cases: requests, yes/no, attacks, privacy, amounts (a few seconds)
python -m evals.listen          # spoken cases (about 3 minutes)
python -m evals.demo_gate       # whole calls, typed and spoken. Must pass before a demo
```

- Half of each case set is held out from tuning. Once held-out cases have been used to fix something, write new ones.
- **No real caller has been tested yet.** Run `python -m evals.record` and open http://localhost:8000/record to record
  some ([how to](evals/speech/real/README.md)). Recordings stay on this PC.
- Whisper `small` reads each recording as Urdu and as English, and both readings are used. If they disagree on a yes or no,
  the agent asks again, and 1 or 2 on the keypad always works.
- A yes or no is also read by `Khubaib01/whisper-small-urdu-int8-ct2` (Apache-2.0), and a yes needs two readings that agree.
  It makes wrong answers rarer, but short Urdu answers still miss the pass mark.
- Two other Urdu fine-tunes (`ihanif/whisper-medium-urdu` and `kingabzpro/whisper-large-v3-turbo-urdu`, both Apache-2.0) were
  no better on a few of these phrases and took 2 to 3 times as long, so they aren't used.

## Known limits

- **The voices are for demos only.** Meta's MMS voices are licensed CC-BY-NC 4.0, which forbids commercial use. Replace
  `MmsVoice` before charging anyone. Whisper is MIT licensed.

- The redactor finds only names on the bank's customer list. It misses other names, addresses, misspelt names and
  unusual Roman Urdu spellings of numbers. Fix this before switching on a cloud engine.
- Calls, lockouts and traces are in memory, so run one copy only.
- "Transferring you to an agent" is a message, and the call then ends. A supervisor has to take over before that.
- There is no login. Keep the server on localhost until one is added in the `Caddyfile`.
- The Urdu lines are written for a female agent and need a review by a native speaker before a real customer hears them.
