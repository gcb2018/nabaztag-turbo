#!/usr/bin/env bash
# Install the Nabaztag Turbo brain on this computer (macOS or Linux), without Docker.
#
#   git clone https://github.com/gcb2018/nabaztag-turbo && cd nabaztag-turbo && scripts/install.sh
#
# Builds the page and the brain, asks once for an OpenAI key, and runs the brain as a background service
# (launchd on macOS, a systemd user service on Linux) that starts again after a restart.
#
# Options:
#   --no-service     build and set up only; start it yourself with: brain/.venv/bin/turbo (with TURBO_LAN=1)
#   --print-service  print the service file that would be installed, and change nothing
#   --hosts LIST     names and addresses you open the page with (default: this computer's address and name)
#
# Environment: TURBO_PORT (default 8765), TURBO_CONFIG_DIR (default ~/.config/nabaztag-turbo).
set -euo pipefail

say() { printf '%s\n' "$*"; }
fail() { printf 'Stopped: %s\n' "$*" >&2; exit 1; }

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${TURBO_PORT:-8765}"
CONFIG="${TURBO_CONFIG_DIR:-$HOME/.config/nabaztag-turbo}"
SERVICE=yes
HOSTS=""
while [ $# -gt 0 ]; do
  case "$1" in
    --no-service) SERVICE=no ;;
    --print-service) SERVICE=print ;;
    --hosts) HOSTS="${2:?--hosts needs a list}"; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) fail "unknown option $1 (see --help)" ;;
  esac
  shift
done

OS="$(uname -s)"
[ "$OS" = Darwin ] || [ "$OS" = Linux ] || fail "this script knows macOS and Linux; on other systems use Docker (compose.yaml)."

# --- where the page will be opened from ---
lan_ip() {
  if [ "$OS" = Darwin ]; then
    for i in en0 en1 en2; do ipconfig getifaddr "$i" 2>/dev/null && return; done
  else
    hostname -I 2>/dev/null | awk '{print $1}'
  fi
}
IP="$(lan_ip || true)"
NAME="$(hostname -s 2>/dev/null || hostname)"
[ -n "$HOSTS" ] || HOSTS="${IP:+$IP,}$NAME,$NAME.local"

# --- the background service ---
if [ "$OS" = Darwin ]; then
  UNIT="$HOME/Library/LaunchAgents/io.github.nabaztag-turbo.brain.plist"
  unit_text() {
    cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>io.github.nabaztag-turbo.brain</string>
  <key>ProgramArguments</key><array><string>$REPO/brain/.venv/bin/turbo</string></array>
  <key>WorkingDirectory</key><string>$REPO/brain</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>TURBO_LAN</key><string>1</string>
    <key>TURBO_HOSTS</key><string>$HOSTS</string>
    <key>TURBO_PORT</key><string>$PORT</string>
    <key>TURBO_CONFIG_DIR</key><string>$CONFIG</string>
    <key>PYTHONUNBUFFERED</key><string>1</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/nabaztag-turbo.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/nabaztag-turbo.log</string>
</dict>
</plist>
EOF
  }
else
  UNIT="$HOME/.config/systemd/user/nabaztag-turbo.service"
  unit_text() {
    cat <<EOF
[Unit]
Description=Nabaztag Turbo brain
After=network-online.target

[Service]
ExecStart=$REPO/brain/.venv/bin/turbo
WorkingDirectory=$REPO/brain
Environment=TURBO_LAN=1 "TURBO_HOSTS=$HOSTS" TURBO_PORT=$PORT "TURBO_CONFIG_DIR=$CONFIG" PYTHONUNBUFFERED=1
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
EOF
  }
fi

if [ "$SERVICE" = print ]; then
  say "Would install $UNIT:"
  unit_text
  exit 0
fi

# --- tools ---
command -v git >/dev/null || fail "git is needed."
command -v uv >/dev/null || fail "uv is needed: see https://docs.astral.sh/uv/getting-started/installation/"
command -v node >/dev/null || fail "Node.js 20 or newer is needed: see https://nodejs.org"
node -e 'process.exit(+process.versions.node.split(".")[0] >= 20 ? 0 : 1)' || fail "Node.js 20 or newer is needed (found $(node -v))."
if command -v pnpm >/dev/null; then PNPM=(pnpm); elif command -v corepack >/dev/null; then PNPM=(corepack pnpm); else
  fail "pnpm is needed: run 'corepack enable' (comes with Node.js) or see https://pnpm.io/installation"; fi

# --- build ---
say "Building the page…"
(cd "$REPO" && "${PNPM[@]}" install --frozen-lockfile --silent && "${PNPM[@]}" build >/dev/null)
say "Setting up the brain…"
(cd "$REPO/brain" && uv sync --no-dev --frozen --quiet)

# --- config and key ---
mkdir -p "$CONFIG" && chmod 700 "$CONFIG"
has_key() { [ -n "${OPENAI_API_KEY:-}" ] || grep -qs '^OPENAI_API_KEY=.' "$CONFIG/keys.env" "$CONFIG/openai.env"; }
if ! has_key; then
  if [ -t 0 ]; then
    printf 'OpenAI API key (needed for speech; typing is hidden, Enter to skip): '
    read -rs KEY; echo
    if [ -n "$KEY" ]; then
      umask 077; printf 'OPENAI_API_KEY=%s\n' "$KEY" >> "$CONFIG/keys.env"; unset KEY
      say "Saved in $CONFIG/keys.env."
    fi
  fi
  has_key || say "No OpenAI key yet: add OPENAI_API_KEY=... to $CONFIG/keys.env later."
fi

if [ "$SERVICE" = no ]; then
  say ""
  say "Ready. Start it with:"
  say "  cd $REPO/brain && TURBO_LAN=1 TURBO_HOSTS=$HOSTS${TURBO_PORT:+ TURBO_PORT=$PORT}${TURBO_CONFIG_DIR:+ TURBO_CONFIG_DIR=$CONFIG} .venv/bin/turbo"
  exit 0
fi

# --- start the service (stopping our own first, when this is an update) ---
if [ "$OS" = Darwin ]; then
  launchctl bootout "gui/$(id -u)" "$UNIT" 2>/dev/null || true
else
  systemctl --user stop nabaztag-turbo.service 2>/dev/null || true
fi
sleep 1
if command -v lsof >/dev/null && lsof -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  fail "something already listens on port $PORT (another brain?). Stop it, or use TURBO_PORT."
fi
mkdir -p "$(dirname "$UNIT")"
unit_text > "$UNIT"
if [ "$OS" = Darwin ]; then
  launchctl bootstrap "gui/$(id -u)" "$UNIT"
else
  systemctl --user daemon-reload
  systemctl --user enable --now nabaztag-turbo.service
  say "(To keep it running after you log out: sudo loginctl enable-linger $USER)"
fi

for _ in $(seq 30); do
  curl -fs -o /dev/null "http://localhost:$PORT/" && break
  sleep 1
done
curl -fs -o /dev/null "http://localhost:$PORT/" || fail "the brain did not start; see $([ "$OS" = Darwin ] && echo "$HOME/Library/Logs/nabaztag-turbo.log" || echo "journalctl --user -u nabaztag-turbo")"

say ""
say "The brain runs. Open http://localhost:$PORT here${IP:+, or http://$IP:$PORT from other computers}."
say "Password for other computers (any user name): $(cat "$CONFIG/page.password" 2>/dev/null || echo 'in page.password')"
say "Next, connect the rabbit:  scripts/install-rabbit.sh root@<the rabbit's address>"
