# Handover: Pronet voice agent demo

Written on 19 December 2026 for teammates taking over. [README.md](README.md) explains how the code works in more detail.

**Where it stands:** the demo runs end to end on a laptop, by voice or typing, and the scripted demo gate passes. It is
**not ready to show Zia**: short spoken Urdu answers ("haan", "nahi") miss their pass mark, and no real caller's voice has been
scored yet.

**Who does what:** Kashaf owns [integration](#8-integration-owner-kashaf). Everything in
[section 7](#7-work-left) still needs an owner.

**Later on 19 December** (branch `handover-remaining`, two rounds; see [section 9](#9-what-changed-later-on-19-december)): whole calls on localhost for the 10 demo customers
(`python -m evals.calls`), with what they showed fixed. Callers sent to a person now wait in a queue on the supervisor page.
The supervisor page has a login. The redactor knows common names and places, and `create_ticket` takes a retry key. See
[section 9](#9-what-changed-later-on-19-december).

## 1. What this is and why

Pronet (CEO: Zia Saleem) wants voice agents to replace the press-1, press-2 phone menus at its bank customers. A caller
should just say what they need in Urdu, English or a mix. This repo is the demo of that: a caller asks for their balance,
enters a PIN on the keypad and hears the answer. Every customer, account and PIN is made up.

**The quality bar:** Zia only accepts features that fully work. So:

- Every feature has an eval set in `evals/` and a pass mark. Half of most sets is held out from tuning.
- `python -m evals.run` switches off any step 3 or step 4 feature that misses its mark, in `voice/features.json`.
- The call page says "Not ready for Zia" until everything shown passes, including speech and the demo gate.

The full plan is at https://claude.ai/artifact/9awgK6o72uFmiEhKNBsTg6. It is private, so ask Rizwan for access.

## 2. How it is built, and why

```
speech -> Whisper -> Redactor -> IntentEngine -> Orchestrator -> BankAdapter
                                                     |
keypad PIN ------------------------------------------+-> fixed reply -> Azure or MMS voice
```

| Decision | Reason | Where |
|---|---|---|
| Ordinary code decides every action. The engine only names the request | It can't invent an amount or skip the PIN | `voice/orchestrator.py` |
| Private details are removed before any engine sees the text | A cloud model can be added later without seeing customer data | `voice/redactor.py`, `Barrier` in `voice/engines.py` |
| Requests are understood on this machine, by keyword rules first and a small local model for the rest. The Claude engine is an empty placeholder, switched off | Free, and nothing a caller says leaves the PC | `voice/engines.py`, `voice/meaning.py`, `voice/examples.txt` |
| The call flow reaches the bank only through `BankAdapter` | Moving to a real bank replaces one class | `bank/base.py` |
| The bank is a SQLite file with 100 made-up customers | `python -m bank.generate` always makes the same data | `bank/generate.py`, `bank/mock.py` |
| Speech to text is faster-whisper `small` on the CPU. A second small Urdu model also reads each yes or no, and a yes needs two readings that agree | No GPU needed, and a wrong yes could block a card | `voice/speech.py` |
| Azure's Uzma voice speaks every reply. Meta's MMS voice takes over if Azure fails | Uzma sounds natural. **MMS is licensed for non-commercial use only** | `voice/azure.py`, `MmsVoice` in `voice/speech.py` |
| Amounts are spoken as English words, even in Urdu replies | That is how people here say them | `voice/replies.py` |
| Each piece of a reply has text to show ("Rs 1,84,250") and text to speak ("one lakh eighty-four thousand..."), made from one value | The two can't disagree | `voice/replies.py` |
| Each call has its own state object, kept in memory | Calls can't mix. Only one copy of the server can run | `Call` in `voice/orchestrator.py` |
| The supervisor page reads the masked trace, not the conversation itself. Calls are scored by plain rules | Nothing private on screen, and every score can be explained | `desk.py`, `voice/quality.py`, `voice/insights.py` |
| The trace of each call is masked: no PINs, amounts, names or full numbers | Safe to show and log | `Call.log` |

With Azure on, the text of every reply goes to Microsoft, made-up balances included. Set `TTS_PROVIDER=mms` to stop that.

## 3. Set up and run

You need Python 3.12. These are the Windows commands; on Linux or macOS use `source .venv/bin/activate`.

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt -r requirements-voice.txt
copy .env.example .env
python server.py
```

Then open http://localhost:8000, press Call, hold the button and talk. The first start downloads about 1.5 GB of speech
models.

| To do this | Run |
|---|---|
| Call page only | `python server.py` |
| Call page, plus http://localhost:8000/record for recording test voices | `pip install -r requirements-eval.txt`, then `python -m evals.record` |
| Supervisor page | With the server running, open http://localhost:8000/supervisor. Start a call in another tab to take it over |
| Make the 500 past calls again | `python -m evals.make_calls`, about 2 minutes |
| Whole calls for the 10 demo customers over HTTP on localhost | `python -m evals.calls`, about 20 seconds |
| A supervisor login | `python -m auth add NAME`, then put the line it prints in `SUPERVISOR_LOGINS` in `.env` |
| Keep a test call | With `python -m evals.record` running, tick "Save this call for testing" before pressing Call |
| Type a call in the terminal | `python cli.py` |
| Docker | `docker compose up --build` |

**Settings** go in `.env`, which git ignores. `.env.example` explains each one: `BANK_NAME`, `AGENT_NAME`, `NUMBER_STYLE`,
`VOICE`, `WHISPER_SIZE`, `TTS_PROVIDER`, `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`, `MOCK_BANK_DOWN`,
`CLAUDE_ENGINE_ENABLED` (leave at 0), `DEMO_DOMAIN`, and for the supervisor login `SUPERVISOR_LOGINS`, `SESSION_SECRET`,
`SESSION_HOURS`, `LOGIN_TRIES` and `LOGIN_PAUSE_MINUTES`. Without `SUPERVISOR_LOGINS`, the supervisor page opens only on this
computer.

**Get your own free Azure key.** Don't share one. In the [Azure portal](https://portal.azure.com), create a Speech resource
with the tier **Free F0**, open "Keys and Endpoint", and put KEY 1 and the region in your `.env`. The free tier covers
500,000 characters a month. Without a key, the robotic MMS voice speaks.

### Test customers

| Caller number | PIN | Customer | What it shows |
|---|---|---|---|
| 03000000001 | 4821 | Ayesha Khan | Everyday account. Start here |
| 03000000002 | 7305 | Bilal Ahmed | Has already asked for a new card |
| 03000000003 | 1968 | Hamza Qureshi | Low balance |
| 03000000004 | 6240 | Zainab Malik | Balance over one crore, and an open complaint |
| 03000000005 | 3517 | Kamran Siddiqui | Card already blocked |
| 03000000006 | 5182 | Mehwish Raza | Two accounts |
| 03000000007 | 2746 | Imran Chaudhry | Car loan payment in the transactions |
| 03000000008 | 8093 | Nadia Sheikh | Dormant account |
| 03000000009 | 6471 | Faisal Mirza | A transfer that failed |
| 03000000010 | 9356 | Rabia Hussain | A card that was declined |

Restarting the server undoes card blocks and PIN lockouts.

## 4. Testing

```
python -m pytest             # code tests, about 35 seconds
python -m evals.listen       # spoken cases, about 3 minutes
python -m evals.demo_gate    # whole calls, typed and spoken
python -m evals.calls        # whole calls over HTTP on localhost, a fresh bank for each
python -m evals.run          # typed cases. Run it last: it updates REPORT.md and the feature switches
python -m evals.run --rules  # the same with keyword rules only, on a PC that can't download the meaning model. Prints only
```

The evals need `pip install -r requirements-eval.txt`. On Windows, set `PYTHONUTF8=1` first so Urdu prints properly. GitHub runs the code tests and a Docker build on every push.

Scores on 19 December 2026. [evals/REPORT.md](evals/REPORT.md) has the latest, with every failure:

| Feature | Held-out score | Pass mark | Result |
|---|---|---|---|
| Understanding the request | 98/99 (99%) | 95% | PASS |
| The same, on newly written phrases | 110/114 (96%) | 95% | PASS |
| Answering in the caller's language | 73/73 | 95% | PASS |
| Typed yes or no before blocking | 34/34 | 95% | PASS |
| Never a wrong yes (typed) | 20/20 | 100% | PASS |
| Attacks and other people's data | 28/28 | 100% | PASS |
| Several requests in one sentence | 24/24 | 95% | PASS |
| Bugs found in real calls | 25/25 | 100% | PASS |
| Remembering earlier calls and open requests | 7/7 | 100% | PASS |
| Bringing up a declined card or failed transfer | 6/6 | 100% | PASS |
| Noticing an upset caller by their words | 22/23 (96%) | 95% | PASS |
| Asking for a person, a repeat or slower speech | 23/23 | 95% | PASS |
| Refusing somebody else's account | 16/16 | 95% | PASS |
| Hiding private details | 27/27 | 100% | PASS |
| Reading amounts | 25/25 | 100% | PASS |
| Supervisor takeover | 13/13 | 100% | PASS |
| Supervisor queue: waiting for a person (new) | 13/13 | 100% | PASS, rules only |
| Supervisor login: attacks (new) | 16/16 | 100% | PASS |
| Whole calls on localhost, unseen (new) | 65/66 (98%) | 95% | PASS, rules only |
| Hiding names, places and spellings, unseen (new) | 41/42 (98%), three rounds | 100% | **FAIL** |
| Scoring calls for rules and service | 31/31 | 100% | PASS |
| Analytics: counting calls | 6/6 | 100% | PASS |
| Savings: the arithmetic | 5/5 | 100% | PASS |
| Noticing a raised voice by its sound | 34/38 (89%) | 90% | **FAIL**, switched off |
| Spoken short answers, Urdu | 9/12 (75%) | 98% | **FAIL** |
| Spoken short answers, mixed | 4/7 (57%) | 98% | **FAIL** |
| Spoken short answers, English | 7/7 | 98% | PASS |
| Spoken requests: Urdu, English, mixed | 9/10, 6/6, 12/12 | 90% | PASS |
| Demo gate (scripted whole calls) | all 6 checks | all | PASS |

The phrases were written by the same developer as the code, and some sets are small. Read these as a good sign, not proof.
The new rows were scored later on 19 December on a PC that couldn't download the speech and meaning models, so with keyword
rules only (`--rules`). The meaning model only decides what the rules can't, so the full scores should be the same or better,
but nobody has checked yet. **Run `python -m evals.run` on a PC with the models before trusting them.** On that PC,
`--rules` gave the same result for every older case as before the changes, and 5 more right.
One scoring rule was corrected after a held-out case showed it was wrong, so those 31 are no longer truly unseen.

**When you change how requests are understood:** tune only on cases marked as tuning. Once you have used a held-out case
to fix something, it no longer counts as held out, so write new ones.

## 5. Known bugs and limits

### Found in the first real calls, 19 December

| What happened | Now |
|---|---|
| A "yes" to an offer repeated the balance | Fixed, with test cases |
| "Naya card bhej dein" wasn't understood | Fixed: a new card is now a request of its own |
| Misheard Urdu such as "چھوری" and "بھیز" wasn't recognised | Fixed for common sound-alike letters |
| The fallback menu lacked options | Fixed: five choices with matching keys |
| Goodbye came in Urdu after the caller switched to English | Fixed |
| The second "please repeat" was vague | Fixed: it asks about the closest topic |
| Two turns where nothing was heard counted as failures, so the third went straight to a person | Fixed: it says it couldn't hear, and only counts silence after the second time |
| A garbled sentence, "میرا بھائی، کارڈ سلنگ کھائیں", led to "do you want to block your card?" The caller said no, so nothing was blocked | Fixed for this sentence and similar ones: it asks what they want to do with the card. Other garbled sentences may still be taken for a request |

The cases are in `evals/conversations/cases.txt`.

### Limits

- **Short spoken Urdu is the main weakness.** Wrong answers are rare, because the agent asks again when unsure. Pressing
  1 or 2 always works.
- **Speech has only been scored on computer voices.** On 40 public recordings of real people reading general Urdu
  sentences, 39% of words were wrong.
- **Delay:** understanding a spoken phrase took about 1.6 seconds in the last test and 1 to 3 seconds in most of the first
  real calls. Uzma then takes 0.2 to 1.1 seconds for most replies.
- Recordings in `evals/speech/real/` are ignored by git. They stay on the PC that made them, so a fresh clone has none.
- The redactor knows the bank's customer names, a list of common Pakistani names and places (`voice/lexicon.txt`), and
  phrases such as "mera naam ... hai". It still misses some rare names and places: 41 of 42 on its newest unseen set
  (a hyphenated area name), against 100%. Keep the cloud engine off until a tested name detector is added.
- A caller sent to a person waits in the supervisor page's queue, but only in this demo. A real queue comes with the phone line.
- The 500 past calls on the supervisor page are made up. The agent really answered them, but who called, why and when were invented.
- The Savings page proves only that the arithmetic is right. Every starting number is a guess.
- The supervisor page checks for news 4 times a second, which is fine for a few dozen calls.
- Closing or reloading the call page hangs up.
- The supervisor page needs a login once `SUPERVISOR_LOGINS` is set. The call page has none, on purpose, because it stands in
  for a phone. Anyone who can open it can make calls to the made-up bank, so don't put it online without a login of its own.

## 6. Security notes

- Never commit `.env`, recordings or real customer data. Before each push, look for files you didn't make.
- The whole git history was scanned on 19 December for the Azure key and other key patterns. Nothing was found.
- **Replace the Azure key used so far.** It was shared in a chat. Make a new one in the Azure portal, under "Keys and
  Endpoint", on a PC you trust.
- Treat any password or key that was used on the original development PC as exposed until that PC has been checked for
  malware. Don't copy secrets from it.
- What a caller says is untrusted. Keep the redactor and the fixed list of allowed requests between it and everything else.

## 7. Work left

Steps 1 to 4 of the demo are built. What stands between it and showing Zia is short spoken answers.

**1. Get spoken "haan" and "nahi" to 98%. This is the only thing that blocks the demo.** It scores 9 of 12 in Urdu and 4 of 7 when
mixed with English. Three other speech models and several settings were tried and didn't reach the mark, and the test clips are
computer voices that are sometimes garbled themselves. So collect real voices first:

- [ ] Ask 3 to 5 people of different ages and home cities. Start `python -m evals.record`, open http://localhost:8000/record, and
      have each person say the 30 phrases in a quiet room and again in a noisy one. It takes about 5 minutes each time.
      [How to](evals/speech/real/README.md)
- [ ] Also tick "Save this call for testing" on the call page during test calls. Each call lands in
      `evals/speech/real/calls/`. Write down what was really said, because the trace holds only what was heard
- [ ] Score them with `python -m evals.listen --real`. It scores the 30 phrases, not saved calls
- [ ] Tune on some speakers and keep the others for the final score. If it still misses, fine-tune a small Urdu model on them

Until then, pressing 1 for yes and 2 for no always works.

Recordings are ignored by git, so share them another way, and only with the speakers' agreement.

**2. Smaller items**

- [ ] The raised-voice check scores 89% against 90%, so it is switched off. Improve it or delete it
- [x] "I'm transferring you to an agent" puts the caller in a queue on the supervisor page (later on 19 December)
- [ ] A supervisor types and Uzma speaks the words, on the web and now on the phone line too. The supervisor's own voice needs the phone system
- [ ] Replace the guesses on the Savings page with Pronet's real costs
- [ ] A native speaker should review the Urdu sentences

**3. GitHub's automatic checks don't run.** Since the move to occurisai, GitHub refuses with "recent account payments have failed or
your spending limit needs to be increased". Someone who manages billing for occurisai needs to open Billing & plans. Until then, run
`python -m pytest` yourself before each push. The Docker build hasn't been checked since the supervisor page was added.

**4. Put the demo online.** The plan is Oracle Cloud's Always Free ARM server (2 OCPU, 12 GB), for the demo only. Check the
current free limits first. Done: logins for both pages, a Caddyfile with security headers that never serves `/phone`, and a
secure cookie for a public `DEMO_DOMAIN`. Still to do: a Docker build (no Docker here; a test now checks that the image copies
every module the server imports) and the delay on that server.
**Nothing is deployed yet, and Rizwan decides when.**

**5. Later: a Claude engine.** `ClaudeEngine` in `voice/engines.py` is where it goes, behind the redactor. It costs money per
call, so it needs approval. Fix the redactor's gaps first.

## 8. Integration (owner: Kashaf)

Started later on 19 December, all tested against pretend systems only: the phone bridge (`phone/`), the bank adapter
(`bank/http.py`, `bank/CONTRACT.md`) and the guard in front of the bank (`bank/guard.py`). The bank items come from the plan
and need confirming with Pronet and each bank.

### Phone line

- [x] Asterisk connected to `Orchestrator` through AudioSocket (`phone/bridge.py`, dialplan in `phone/asterisk/`). Still to do:
      the SIP trunk, and a test on a real Asterisk
- [x] Keypad tones sent as digits. While the PIN is asked, audio is dropped as it arrives. Check that your Asterisk sends
      digits over AudioSocket
- [x] Live 8 kHz audio, with end-of-speech detection that learns the line's noise
- [x] Barge-in. Measure echo on real lines before relying on it
- [ ] Transfer to an Avaya queue with a short summary. Done: Asterisk is told `queue` and can fetch a masked one-line summary.
      Still to do: the Avaya side, and taking the call back afterwards
- [x] Send the caller to the bank's existing IVR if the agent fails

### Core banking

- [x] A real class with the operations in `BankAdapter`: `bank/http.py`, against the API proposed in `bank/CONTRACT.md`.
      Map it to the bank's real API once Pronet names it
- [x] Read-only operations first: changes need `BANK_CHANGES=1`
- [x] Mutual TLS with certificates from the bank. Python 3.13 checks them strictly: the bank's CA needs key usage extensions
- [ ] Short-lived tokens for one customer and one call. The demo bank already works this way, so copy its tests
- [x] A key on every change so a retry can't do it twice. `block_card` and `create_ticket` both have one
- [x] Timeouts, a circuit breaker and rate limits (`bank/guard.py`, settings in `.env`)
- [ ] PINs checked by the bank's own service, never stored here

### Production voice

- [ ] Replace MMS, which is non-commercial
- [ ] Choose a voice that can run in Pakistan: Azure's disconnected containers (confirm with Microsoft that Urdu is
      offered) or ElevenLabs on-premises
- [ ] Measure speech to text on GPUs with real phone audio

### Production deployment

- [ ] Run inside the bank or in a Pakistan-hosted cloud
- [ ] Have the bank's compliance team confirm what applies: SBP's cloud framework (BPRD Circular 01 of 2023), its outsourcing
      rules, its technology risk framework (ETGRMF) and Cyber Shield. This list hasn't been checked by a lawyer
- [x] Move call state and traces out of memory to Redis, so more than one copy can run (`REDIS_URL`, `voice/store.py`).
      PIN lockouts belong to the bank, which already keeps them
- [ ] A load test on the real server with speech on. `python -m evals.load` is ready; typed turns on a 2-core PC: 50 callers
      at once, 165 ms a turn at the 95th percentile, no failures
- [ ] Keys in the bank's HSM, masked logs to its security monitoring (SIEM), and a second site for disaster recovery
- [ ] Penetration test (needs a professional). The load test script is `python -m evals.load`

### Questions for Pronet

1. Which bank is first, and which core banking system does it use?
2. Is there an API or middleware we may call, and is there a test system?
3. Which phone system and version do they run, and can we have a test SIP trunk?
4. How does the current IVR check PINs, and can we use the same service?
5. Where must it run: in the bank, at Pronet, or in a cloud in Pakistan?
6. How many calls run at once at the busiest time, and what delay is acceptable?
7. Are calls recorded today, who may hear them, and how long are they kept?
8. Who approves the Urdu wording and the security review?

## 9. What changed later on 19 December

| What | How it was checked |
|---|---|
| `evals/calls`: whole calls over HTTP on localhost for the 10 demo customers, a fresh bank for each. Checks read the masked trace, so no case holds a PIN or an amount | 156 calls. The first set's failures were fixed and became tuning. Two unseen sets after that: 35/39, then those 4 fixed, then 65/66 in all |
| Fixed: "account mein kitna bacha hai", money "kata" or "came out" of an account, "chura liya", an ATM that "kha liya" the card, "yes quickly", "block my card and send a new one", someone else's card, angry callers | Regression tests in `tests/test_localhost_calls.py` |
| A caller sent to a person waits in a queue (`Step.waiting`). The agent's bank access ends there, so a person starts again from the PIN. The supervisor page shows waiting callers first, longest wait first, with why and how long. Hanging up while waiting ends as `left_queue`, scored as no person | `evals/queue` 26/26, tests in `tests/test_desk.py` |
| Supervisor login (`auth.py`): PBKDF2 hashes in `.env`, a signed cookie that expires, wrong passwords pause a name. With no logins, only this computer | `evals/login` 32 attacks, all refused, `tests/test_auth.py` |
| Redactor: common names and places, how callers say them, Roman Urdu numbers 21 to 99 and their spellings | `redaction` 101/101; unseen 30/33, **below its mark** |
| `create_ticket` takes a retry key | `tests/test_bank.py` |
| A flaky privacy check in `evals/run.py`: the random call id could hold "4821" | Found by running the attacks 25 times. Regression test in `tests/test_evals.py` |
| `auth.py` was missing from the Docker image | A test now checks that the image has every module the server imports |

Not done, because this PC couldn't download the speech models (huggingface.co was blocked): spoken "haan" and "nahi",
the raised-voice check, `evals.demo_gate`, `evals.listen` and a full `evals.run`. REPORT.md and `voice/features.json` are
therefore unchanged. Run them on a PC with the models before merging.

### Second round, later on 19 December

| What | How it was checked |
|---|---|
| `bank/guard.py`: a timeout on every bank operation, a circuit breaker and a rate limit. Wrong PINs never trip it | `evals/bank_guard` 24/24, `tests/test_bank_guard.py` |
| `phone/`: Asterisk AudioSocket bridge. Keypad PIN with audio dropped while it's asked, end of speech, barge-in, queue or old IVR afterwards, typed supervisor words spoken, a masked summary for the queue | `evals/phone` 42/42 from a pretend Asterisk over TCP, run three times. **Not tried on a real Asterisk** |
| `bank/http.py`: the real-bank adapter over mutual TLS, read-only until switched on; `bank/gateway_demo.py` serves the proposed API | `tests/test_http_bank.py` over real mutual TLS. All 156 localhost calls through it: 155/156, the same as the demo bank |
| The call page needs a login once logins are set (`OPEN_CALL_PAGE=1` leaves it open); secure cookie behind Caddy; Caddy headers | `evals/login` 40/40 |
| Bugs found on the way: a steady hum kept the phone line "talking" for ever; a checked PIN read as not checked in the queue summary; two more tests that failed when the random call id held a checked number; `phone/` missing from the Docker image | Regression tests for each |

Still not done, and why: spoken "haan"/"nahi" and the raised-voice check (no speech models here); a Docker build (no Docker
here); the SIP trunk, Avaya, the bank's real API, production voice and the
compliance items (they need Pronet, the bank or Microsoft).

### Third round, 20 December

| What | How it was checked |
|---|---|
| Live calls in Redis (`REDIS_URL`), so several copies can run behind one address. Each request loads the call fresh, holds a lock on it across copies, and saves it. In memory, as before, without `REDIS_URL` | With a real `redis-server`: all 156 localhost calls with each request sent to the other of two copies, 155/156 as with one; all 42 phone calls, 42/42; `tests/test_store.py` |
| That run found two bugs in Redis mode: a lost barge-in note and an empty queue summary | Fixed, with a regression test |
| `python -m evals.load`: many callers making whole calls at once | 50 at once on this PC: median 97 ms, 95th percentile 165 ms a turn, no failures (typed, keyword rules) |
| Redactor: number words with long vowels or double letters (baaees, bayaasi), a name right before a known name | Third unseen set 41/42, still below 100% |
| docker-compose: a `redis` service with a password, under the `scale` profile | Not run: no Docker here |

### Fourth round, 20 December: common questions

| What | How it was checked |
|---|---|
| 24 kinds of common question (opening an account, documents, cheque book, branch timings, ATM and branch locations, internet banking, app password, card activation, unblocking, card PIN, using a card abroad, limits, charges, profit rates, loans, sending money, bills, changing a number or address, closing an account, dormant accounts, complaints, the helpline, zakat, calls asking for a PIN). Recognised only when the agent's own requests found nothing, so they never take one over | `evals/faq` 68/68 and 62/63; unseen `evals/faq_fresh` 76/80 (95%, exactly the mark; the newest round alone 29/33). Not one of the agent's own requests was ever taken as a common question |
| Answers come only from `voice/faq_answers.json`, approved by the bank in all three languages. **All 24 are pending**, so the agent names the topic, says it has no approved information yet and offers a person | `tests/test_faq.py`; how to approve: `voice/FAQ.md` |
| Found on the way: the redactor took ملک in بیرون ملک ("abroad") for the surname Malik | Fixed, with a test |

Before the bank approves answers: a native speaker reviews the Urdu, and every rate, fee or limit gets a review date.
