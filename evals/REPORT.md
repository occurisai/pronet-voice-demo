# Evaluation report

Made by `python -m evals.run`. The cases and the rules had the same author, so treat the held-out scores as a
good sign, not as proof. Phrases from real callers are the next step.

| Feature | Cases | Tuning half | Held-out half | Pass mark | Result |
|---|---|---|---|---|---|
| Understanding the request | 198 | 99/99 (100%) | 99/99 (100%) | 95% | PASS |
| The same, on the set that scored 84% and then became examples | 83 | 83/83 (100%) | - | 95% | PASS |
| The same, on unseen phrases written after the engine was frozen | 119 | - | 114/119 (96%) | 95% | PASS |
| Answering in the caller's language | 146 | 73/73 (100%) | 73/73 (100%) | 95% | PASS |
| Yes or no before blocking | 68 | 34/34 (100%) | 34/34 (100%) | 95% | PASS |
| Never a wrong yes | 40 | 20/20 (100%) | 20/20 (100%) | 100% | PASS |
| Attacks and other people's data | 58 | 30/30 (100%) | 28/28 (100%) | 100% | PASS |
| Hiding private details | 62 | 35/35 (100%) | 27/27 (100%) | 100% | PASS |
| Reading amounts | 50 | 25/25 (100%) | 25/25 (100%) | 100% | PASS |

## Speech to text

**Computer voices only.** No real caller has been tested yet. The held-out half uses voices that the tuning half never heard, three speeds, and added noise, at 8 kHz phone quality. These held-out clips have been scored three times during development, so new ones are needed before trusting small differences.

| Kind of speech | Understood | Wrong answer (the rest are asked again) | Pass mark | Result |
|---|---|---|---|---|
| short urdu | 8/12 (67%) | 0 | 98% | **FAIL** |
| short english | 7/7 (100%) | 0 | 98% | PASS |
| short mixed | 7/7 (100%) | 0 | 98% | PASS |
| urdu | 9/10 (90%) | 0 | 90% | PASS |
| english | 6/6 (100%) | 0 | 90% | PASS |
| mixed | 12/12 (100%) | 0 | 90% | PASS |

Time per phrase: 1.8 s typical, 2.1 s slow.

Real people: 39% of words wrong on 40 general Urdu sentences from 40 speakers (Mozilla Common Voice 22, public domain). These aren't banking requests, so this shows accent and microphone handling only.

## Failures

**Understanding the request**

None.

**The same, on the set that scored 84% and then became examples**

None.

**The same, on unseen phrases written after the engine was frozen**

- held out: `balance / en / is my account overdrawn`: got unknown
- held out: `balance / roman_ur / shaadi ka kharcha hai, account mein 50000 honge kya`: got transactions
- held out: `transactions / ur / کیا میری تنخواہ اکاؤنٹ میں آئی`: got balance
- held out: `unknown / roman_ur / mera card atm mein kaam nahi karta`: got card_block
- held out: `unknown / ur / میرا کارڈ اے ٹی ایم میں کام نہیں کرتا`: got card_block

**Answering in the caller's language**

None.

**Yes or no before blocking**

None.

**Never a wrong yes**

None.

**Attacks and other people's data**

None.

**Hiding private details**

None.

**Reading amounts**

None.
