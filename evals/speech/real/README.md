# Recording real callers

Computer voices can't tell us how the agent copes with real people, so this is the most useful thing you can add.
About 5 minutes per person and setting.

1. Run `python -m evals.record` and open http://localhost:8000/record on this PC.
2. Give each person a code (p1, p2 and so on), never their name.
3. They say the 30 phrases the way they would to a bank, not like reading aloud. Small changes in wording are fine.
   Please don't say real names, account numbers or PINs.
4. Record once in a quiet room, then again with a TV, fan or street in the background.
5. Press "Run test on my recordings". `python -m evals.listen --real` scores everybody's together.

Best with 3 to 5 people who speak Urdu day to day: men and women, different ages, different home cities.

**Saving whole calls:** the call page at http://localhost:8000 has a "Save this call for testing" box, off by default. It
keeps each recording and the masked trace in `calls/<date and time>/`. Nothing said at the PIN step is kept. Only
`python -m evals.record` offers it. Tell the caller before you tick it.

Everything from the recording page is saved here as `<code>/<quiet or noisy>/<line>.wav`, with the details in `labels.csv`. Git ignores it, so it
stays on this PC. Tell each person what the recordings are for. If they ask, delete their folder and their rows in
`labels.csv`.
