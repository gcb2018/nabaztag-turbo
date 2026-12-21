# Ideas to make the rabbit better

Written on 2026-12-20, after the first evening with the real rabbit. Roughly in order of value.

## Talking

1. **Done (2026-12-21): a small sound when it starts listening,** a setting on the page. The green light is easy to miss; a short "bip" (Pynab has
   `asr/listen.mp3`) makes it clear when to start talking. Play it before recording, so it is not recorded.
2. **Shorter wait after you let go.** Done (2026-12-21): the rabbit sends the recording while you talk.
   Still open: keep the connection to OpenAI warm between turns.
3. **Hands-free follow-up.** After it answers, listen for a few seconds without the button, so a short
   back-and-forth does not need a press each time. Needs echo handling: the speaker is right next to the microphones.
4. **Better microphone setting.** Done (2026-12-21): a sensitivity setting on the page. Still open:
   automatic calibration, like the one in another TagTagTag project (pynab-rs) that tries gains and picks the best. Much of the clipping (peak 0 dB) turned out to be the start-up thump, now
   filtered in the brain; whether the +29 dB boost is still too much needs a few real recordings.
5. **Memory.** Let it remember a few facts between conversations (names, preferences), stored next to the brain,
   visible and deletable on the settings page.

## Its body

6. **Fix the right ear.** Pynab reports it broken: probably the cable on the board or the motor's position sensor.
7. **Moods that look good.** The lights are set once per mood; a slow pulse while thinking and a sparkle when
   happy would make it feel alive. Pynab choreographies support timed steps.
8. **Volume from the page**, so you do not need the knob on its back.

## Running it

9. **Check the rabbit's program is up to date from the page,** and update it from there, instead of over SSH.
10. **A real daily budget per person or per day of the week**, and a warning light when the budget is nearly used.
11. **Home Assistant:** announce things through the rabbit (doorbell, washing machine), as an extra tool the
    model can use or as messages Home Assistant sends to the brain.
12. **Tests on the real hardware:** a test mode that plays a known sentence through the speaker and checks the
    microphone hears it. Tried: the speaker's own start-up click, right next to the microphones, swamps a quiet
    sentence, so such a test needs the speaker opened (and clicked) before the recording starts.
