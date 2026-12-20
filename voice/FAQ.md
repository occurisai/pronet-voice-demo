# Common questions: how the bank approves an answer

The agent recognises 24 kinds of common question (voice/faq.py), such as branch timings, opening an account, charges
or zakat. It never answers one from its own knowledge. Until the bank approves an answer, it says it doesn't have the
bank's approved information yet and offers a person.

To approve an answer, edit `voice/faq_answers.json` for that topic:

```json
"branch_timings": {
  "status": "approved",
  "en": "Our branches are open Monday to Friday, nine in the morning to five in the evening.",
  "ur": "ہماری برانچیں پیر سے جمعہ، صبح نو بجے سے شام پانچ بجے تک کھلی رہتی ہیں۔",
  "roman": "Hamari branchein peer se jumma, subah nau baje se shaam paanch baje tak khuli rehti hain.",
  "approved_by": "Name, role, bank",
  "approved_on": "2026-12-20"
}
```

- All three languages and both approval fields are required, or the server won't start.
- Write numbers as words, the way they should be spoken. Keep each answer to two short sentences: it is heard, not read.
- A native speaker reviews the Urdu and Roman Urdu before approval.
- Rates, fees and limits change: give each a review date, and set `status` back to `pending` when unsure.

The topics' scores: `evals/faq` and `evals/faq_fresh` (unseen), pass mark 95%. Questions were written from the kinds in
public banking intent sets (BANKING77, CLINC150 banking, Bitext retail banking), in Urdu, Roman Urdu and English.
