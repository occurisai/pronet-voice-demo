# Recording real callers

Computer voices can't tell us how the agent copes with real people, so this is the most useful thing you can add.
About 10 minutes per person.

1. Ask 3 to 5 people who speak Urdu day to day: men and women, different ages, different home cities.
2. Give them `phrases.csv`. They say each line on a phone, the way they would to a bank, not like reading aloud.
   Changing the words is fine. Please don't say real names, account numbers or PINs.
3. Half the lines in a quiet room, half with a TV, fan or street in the background.
4. One file per line, in any common format (.m4a, .mp3, .wav, .ogg), named by person and line: `p1-01.m4a`, `p1-02.m4a`,
   `p2-01.m4a`. Use p1, p2 and so on, never the person's name.
5. Put the files in this folder. Git ignores them, so they stay on this PC.
6. Run `python -m evals.listen --real`. It prints how many were understood, by kind of speech.

Tell each person what the recordings are for, and delete them if they ask.
