# Handover: Pronet voice agent demo

Written on 19 December 2026 for teammates taking over. [README.md](README.md) explains how the code works in more detail.

**Where it stands:** the demo runs end to end on a laptop, by voice or typing, and the scripted demo gate passes. It is
**not ready to show Zia**: short spoken Urdu answers ("haan", "nahi") miss their pass mark, and no real caller's voice has been
scored yet.

**Who does what:** Kashaf owns [integration](#8-integration-owner-kashaf). Everything in
[section 7](#7-work-left) still needs an owner.

## 1. What this is and why

Pronet (CEO: Zia Saleem) wants voice agents to replace the press-1, press-2 phone menus at its bank customers. A caller
should just say what they need in Urdu, English or a mix. This repo is the demo of that: a caller asks for their balance,
enters a PIN on the keypad and hears the answer. Every customer, account and PIN is made up.

**The quality bar:** Zia only accepts features that fully work. So:

- Every feature has an eval set in `evals/` and a pass mark. Half of most sets is held out from tuning.
- `python -m evals.run` switches off any step 3 or step 4 feature that misses its mark, in `voice/features.json`.
- The call page says "Demo version. Some features are still being tested." until everything shown passes, including speech and the demo gate.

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
| Keep a test call | With `python -m evals.record` running, tick "Save this call for testing" before pressing Call |
| Type a call in the terminal | `python cli.py` |
| Docker | `docker compose up --build` |
| A cloned voice (a team member's own, with their agreement) | See [The cloned voice](#the-cloned-voice) below |
| Get ready for the meeting with Pronet | [docs/DEMO_DAY.md](docs/DEMO_DAY.md) |

**Settings** go in `.env`, which git ignores. `.env.example` explains each one: `BANK_NAME`, `AGENT_NAME`, `NUMBER_STYLE`,
`VOICE`, `WHISPER_SIZE`, `TTS_PROVIDER`, `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`, `MOCK_BANK_DOWN`,
`CLAUDE_ENGINE_ENABLED` (leave at 0) and `DEMO_DOMAIN`.

**Get your own free Azure key.** Don't share one. In the [Azure portal](https://portal.azure.com), create a Speech resource
with the tier **Free F0**, open "Keys and Endpoint", and put KEY 1 and the region in your `.env`. The free tier covers
500,000 characters a month. Without a key, the robotic MMS voice speaks.

### The cloned voice

`voice_server/server.py` copies one person's voice from a 20-second recording, on this machine, with OmniVoice. It needs
its own Python environment; the setup is at the top of that file. Then:

1. Start it, open http://localhost:8030, and record the script shown there in a quiet room. It cleans the recording
   (fan noise, breath, harsh "s") and saves it as soon as you stop.
2. Run `python -m evals.prepare_voice`. It makes every fixed sentence, listens to each with both speech models, makes it
   again up to three times if a word or number is wrong, and lists the doubtful ones in `check-by-ear.txt` in the voices folder. On a
   processor this takes 2 to 3 hours, so leave the laptop plugged in and awake.
3. Set `TTS_PROVIDER=cloned` in `.env` and restart `python server.py`.

**OmniVoice's weights are licensed for non-commercial use (CC-BY-NC).** Use it to show what a custom voice sounds like,
never in a paid product. Only clone a voice whose owner agreed. Recordings are ignored by git; keep them out of synced
folders with `VOICES_DIR`.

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
python -m evals.run          # typed cases. Run it last: it updates REPORT.md and the feature switches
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
- The redactor knows only names on the bank's customer list. It misses other names, addresses and unusual spellings.
  Fix this before switching on any cloud engine.
- "Transferring you to an agent" is only a sentence. No transfer happens, and the call ends.
- The 500 past calls on the supervisor page are made up. The agent really answered them, but who called, why and when were invented.
- The Savings page proves only that the arithmetic is right. Every starting number is a guess.
- The supervisor page checks for news 4 times a second, which is fine for a few dozen calls.
- Closing or reloading the call page hangs up.
- The pages have no login, so anyone who can open the supervisor page can take over calls. Keep the server on localhost until they do.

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
- [ ] "I'm transferring you to an agent" ends the call. It should put the caller in a queue that the supervisor page shows
- [ ] A supervisor types and Uzma speaks the words. Real voice between supervisor and caller comes with the phone line
- [ ] Replace the guesses on the Savings page with Pronet's real costs
- [ ] A native speaker should review the Urdu sentences

**3. GitHub's automatic checks don't run.** Since the move to occurisai, GitHub refuses with "recent account payments have failed or
your spending limit needs to be increased". Someone who manages billing for occurisai needs to open Billing & plans. Until then, run
`python -m pytest` yourself before each push. The Docker build hasn't been checked since the supervisor page was added.

**4. Put the demo online.** The plan is Oracle Cloud's Always Free ARM server (2 OCPU, 12 GB), for the demo only. Check the
current free limits first. Before that, add a login, set `DEMO_DOMAIN` for HTTPS in the `Caddyfile`, and measure the delay
on that server. **Nothing is deployed yet, and Rizwan decides when.**

**5. Later: a Claude engine.** `ClaudeEngine` in `voice/engines.py` is where it goes, behind the redactor. It costs money per
call, so it needs approval. Fix the redactor's gaps first.

## 8. Integration (owner: Kashaf)

Nothing here has been started. The bank items come from the plan and need confirming with Pronet and each bank.

### Phone line

- [ ] SIP trunk into Asterisk or FreeSWITCH, connected to `Orchestrator`. The web page's API shows the calls to make
- [ ] Keypad tones sent as digits, so a PIN never reaches speech to text or a recording
- [ ] Live 8 kHz audio. Today the caller holds a button, so detecting when they stop talking is new work
- [ ] Barge-in: stop speaking when the caller starts
- [ ] Transfer to an Avaya queue with a short summary, and take the call back afterwards. `Orchestrator._end` marks the handoff
- [ ] Send the caller to the bank's existing IVR if the agent fails

### Core banking

- [ ] A real class with the operations in `BankAdapter` (`bank/base.py`): `verify_pin`, `get_balance`,
      `list_transactions`, `block_card`, `create_ticket`, `get_background`
- [ ] Read-only operations first. Add the ones that change something later
- [ ] Mutual TLS with certificates from the bank
- [ ] Short-lived tokens for one customer and one call. The demo bank already works this way, so copy its tests
- [ ] A key on every change so a retry can't do it twice. `block_card` has one; `create_ticket` still needs one
- [ ] Timeouts, a circuit breaker and rate limits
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
- [ ] Move call state, lockouts and traces out of memory, for example to Redis, so more than one copy can run
- [ ] Keys in the bank's HSM, masked logs to its security monitoring (SIEM), and a second site for disaster recovery
- [ ] Penetration test and a load test

### Questions for Pronet

1. Which bank is first, and which core banking system does it use?
2. Is there an API or middleware we may call, and is there a test system?
3. Which phone system and version do they run, and can we have a test SIP trunk?
4. How does the current IVR check PINs, and can we use the same service?
5. Where must it run: in the bank, at Pronet, or in a cloud in Pakistan?
6. How many calls run at once at the busiest time, and what delay is acceptable?
7. Are calls recorded today, who may hear them, and how long are they kept?
8. Who approves the Urdu wording and the security review?
