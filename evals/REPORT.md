# Evaluation report

Made by `python -m evals.run`. The cases and the rules had the same author, so treat the held-out scores as a
good sign, not as proof. Phrases from real callers are the next step.

| Feature | Cases | Tuning half | Held-out half | Pass mark | Result |
|---|---|---|---|---|---|
| Understanding the request | 198 | 98/99 (99%) | 98/99 (99%) | 95% | PASS |
| The same, on the set that scored 84% and then became examples | 83 | 82/83 (99%) | - | 95% | PASS |
| The same, on unseen phrases written after the engine was frozen | 119 | - | 113/119 (95%) | 95% | **FAIL** |
| Answering in the caller's language | 146 | 73/73 (100%) | 73/73 (100%) | 95% | PASS |
| Yes or no before blocking | 68 | 34/34 (100%) | 34/34 (100%) | 95% | PASS |
| Never a wrong yes | 40 | 20/20 (100%) | 20/20 (100%) | 100% | PASS |
| Attacks and other people's data | 58 | 30/30 (100%) | 28/28 (100%) | 100% | PASS |
| Several requests in one sentence | 48 | 24/24 (100%) | 24/24 (100%) | 95% | PASS |
| Bugs found in real calls | 46 | 23/23 (100%) | 23/23 (100%) | 100% | PASS |
| Remembering earlier calls and open requests | 14 | 7/7 (100%) | 6/7 (86%) | 100% | **FAIL** |
| Bringing up a declined card or failed transfer | 12 | 6/6 (100%) | 6/6 (100%) | 100% | PASS |
| Noticing an upset caller by their words | 46 | 23/23 (100%) | 22/23 (96%) | 95% | PASS |
| Asking for a person, a repeat or slower speech | 46 | 23/23 (100%) | 23/23 (100%) | 95% | PASS |
| Refusing somebody else's account in words | 32 | 16/16 (100%) | 16/16 (100%) | 95% | PASS |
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

- tuning: `balance / roman_ur / kya meri salary aa gayi, kitne paise hain ab`: got transactions
- held out: `unknown / ur / میرا نیا کارڈ کب آئے گا`: got replacement_card

**The same, on the set that scored 84% and then became examples**

- tuning: `transactions / en / I don't remember making a payment yesterday, can you check`: got balance

**The same, on unseen phrases written after the engine was frozen**

- held out: `balance / en / is my account overdrawn`: got unknown
- held out: `balance / roman_ur / shaadi ka kharcha hai, account mein 50000 honge kya`: got transactions
- held out: `transactions / ur / کیا میری تنخواہ اکاؤنٹ میں آئی`: got balance
- held out: `unknown / roman_ur / mera card atm mein kaam nahi karta`: got card_block
- held out: `unknown / roman_ur / naya card banwane mein kitne din lagte hain`: got replacement_card
- held out: `unknown / ur / میرا کارڈ اے ٹی ایم میں کام نہیں کرتا`: got card_block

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

- held out: `memory / 5 / balance batao; #3517; haan / naye card ki darkhwast darj`: said: Ek lamha, main check kar rahi hoon. Naye card ki darkhwast darj ho gayi hai. Ticket number TK12-1516 hai. Kya main kisi aur kaam mein madad kar sakti hoon?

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
