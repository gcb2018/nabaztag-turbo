# Nabaztag Turbo

A new brain for the Nabaztag:tag rabbit. Hold its head button, talk, and it talks back, with an AI voice,
moving ears and coloured lights.

- **Any AI:** OpenAI's voice-to-voice model, or any text model (OpenAI, OpenRouter, Claude, or a local one via Ollama).
- **Its own personality:** name, character, rules and fixed routines, set on a web page.
- **It knows things:** web search, memory of earlier conversations, a notebook, a read-only Obsidian vault and MCP
  servers.
- **Under control:** a daily spending limit, plus history, usage and logs on the web page.

An unofficial community project, built on the work of the Nabaztag community (see [Credits](#credits-and-licence)).

## What you need

- A Nabaztag:tag with a [TagTagTag](https://www.tagtagtag.fr) board, running [Pynab](https://github.com/nabaztag2018/pynab).
- A computer at home that stays on (macOS or Linux), with Docker, or with git, [uv](https://docs.astral.sh/uv/) and
  Node.js 20+.
- An OpenAI API key (needed for speech), plus an OpenRouter or Anthropic key if you want those models.

## Quick start

Keep port 8765 on a trusted home network. The page and rabbit use unencrypted connections.
See [security and private reporting](SECURITY.md) before connecting a vault or other services.

**1. Start the brain.** With Docker:

```
git clone https://github.com/gcb2018/nabaztag-turbo && cd nabaztag-turbo
mkdir -p config && chmod 700 config
touch config/keys.env && chmod 600 config/keys.env
nano config/keys.env  # add OPENAI_API_KEY= followed by your key
TURBO_HOSTS=192.168.1.20 docker compose up -d      # the address you'll open the page with
docker compose exec brain cat /config/page.password
```

Or without Docker, as a background service:

```
git clone https://github.com/gcb2018/nabaztag-turbo && cd nabaztag-turbo
scripts/install.sh            # asks for your OpenAI key once
```

**2. Put it on the rabbit**, from the same computer (the rabbit needs SSH access):

```
scripts/install-rabbit.sh root@192.168.1.30     # --dry-run first if you like
```

It installs the rabbit's program, connects it to the brain and waits until it's online. With Docker, put
`TURBO_CONFIG_DIR=./config` in front.

**3. Open `http://<brain>:8765`**, choose how it answers and who it is, then hold the rabbit's head button and talk.

To update: `git pull`, then run the same commands again. A restart cuts off a conversation in progress.

## Send a spoken message

Open **Send message** on the control page, type up to 500 characters and choose **Read aloud**.
The brain sends the text to OpenAI for speech in the saved voice and speed. It counts toward the
daily limit and stays out of conversation history. A button press can interrupt playback.

From the computer running the brain, you can also use:

```sh
curl -fsS http://127.0.0.1:8765/api/speak -H 'Origin: http://127.0.0.1:8765' \
  -H 'Content-Type: application/json' -d '{"text":"Dinner is ready!"}'
```

A chime precedes each message. The response includes `confirmed: true` when the rabbit’s audio player
finishes successfully. Older body software reports delivery only (`confirmed: false`).
Messages are never queued for later. An offline rabbit returns HTTP 503 and a busy or sleeping one returns 409.

## Configuration

Most settings are on the web page. The local configuration and history live in `~/.config/nabaztag-turbo`: API keys in
`keys.env`, MCP servers in `mcp.json`, the page password in `page.password` (needed from other computers, any user
name), plus history, the notebook and the last 20 recordings.

| Environment variable | What it does |
|---|---|
| `TURBO_PORT` | Port, default 8765 |
| `TURBO_LAN=1` | Listen on the home network, so the rabbit and other computers can connect |
| `TURBO_VAULT_DIR` | Allow one Obsidian vault at this absolute path. Defaults to allowing `~/vault` and `/vault`. |
| `TURBO_HOSTS` | Names and addresses the page may be opened by, e.g. `192.168.1.20,brain.local` |
| `TURBO_CONFIG_DIR` | Config folder, default `~/.config/nabaztag-turbo` |
| `TURBO_NOTEBOOK` | Notebook file, e.g. a note in your Obsidian vault (default `notebook.md` in the config folder) |
| `TURBO_NOTEBOOK_LOCK` | Lock directory to wait for before writing the notebook, e.g. a vault sync's lock |
| `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY` | Keys, if not in `keys.env` |

## Troubleshooting

- **SSH to the rabbit drops:** some rabbits' wifi drops SSH traffic. Add `-o IPQoS=none`, or install a second
  login on port 2222 with `scripts/install-rabbit.sh --door` and use `-p 2222`.
- **The rabbit keeps losing wifi:** give it a 2.4 GHz-only network.
- **It mishears you:** try a lower microphone sensitivity (Settings, The rabbit). The last 20 recordings are kept in
  `recordings/` in the config folder, so you can hear what the AI heard.
- **The button does nothing:** Pynab may be asleep; see [what the rabbit taught us](docs/how-it-works.md#things-the-rabbit-taught-us).

## Check security and updates

Open [Checks](https://github.com/gcb2018/nabaztag-turbo/actions/workflows/checks.yml), choose **Run workflow**,
leave **main** selected and start the run. Open the finished run for the summary. It checks known JavaScript
and Python advisories, runs tests, builds the page and lists newer direct dependencies.
Available updates alone do not fail the run. Nothing is installed on your rabbit or home server.

The same report runs Mondays at 06:17 UTC. Tests, builds and dependency audits also run on pushes to main
and pull requests. CodeQL and secret scanning report separately under
[Security](https://github.com/gcb2018/nabaztag-turbo/security). Review Dependabot proposals in
[pull requests](https://github.com/gcb2018/nabaztag-turbo/pulls).

## Development

```
pnpm install && pnpm build                               # the page (the brain serves it from out/)
cd brain && TURBO_LAN=1 uv run turbo                     # the brain, on :8765
pnpm test && pnpm lint && pnpm typecheck                 # page checks
cd brain && env -u OPENAI_API_KEY uv run pytest -q       # brain tests
```

[How it works](docs/how-it-works.md) explains the parts, the engines, memory, sources and the rabbit's quirks.

## Credits and licence

- [Pynab](https://github.com/nabaztag2018/pynab) (GPL-3.0) runs the rabbit; Nabaztag Turbo's rabbit program
  talks to it over its local protocol and includes none of its code.
- The [TagTagTag](https://www.tagtagtag.fr) board and the Nabaztag 2018 community brought the rabbits back.
- Nabaztag is a trademark of its owners; this project is not affiliated with them.

Nabaztag Turbo is released under the MIT licence: see [LICENSE](LICENSE).
