# Evaluation report

Made by `python -m evals.run`. The cases and the rules had the same author, so treat the held-out scores as a
good sign, not as proof. Phrases from real callers are the next step.

| Feature | Cases | Tuning half | Held-out half | Pass mark | Result |
|---|---|---|---|---|---|
| Understanding the request | 198 | 99/99 (100%) | 98/99 (99%) | 95% | PASS |
| The same, on phrases written after the engine was frozen | 83 | - | 70/83 (84%) | 95% | **FAIL** |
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

- held out: `balance / roman_ur / mujhe batain ke mere pas kitne paise reh gaye hain`: got unknown

**The same, on phrases written after the engine was frozen**

- held out: `balance / en / I'm at the shop, do I have 5000 in there`: got unknown
- held out: `balance / roman_ur / paise khatam to nahi ho gaye mere`: got unknown
- held out: `balance / ur / میرے پیسے ختم تو نہیں ہو گئے`: got unknown
- held out: `balance / ur / باقی رقم بتا دیں`: got transactions
- held out: `transactions / en / has my refund arrived`: got unknown
- held out: `transactions / en / list everything I paid for this week`: got unknown
- held out: `transactions / roman_ur / refund aaya ya nahi mera`: got unknown
- held out: `transactions / ur / آج اکاؤنٹ سے کتنے پیسے گئے`: got balance
- held out: `transactions / ur / کیا میرا ریفنڈ آ گیا`: got unknown
- held out: `unknown / en / what's the minimum balance for a savings account`: got balance
- held out: `unknown / en / my card has the wrong name on it`: got card_block
- held out: `unknown / roman_ur / bahar paise kaise bhejoon`: got transactions
- held out: `unknown / roman_ur / card ka rang kaisa hota hai`: got card_block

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
