# Integration plan (owner: Kashaf)

Status: proposal, 19 December 2026. No integration code is written until this is approved.
Anything marked **(confirm)** depends on an answer from Pronet or the bank.

## How it works today

**`BankAdapter`** (`bank/base.py`) is the only way the call flow reaches a bank. It has six operations:

| Operation | Changes anything? | Needs |
|---|---|---|
| `verify_pin(caller_number, pin)` | Counts wrong tries | Returns a `Grant`: a short-lived token for one customer's accounts |
| `get_balance`, `list_transactions`, `get_background` | No | The token and an account it covers |
| `block_card` | Yes | Also an idempotency key, so a retry blocks once |
| `create_ticket` | Yes | Also an idempotency key, added 21 December |

Refusals are typed: `WrongPin`, `PinLocked`, `SessionExpired`, `AccessDenied`, `BankUnavailable`. They never carry customer data.

**One turn of a call:**

1. `server.py` receives a recording and asks `SpeechToText` for one or more readings.
2. `Orchestrator.turn` cleans them, gets a label, and decides the next step. It knows nothing about audio.
3. It asks the bank if needed, and returns a "filler" line and then one reply, as text segments.
4. `server.py` gives the segments to `TextToSpeech`. Keypad digits skip all speech and go to `Orchestrator.keypad`.

So a phone line replaces only `server.py`, and a real bank replaces only `bank/mock.py`.

## 1. Phone line

| Step | Work | Done when |
|---|---|---|
| 1.1 | Asterisk in Docker, with a softphone calling in. No Pronet access needed | A softphone hears the greeting |
| 1.2 | A `phone.py` service carries audio between Asterisk and the orchestrator, one `Call` per phone call | Balance call completes by softphone |
| 1.3 | Keypad tones arrive as digits (RFC 4733), never as sound. Recording is paused during the PIN | A test shows no PIN in audio, text or logs |
| 1.4 | Detect when the caller stops talking, and stop speaking when they interrupt. The page's hands-free mode is a first version of the first half | Measured on real phone recordings |
| 1.5 | Re-score speech at 8 kHz before choosing a model. Phone audio is worse than a laptop microphone | Scores are in `evals/REPORT.md` |
| 1.6 | SIP trunk to Pronet's test system, then transfer to an agent queue (SIP REFER) with `handoff_summary` **(confirm: Avaya version, what data a transfer can carry)** | An agent receives the call and the summary |
| 1.7 | If our service fails, the call goes to the bank's existing IVR | Stopping our service mid-test still leaves a working call |

Asterisk or FreeSWITCH: start with Asterisk, unless Pronet already runs FreeSWITCH **(confirm)**.

## 2. Core banking

| Step | Work | Done when |
|---|---|---|
| 2.1 | Write the contract tests once, from `tests/test_bank.py`, so any adapter must pass them | The demo bank passes them |
| 2.2 | Add a timeout (2 to 3 s) to every bank call. (`create_ticket` got its idempotency key on 21 December) | Tests cover a slow bank and a retried request |
| 2.3 | `HttpBank` against a fake HTTP bank we run: mutual TLS, a token per call, limited retries on reads only, a circuit breaker | Contract tests pass over HTTP |
| 2.4 | Connect to the bank's test system, **balance only** **(confirm: core system, API or middleware)** | Balances match the bank's own screen |
| 2.5 | Transactions, then card block, each with the bank's approval | Signed off one at a time |

The bank's own service checks PINs. We never store them. Changes are never retried without the same key.
If a change times out, the agent says it isn't confirmed and passes the call to a person. It already does this for card blocks.

## 3. Production

1. **Where:** inside the bank, or a Pakistan-hosted cloud the bank approves **(confirm)**.
2. **Voice:** MMS can't be sold (non-commercial licence), and Azure's cloud voice sends reply text to Microsoft. Choose a
   licensed voice that runs on site, and confirm in writing that it has Urdu.
3. **State:** move calls and lockouts to Redis so more than one copy can run.
4. **Security:** keys in the bank's HSM, masked logs to its SIEM, login and roles on every page, a penetration test and a load test.
5. **Compliance:** the bank's compliance team confirms which SBP rules apply. Our list in HANDOVER.md is a starting point, not legal advice.
6. **Rollout:** beside the old IVR with a small share of calls, balance only, then widen.

## Order

1.1 to 1.5 and 2.1 to 2.3 need nothing from Pronet, so they can start once this is approved. Everything else waits for the
answers to "Questions for Pronet" in [HANDOVER.md](../HANDOVER.md).
