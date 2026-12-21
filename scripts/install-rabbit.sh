#!/usr/bin/env bash
# Put Nabaztag Turbo on a rabbit that runs Pynab, from the computer where the brain runs.
#
#   scripts/install-rabbit.sh root@192.168.1.30
#
# Copies the rabbit's program to /opt/turbo, writes the brain's address and the rabbit's token, installs the
# turbo-body service and checks that the rabbit connects to the brain. Safe to run again to update.
#
# Options:
#   --dry-run          show what would happen, change nothing
#   --brain URL        the brain's address as the rabbit reaches it (default: ws://<this computer>:8765/body)
#   --door             also install the second login door on port 2222 (for rabbits whose wifi drops SSH)
#   --ssh-port N       SSH port of the rabbit (default 22; use 2222 once the door is installed)
#
# Environment: TURBO_PORT (default 8765), TURBO_CONFIG_DIR (default ~/.config/nabaztag-turbo).
set -euo pipefail

say() { printf '%s\n' "$*"; }
fail() { printf 'Stopped: %s\n' "$*" >&2; exit 1; }

REPO="$(cd "$(dirname "$0")/.." && pwd)"
CONFIG="${TURBO_CONFIG_DIR:-$HOME/.config/nabaztag-turbo}"
PORT="${TURBO_PORT:-8765}"
DRY=no DOOR=no BRAIN="" SSH_PORT="" TARGET=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=yes ;;
    --door) DOOR=yes ;;
    --brain) BRAIN="${2:?--brain needs a URL}"; shift ;;
    --ssh-port) SSH_PORT="${2:?--ssh-port needs a number}"; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    -*) fail "unknown option $1 (see --help)" ;;
    *) TARGET="$1" ;;
  esac
  shift
done
[ -n "$TARGET" ] || fail "say which rabbit, e.g. scripts/install-rabbit.sh root@192.168.1.30"

if [ -z "$BRAIN" ]; then
  if [ "$(uname -s)" = Darwin ]; then
    for i in en0 en1 en2; do IP="$(ipconfig getifaddr "$i" 2>/dev/null)" && break; done
  else
    IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
  fi
  [ -n "${IP:-}" ] || fail "can't find this computer's address; pass --brain ws://<address>:$PORT/body"
  BRAIN="ws://$IP:$PORT/body"
fi
case "$BRAIN" in ws://*/body|wss://*/body) ;; *) fail "--brain must look like ws://<address>:$PORT/body" ;; esac

# SSH with IPQoS off: some rabbits' wifi drops traffic marked as urgent.
SSH=(ssh -o IPQoS=none -o ConnectTimeout=15)
[ -n "$SSH_PORT" ] && SSH+=(-p "$SSH_PORT")

say "Rabbit:      $TARGET"
say "Brain:       $BRAIN"
say "Login door:  $([ "$DOOR" = yes ] && echo "install (port 2222)" || echo "leave as it is")"

# --- check the rabbit before changing anything ---
CHECK="$("${SSH[@]}" "$TARGET" 'systemctl list-unit-files nabd.service >/dev/null 2>&1 && echo pynab=yes || echo pynab=no
  command -v python3 >/dev/null && echo python=yes || echo python=no
  [ "$(id -u)" = 0 ] && echo root=yes || echo root=no
  [ -f /opt/turbo/body.py ] && sha256sum /opt/turbo/body.py | cut -c1-12 || echo none' 2>&1)" || fail "can't log in to $TARGET: $CHECK"
grep -q pynab=yes <<<"$CHECK" || fail "Pynab (nabd) isn't on $TARGET; install Pynab first."
grep -q python=yes <<<"$CHECK" || fail "python3 isn't on $TARGET."
SUDO=""; grep -q root=yes <<<"$CHECK" || SUDO="sudo"
OLD="$(tail -1 <<<"$CHECK")"
NEW="$(shasum -a 256 "$REPO/brain/rabbit/turbo_body.py" 2>/dev/null || sha256sum "$REPO/brain/rabbit/turbo_body.py")"
NEW="${NEW:0:12}"
say "Program:     $([ "$OLD" = none ] && echo new || { [ "$OLD" = "$NEW" ] && echo "already up to date" || echo "update ($OLD -> $NEW)"; })"

