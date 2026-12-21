# Showing the demo to Pronet

One page for the meeting. Everything shown is made up: customers, balances, PINs and the bank.

## Before the meeting (30 minutes ahead)

1. Plug the laptop in. Close other programs: the voice runs on the processor and slows down when it shares it.
2. Start the cloned voice, if it is used (see "Which voice" below), and wait for `ready` at http://localhost:8030/health.
3. Start the demo with `python server.py`. It is ready when the log says `Ready`. The first start after a change
   prepares the fixed sentences, which takes a few minutes.
4. Make one test call with customer 03000000001 and PIN 4821, in a quiet room, with the headset or mic you will use.
5. Open http://localhost:8000/supervisor in a second tab.

## Which voice

| Voice | How | Say about it |
|---|---|---|
| Azure Uzma | `TTS_PROVIDER=azure` and a key in `.env` | Microsoft's voice. Reply text goes to Microsoft |
| Cloned | `TTS_PROVIDER=cloned`, with `voice_server/server.py` running | A team member's own voice, with their agreement, made on this machine. **Its model is licensed for non-commercial use only**, so it shows what a custom voice sounds like. Production needs a licensed voice |
| MMS | `TTS_PROVIDER=mms`, or no key | Robotic. Only a fallback |

The cloned voice falls back to Azure, then MMS, for any sentence that wasn't made ahead.

## The call (about 3 minutes)

1. On http://localhost:8000, enter caller number **03000000001** and press Call. The agent greets in Urdu.
2. Hold the button and say: **"Mujhe balance inquiry karni hai"** (or "balance batayein").
3. It asks for the PIN. Type **4821** on the keypad on screen. The PIN is never spoken back or saved.
4. It says the balance, **Rs 1,84,250**, and offers the recent transactions.
5. Say **"haan"**. It reads the last three.
6. Say **"shukriya, bas"**. It says goodbye.

If a spoken answer is misheard, press **1 for yes, 2 for no**. That always works.

Optional, if there is time:
- **Two accounts:** 03000000006, PIN 5182. The balance reply gives both.
- **Block a card:** "mera card chori ho gaya hai" on any customer. It asks to confirm before blocking.
- **A person takes over:** during a call, press Take over on the supervisor page and type a reply.
- **Three wrong PINs** lock the account. A restart unlocks it.

## What to say, and what not to

Say:
- It replaces the IVR menu: the caller says what they want in Urdu, English or Roman Urdu, instead of pressing through menus.
- The PIN is entered on the keypad, never spoken, and never logged.
- Speech is understood on our own machine. The answers come from fixed, checked sentences, so it can't make up a balance.
- Connecting it to their phone line and core banking is the next step, and we have a plan for it.

Don't say:
- That it is connected to a real bank or phone line. It uses a made-up bank on this laptop.
- That it is ready for production. Spoken Urdu has been scored mostly on computer voices, not real callers yet.
- That everything stays on our server, if the Azure voice is on.
- Any accuracy number we haven't measured on real callers.

## Questions to ask Zia

- Which phone system do they run (Asterisk, Avaya, Cisco, another), and can it pass a call to us over SIP?
- Which core banking system do their banks use, and is there a test (sandbox) connection?
- Which requests come in most: balance, card block, statement, complaint?
- How many calls a day, and at what peak?
- Must everything run in Pakistan, or inside the bank's own data centre?
- Who would we test with first, and when?

## If something goes wrong

| Problem | Fix |
|---|---|
| No sound | Check the laptop volume, then reload the page and call again |
| "One moment" for a long time | The processor is busy. Close other programs. Use the keypad to keep the call moving |
| It keeps mishearing | Speak closer to the mic, or press 1 and 2 |
| The page won't load | Restart `python server.py` |
