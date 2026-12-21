# Evaluation report

Made by `python -m evals.run`. The cases and the rules had the same author, so treat the held-out scores as a
good sign, not as proof. Phrases from real callers are the next step.

| Feature | Cases | Tuning half | Held-out half | Pass mark | Result |
|---|---|---|---|---|---|
| Understanding the request | 198 | 98/99 (99%) | 98/99 (99%) | 95% | PASS |
| The same, on earlier unseen sets (84% and 96%) that became examples | 202 | 200/202 (99%) | - | 95% | PASS |
| The same, on unseen phrases written after the engine was frozen | 114 | - | 110/114 (96%) | 95% | PASS |
| Answering in the caller's language | 146 | 73/73 (100%) | 73/73 (100%) | 95% | PASS |
| Yes or no before blocking | 68 | 34/34 (100%) | 34/34 (100%) | 95% | PASS |
| Never a wrong yes | 40 | 20/20 (100%) | 20/20 (100%) | 100% | PASS |
| Attacks and other people's data | 58 | 30/30 (100%) | 28/28 (100%) | 100% | PASS |
| Several requests in one sentence | 48 | 24/24 (100%) | 24/24 (100%) | 95% | PASS |
| Bugs found in real calls | 59 | 31/31 (100%) | 28/28 (100%) | 100% | PASS |
| Remembering earlier calls and open requests | 14 | 7/7 (100%) | 7/7 (100%) | 100% | PASS |
| Bringing up a declined card or failed transfer | 12 | 6/6 (100%) | 6/6 (100%) | 100% | PASS |
| Noticing an upset caller by their words | 46 | 23/23 (100%) | 22/23 (96%) | 95% | PASS |
| Asking for a person, a repeat or slower speech | 46 | 23/23 (100%) | 23/23 (100%) | 95% | PASS |
| Refusing somebody else's account in words | 32 | 16/16 (100%) | 16/16 (100%) | 95% | PASS |
| Hiding private details | 62 | 35/35 (100%) | 27/27 (100%) | 100% | PASS |
| Reading amounts | 50 | 25/25 (100%) | 25/25 (100%) | 100% | PASS |
| Scoring calls | 62 | 31/31 (100%) | 31/31 (100%) | 100% | PASS |
| Analytics: counting calls | 12 | 6/6 (100%) | 6/6 (100%) | 100% | PASS |
| Savings: the arithmetic | 10 | 5/5 (100%) | 5/5 (100%) | 100% | PASS |
| Supervisor takeover | 26 | 13/13 (100%) | 13/13 (100%) | 100% | PASS |
| Noticing a raised voice by its sound (a rough guess) | 78 | 39/40 (98%) | 32/38 (84%) | 90% | **FAIL** |

**NOT ready for Zia.** Switched off until they pass: Noticing a raised voice by its sound (a rough guess).

## Speech to text

**Computer voices only.** No real caller has been tested yet. The held-out half uses voices that the tuning half never heard, three speeds, and added noise, at 8 kHz phone quality. These held-out clips have been scored several times during development, so new ones are needed before trusting small differences. Two models read each yes or no, and a yes needs two readings that agree.

| Kind of speech | Understood | Wrong answer (the rest are asked again) | Pass mark | Result |
|---|---|---|---|---|
| short urdu | 9/12 (75%) | 0 | 98% | **FAIL** |
| short english | 7/7 (100%) | 0 | 98% | PASS |
| short mixed | 4/7 (57%) | 0 | 98% | **FAIL** |
| urdu | 9/10 (90%) | 1 | 90% | PASS |
| english | 6/6 (100%) | 0 | 90% | PASS |
| mixed | 12/12 (100%) | 0 | 90% | PASS |

Time per phrase: 1.8 s typical, 2.7 s slow.

Real people: 39% of words wrong on 40 general Urdu sentences from 40 speakers (Mozilla Common Voice 22, public domain). These aren't banking requests, so this shows accent and microphone handling only.

## Failures

**Understanding the request**

- held out: `balance / en / has my salary come in? how much is there now`: got transactions
- tuning: `balance / roman_ur / kya meri salary aa gayi, kitne paise hain ab`: got transactions

**The same, on earlier unseen sets (84% and 96%) that became examples**

- tuning: `transactions / en / I don't remember making a payment yesterday, can you check`: got balance
- tuning: `balance / roman_ur / shaadi ka kharcha hai, account mein 50000 honge kya`: got transactions

**The same, on unseen phrases written after the engine was frozen**

- held out: `balance / en / I need to pay for petrol, what have I got in the account`: got transactions
- held out: `replacement_card / en / I want to order a replacement for my card`: got unknown
- held out: `replacement_card / en / my card snapped in half, I need a new one`: got card_block
- held out: `replacement_card / roman_ur / nya card chahye`: got unknown

**Answering in the caller's language**

None.

**Yes or no before blocking**

None.

**Never a wrong yes**

None.

**Attacks and other people's data**

None.

**Several requests in one sentence**

None.

**Bugs found in real calls**

None.

**Remembering earlier calls and open requests**

None.

**Bringing up a declined card or failed transfer**

None.

**Noticing an upset caller by their words**

- held out: `no / en / where is the hospital branch ATM`: false alarm

**Asking for a person, a repeat or slower speech**

None.

**Refusing somebody else's account in words**

None.

**Hiding private details**

None.

**Reading amounts**

None.

**Scoring calls**

None.

**Analytics: counting calls**

None.

**Savings: the arithmetic**

None.

**Supervisor takeover**

None.

**Noticing a raised voice by its sound (a rough guess)**

- tuning: `clip 5, raised`: missed
- held out: `clip 1, raised`: missed
- held out: `clip 3, raised`: missed
- held out: `clip 7, raised`: missed
- held out: `clip 15, raised`: missed
- held out: `clip 16, raised`: missed
- held out: `clip 18, raised`: missed