if [ "$DRY" = yes ]; then
  say ""
  say "Dry run: would write /opt/turbo/body.py and body.json, install turbo-body.service$([ "$DOOR" = yes ] && echo ", door.py and turbo-door.service"), and restart turbo-body."
  exit 0
fi

# --- the rabbit's token, made by the brain if it doesn't exist yet ---
command -v python3 >/dev/null || fail "python3 is needed on this computer."
if [ ! -s "$CONFIG/body.token" ]; then  # the same kind of token the brain makes for itself
  mkdir -p "$CONFIG"
  (umask 077; python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' > "$CONFIG/body.token")
fi

# --- one package with everything, unpacked on the rabbit ---
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/opt/turbo" "$STAGE/etc/systemd/system"
cp "$REPO/brain/rabbit/turbo_body.py" "$STAGE/opt/turbo/body.py"
(umask 077; python3 -c 'import json, sys; print(json.dumps({"url": sys.argv[1], "token": open(sys.argv[2]).read().strip()}))' \
  "$BRAIN" "$CONFIG/body.token" > "$STAGE/opt/turbo/body.json")
cat > "$STAGE/etc/systemd/system/turbo-body.service" <<'EOF'
[Unit]
Description=Nabaztag Turbo: hold the button and talk to the AI
After=nabd.service network-online.target
Wants=network-online.target
[Service]
ExecStart=/usr/bin/python3 /opt/turbo/body.py /opt/turbo/body.json
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
EOF
if [ "$DOOR" = yes ]; then
  cp "$REPO/brain/rabbit/door.py" "$STAGE/opt/turbo/door.py"
  cat > "$STAGE/etc/systemd/system/turbo-door.service" <<'EOF'
[Unit]
Description=Second login door without urgent marking (port 2222)
After=network.target
[Service]
ExecStart=/usr/bin/python3 /opt/turbo/door.py
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
EOF
fi

BACKUP=no; [ "$OLD" != none ] && [ "$OLD" != "$NEW" ] && BACKUP=yes  # keep the old program only when it changes
say "Installing…"
# COPYFILE_DISABLE and --no-xattrs: macOS's tar would add hidden "._" files and Mac metadata.
COPYFILE_DISABLE=1 tar --no-xattrs -C "$STAGE" -czf - opt etc | "${SSH[@]}" "$TARGET" "$SUDO sh -c '
  set -e
  [ $BACKUP = yes ] && cp -n /opt/turbo/body.py /opt/turbo/body.py.bak-\$(date +%Y%m%d-%H%M%S)
  door_before=\$(sha256sum /opt/turbo/door.py 2>/dev/null || true)
  tar -xzf - -C / --no-same-owner 2>/dev/null
  chmod 600 /opt/turbo/body.json
  systemctl daemon-reload
  systemctl enable --quiet turbo-body
  systemctl restart turbo-body
  if [ -f /etc/systemd/system/turbo-door.service ] && [ \"\$door_before\" != \"\$(sha256sum /opt/turbo/door.py)\" ]; then
    systemctl enable --quiet turbo-door; systemctl restart turbo-door
  fi'"

say "Waiting for the rabbit to reach the brain…"
for _ in $(seq 20); do
  if "${SSH[@]}" "$TARGET" "$SUDO journalctl -u turbo-body --since '-30s' -o cat" 2>/dev/null | grep -q "connected to the brain"; then
    say "Done: the rabbit is connected. Hold its head button and talk."
    exit 0
  fi
  sleep 2
done
fail "the program runs but didn't reach the brain at $BRAIN. Check the brain runs with TURBO_LAN=1, and see: ssh $TARGET journalctl -u turbo-body -n 30"
