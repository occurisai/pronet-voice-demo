# The agent on a phone line

`phone/bridge.py` connects real calls from Asterisk to the agent with Asterisk's AudioSocket. It is built and tested
against a pretend Asterisk (`evals/phone`, 36 calls, and `tests/test_phone.py`), **not yet against a real one**.

## Try it

1. In `.env`: `PHONE_PORT=9092`, and `PHONE_ALLOWED_HOSTS` set to the Asterisk server's address.
   The voice must be on (`VOICE=1`), because the agent has to speak.
2. Start `python server.py`. It logs "Phone line listening".
3. On Asterisk, load `asterisk/extensions.conf` and point a test number at `[pronet-agent]`.
4. Call it. The call appears on the supervisor page like any other.

## What it does

| | |
|---|---|
| Who is calling | Asterisk sends the caller's number before the audio. `+92 300...`, `92300...` and `0300...` all work; anything else goes to the old menu |
| The PIN | Keypad digits only, ended by `#`, by the fourth digit, or 5 seconds after the last one. While the agent waits for the PIN, the caller's audio is dropped as it arrives |
| When the caller stops talking | 0.7 s of quiet after at least 0.25 s of voice. The bar for "voice" rises with the line's background noise, and a steady hum is learnt as background |
| Barge-in | Talking over the agent for 0.3 s stops it. Turn off with `PHONE_BARGE_IN=0` if the line's echo sets it off |
| A person | The audio ends and Asterisk is told `queue` |
| Anything fails | Asterisk is told `ivr`, so the caller reaches the old menu instead of a dead line |
| Supervisor | Takeover and typed words work as on the web: the agent's voice says them on the call |

## Still to do with a real phone system

- Check that your Asterisk sends keypad digits over AudioSocket (frame kind 0x03).
- Measure echo on real lines before relying on barge-in.
- Replace `Queue(bank-agents)` with the bank's Avaya transfer, and send it a short summary.
- A supervisor's own voice, rather than typed words, needs the phone system too.
