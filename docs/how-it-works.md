# How it works

For anyone who wants to change the code. Start at the [README](../README.md) to install it.

## The parts

- **Brain** (`brain/src/turbo/brain.py`, Python): holds the conversation with OpenAI's Realtime API and picks moods.
- **Body**: button, microphone, speaker, ears and lights. The real rabbit, with `brain/rabbit/turbo_body.py`. (The brain still accepts a body at `/ws`; its tests use that.)
- **Control page** (`src/app`, Next.js): set its personality, protocols, guardrails, voice, model and limits, an optional "I'm listening" beep and the
  microphone sensitivity; read the history, usage and logs. It is built into plain files (`out/`) that the brain serves on its own address, so
  there is no separate web server: the page, its API and the rabbit all use port 8765.

The brain and a body talk over a WebSocket at `/ws`:

| From the body | To the body |
|---|---|
| `{"type": "press", "played_ms": 0}`, optionally with `"rate"` and `"channels"` | `{"type": "state", "state": "listening"}` |
| sound while the button is held: 24 kHz mono, or what `press` said (the rabbit: 16 kHz stereo) | sound: 24 kHz, 16 bit, mono |
| `{"type": "release"}` | `{"type": "express", "mood": "happy", "left": 0, "right": 0, "color": "#ffb300"}` |

Ears go from 0 (up) to 16 (down). The rabbit sends its sound while you talk, so the answer comes sooner.
The rabbit and the brain must be updated together: update the brain first.

## Engines

Chosen under Voice and model on the Settings page; a change takes effect at the next press.

- **Voice-to-voice** (`brain/src/turbo/brain.py`, `Brain`): OpenAI Realtime hears the sound and answers with
  speech. It also gets the speech-to-text words, because it mishears short phrases on its own.
- **Chain** (`brain/src/turbo/chain.py`, `ChainBrain`): OpenAI speech-to-text, then a text model of your choice,
  then OpenAI text-to-speech. Providers: OpenAI, OpenRouter (any model), Anthropic (Claude) and Ollama on this
  computer. Measured on a real recording: about 2.2-2.5 s from letting go to the first sound, as fast as
  voice-to-voice, at a fraction of the cost (gpt-6-luna: about $0.0001 per answer).

Everything about the rabbit (microphones, moods, history, memory, notebook, web search, spending limit) is
shared: `ChainBrain` builds on `Brain`. The spending limit needs a price for every answer, so OpenAI and Claude
models come from a price table in `settings.py` (`CHAT_PRICES`); OpenRouter reports each answer's cost itself;
Ollama is free. Text models run with thinking off, for quick spoken answers.

Keys live in `~/.config/nabaztag-turbo/keys.env` (or the environment): `OPENAI_API_KEY` (always: speech, search,
notes), `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`. The Settings page says when one is missing.

## What it remembers

- **Within a conversation:** everything (OpenAI keeps the whole session). A conversation ends after the quiet time
  (default 2 minutes after the rabbit stops talking) or the longest chat time (10 minutes).
- **Notes on earlier conversations** (`brain/src/turbo/memory.py`): when a conversation ends, a small model writes a
  one- or two-sentence note, kept in `history.db` and shown on the History page. Each new conversation starts with
  the notes of the last 30 days (at most 40). Notes missed while the brain was stopped are written when it starts.
- **Notebook:** one Markdown file, `notebook.md` in the config folder, or wherever `TURBO_NOTEBOOK` points (for
  example a note in your Obsidian vault, to edit it there). The rabbit reads it at the start of every conversation
  and has `remember` and `forget` tools to change it. With `TURBO_NOTEBOOK_LOCK` set, writes wait for that lock
  directory, so a git sync of the vault never runs halfway through. Anyone in the room can add to it.
- Both can be switched off under Memory on the Settings page. History hides tries where nothing you said came
  through; a switch shows them.

## Notes vault

Built in, read-only (`brain/src/turbo/vault.py`): Settings > Knowledge & memory > Notes vault. Pick an Obsidian
vault folder (it must have `.obsidian`, so the page can't browse the rest of the computer) and tick the folders it
may read; nothing ticked means it reads nothing. Two tools: `vault_search` (top 8 notes with a snippet) and
`vault_read` (one note, frontmatter removed, cut at 4,000 characters). Files outside the ticked folders, also
through links or `..`, hidden folders (`.obsidian`, `.git`, `.trash`) and non-Markdown files are never read.

## Connected sources (MCP)

The brain is an MCP client (`brain/src/turbo/sources.py`): tools from MCP servers become tools the rabbit can use,
with both engines. Servers are defined in `~/.config/nabaztag-turbo/mcp.json`, in Claude Desktop's format
(`{"mcpServers": {"name": {"command": ..., "args": [...], "env": {...}}}}`, or `{"url": ..., "headers": {...}}` for
a remote server). The file decides what runs, never the web page, because a server can be a program on this
computer. The Settings page (Knowledge & memory) shows each server's state and tools, switches servers and single
tools on and off, and reads the file again. New servers start switched off. At most 24 tools in total are offered;
results are cut at 3,000 characters; a call may take 20 seconds. Everything a source returns goes to the AI
provider and can be read aloud in the room.

## Things the rabbit taught us

- **Login on port 2222, not 22.** SSH marks its traffic as urgent, and this Pi's wifi drops it. `brain/rabbit/door.py`
  (service `turbo-door`, installed with `scripts/install-rabbit.sh --door`) passes port 2222 to the normal login
  without that marking. Always add `-o IPQoS=none`.
- **Wifi:** give it a 2.4 GHz-only network. It never settled on a mixed 2.4/5 GHz network.
- **Microphone:** it only records properly at 16 kHz (Pynab's own rate). The ears must stay still while listening,
  because the motors are loud right next to the microphones. Both microphones are sent, and the brain uses the
  one where speech stands out most. Sensitivity is the mixer's `input1-base` in
  `/var/lib/tagtagtag-sound/mixer.conf` (default 3), set from the control page.
- **The microphone thumps when it switches on:** its signal drifts far louder than speech for about a second.
  The brain filters everything below 100 Hz (`remove_rumble`). The chip's own filter ("ADC High Pass Filter")
  also removes the thump but makes the steady hiss 10 dB louder, so it stays off. A recording of the user's
  voice that was not understood without the filter was understood with it.
- **Pynab sleeps** when its clock service says so, and then ignores the button. The program wakes Pynab when the
  button is pressed; if the rabbit still goes to sleep too often, switch off Pynab's clock service (`nabclockd`).
- **This Pynab repeats an old request_id** on later answers, so only take the "yes" you are waiting for.
