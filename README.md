# Nabaztag Turbo

A new brain for the Nabaztag:tag rabbit. Hold its head button, talk, and it talks back, with an AI voice,
moving ears and coloured lights.

The rabbit runs [Pynab](https://github.com/nabaztag2018/pynab) on a TagTagTag board, which looks after its wifi,
button, ears and lights. Nabaztag Turbo adds the conversation: a small program on the rabbit, and a "brain" on a
computer at home that talks to the AI.

- **Pick how it answers:** OpenAI's voice-to-voice model, or speech-to-text with any text model (OpenAI,
  OpenRouter, Anthropic's Claude, or a local model through Ollama) and text-to-speech.
- **Give it a personality:** name, character, humour, sass, rules it must follow, fixed routines.
- **Let it know things:** web search, notes on earlier conversations, a notebook it keeps when asked, a read-only
  Obsidian vault (only the folders you choose), and any MCP server.
- **Keep it in check:** a daily spending limit, history you can read and delete, and logs of what the rabbit and
  the brain did.

An unofficial community project. Nabaztag is a trademark of its owners; this project is not affiliated with them.

## What you need

- A Nabaztag:tag with a [TagTagTag](https://www.tagtagtag.fr) board and a Raspberry Pi Zero W, running Pynab.
- A computer at home for the brain (macOS or Linux), with [uv](https://docs.astral.sh/uv/) and
  [pnpm](https://pnpm.io).
- An OpenAI API key with credit (always needed for speech), plus an OpenRouter or Anthropic key if you want those
  models.

## Quick start

**1. Start the brain**, on a computer that stays on. Either with Docker:

```
git clone https://github.com/gcb2018/nabaztag-turbo && cd nabaztag-turbo
mkdir -p config && echo "OPENAI_API_KEY=sk-..." > config/keys.env
TURBO_HOSTS=192.168.1.20 docker compose up -d      # the address you'll open the page with
docker compose logs | grep "Page password"
```

Or without Docker (macOS or Linux; needs git, [uv](https://docs.astral.sh/uv/) and Node.js 20+), as a background
service that starts again after a restart:

```
git clone https://github.com/gcb2018/nabaztag-turbo && cd nabaztag-turbo
scripts/install.sh            # asks for your OpenAI key once; --no-service to only build
```

**2. Put it on the rabbit**, from the same computer. The rabbit needs Pynab and SSH access:

```
scripts/install-rabbit.sh root@192.168.1.30     # --dry-run first if you like
```

It copies the rabbit's program, tells it the brain's address and its token, installs the `turbo-body` service and
waits until the rabbit has connected. With Docker, run it from the clone with the same `config` folder:
`TURBO_CONFIG_DIR=./config scripts/install-rabbit.sh root@<rabbit>` (needs python3 on this computer).

**3. Open the page** at `http://<brain>:8765`, choose how it answers and who it is, and hold the rabbit's head
button to talk. Running either script again updates.

## How it fits together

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

## Engines: how it answers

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

## How it runs

- **Brain:** a small Python server (`brain/`, run with [uv](https://docs.astral.sh/uv/)) on any computer at home.
  It serves the control page, its API and the rabbit's connection on one port (8765). Python, by choice: the rabbit
  runs Python too, and Python's share of the waiting time is under a tenth of a second.
- **Control page:** `http://<brain>:8765`. From the brain's own computer no password is needed; from other
  computers it asks for the page password (any user name), in `page.password` in the config folder.
- **Rabbit:** a Nabaztag:tag with a TagTagTag board and a Raspberry Pi Zero W, running Pynab. Our program
  (`brain/rabbit/turbo_body.py`) runs next to Pynab as `/opt/turbo/body.py` (service `turbo-body`), with
  `/opt/turbo/body.json` holding the brain's address and the rabbit's token.
- **Recordings:** the last 20 things said to the rabbit are kept as WAV files in `recordings/` in the config folder,
  exactly as the AI heard them, to listen back when it mishears. Older ones are deleted.

### Config folder

Everything private lives in `~/.config/nabaztag-turbo` (or `TURBO_CONFIG_DIR`), never in this repo:
`keys.env` (API keys), `page.password` and `body.token` (made on first start), `settings.json`, `history.db`
(conversations, costs, logs), `mcp.json` (connected sources), `notebook.md` and `recordings/`.

| Environment variable | What it does |
|---|---|
| `TURBO_PORT` | Port, default 8765 |
| `TURBO_LAN=1` | Listen on the home network, so the rabbit and other computers can connect |
| `TURBO_HOSTS` | Comma-separated names and addresses the page may be opened by, e.g. `192.168.1.20,brain.local` |
| `TURBO_CONFIG_DIR` | Config folder, default `~/.config/nabaztag-turbo` |
| `TURBO_WEB` | Built page folder, default `out/` next to `brain/` |
| `TURBO_NOTEBOOK` | Notebook file, default `notebook.md` in the config folder |
| `TURBO_NOTEBOOK_LOCK` | Lock directory to wait for before writing the notebook (e.g. a vault sync's lock) |
| `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY` | Keys; or put them in `keys.env` |

### Updating

A restart cuts a conversation off, so check nobody is talking to the rabbit first. `git pull`, then run the same
command you installed with: `docker compose up -d --build`, or `scripts/install.sh`, and
`scripts/install-rabbit.sh <rabbit>` when the rabbit's program changed. By hand:

```
pnpm install && pnpm build                         # the page; live straight away
cd brain && uv sync --no-dev --frozen              # then restart the brain, only when it changed
```

### Things this rabbit taught us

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
- **Pynab sleeps** when its clock service says so, and then ignores the button. The clock service is switched off;
  the program also wakes Pynab when the button is pressed. `/opt/turbo/extras-on.sh` switches the extras back on.
- **This Pynab repeats an old request_id** on later answers, so only take the "yes" you are waiting for.

## Run it yourself

Needs uv, pnpm and an OpenAI key with credit (`OPENAI_API_KEY=...` in `~/.config/nabaztag-turbo/keys.env`).
Build the page once (`pnpm install && pnpm build` in this folder), then run `uv run turbo` in `brain/` and open
http://localhost:8765. Add `TURBO_LAN=1` and `TURBO_HOSTS` so the rabbit and other computers can connect.

## Test it

```
pnpm test && pnpm lint && pnpm typecheck                 # the page
cd brain && env -u OPENAI_API_KEY uv run pytest -q       # the brain
```

`brain/tests/live.py` asks the real AI one question, which costs a few cents.

## Credits and licence

- [Pynab](https://github.com/nabaztag2018/pynab) (GPL-3.0) runs the rabbit; Nabaztag Turbo's rabbit program
  talks to it over its local protocol and includes none of its code.
- The [TagTagTag](https://www.tagtagtag.fr) board and the Nabaztag 2018 community brought the rabbits back.

Nabaztag Turbo is released under the MIT licence: see [LICENSE](LICENSE).
