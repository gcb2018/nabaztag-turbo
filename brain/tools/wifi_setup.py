"""Wi-Fi setup page served by the rabbit on its own setup network."""
import hashlib
import html
import secrets
import time
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

TOKEN = secrets.token_urlsafe(32)
ADDRESS = "192.168.77.1"
REMOTE = """
set -eu
umask 077
profile=$(mktemp /run/rabbit-wifi.XXXXXX)
trap 'rm -f "$profile"' EXIT
cat > "$profile"
dest=/etc/NetworkManager/system-connections/rabbit-setup.nmconnection
install -m 600 "$profile" "$dest"
nmcli connection load "$dest" >/dev/null
nmcli --wait 45 connection up uuid a0dd57e3-7ae4-45f6-a7a8-99804b9cbb86 ifname wlan0 >/dev/null
nmcli -g IP4.ADDRESS device show wlan0
"""


def profile_for(ssid, password):
    name = ssid.encode()
    if not 1 <= len(name) <= 32 or not 8 <= len(password.encode()) <= 63:
        raise ValueError("Invalid network name or password length")
    key = hashlib.pbkdf2_hmac("sha1", password.encode(), name, 4096, 32).hex()
    # NetworkManager accepts an array of decimal bytes for the SSID in a keyfile.
    encoded_name = "".join(f"{byte};" for byte in name)
    profile = f"""[connection]
id=rabbit-setup
uuid=a0dd57e3-7ae4-45f6-a7a8-99804b9cbb86
type=wifi
interface-name=wlan0
autoconnect-priority=10
[wifi]
ssid={encoded_name}
mode=infrastructure
powersave=2
[wifi-security]
key-mgmt=wpa-psk
psk={key}
[ipv4]
method=auto
[ipv6]
method=auto
"""
    return profile


def wifi_address():
    result = subprocess.run(["nmcli", "-g", "IP4.ADDRESS", "device", "show", "wlan0"],
                            capture_output=True, text=True)
    return result.stdout.strip()


def hotspot():
    subprocess.run(["nmcli", "--wait", "30", "connection", "up", "rabbit-hotspot"],
                   check=True)


class Page(BaseHTTPRequestHandler):
    def show(self, message=""):
        body = f"""<!doctype html><meta charset=utf-8><title>Rabbit Wi-Fi</title>
<style>body{{font:18px system-ui;max-width:28em;margin:8vh auto;padding:1em}}
label,input,button{{display:block;margin:.7em 0}}input,button{{font:inherit;padding:.45em}}</style>
<h1>Rabbit Wi-Fi</h1><p>Enter your home Wi-Fi details. This setup network will disappear while the rabbit connects.</p>
<p role=status>{html.escape(message)}</p><form method=post action="/">
<input type=hidden name=token value="{TOKEN}">
<label>Wi-Fi network<input required name=ssid value=""></label>
<label>Wi-Fi password<input required type=password name=password autocomplete=off></label>
<button>Connect rabbit</button></form>""".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != ADDRESS or self.path != "/":
            return self.send_error(404)
        self.show()

    def do_POST(self):
        if self.headers.get("Host") != ADDRESS or self.path != "/":
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                return self.send_error(413)
            data = parse_qs(self.rfile.read(length).decode())
            if data["token"] != [TOKEN]:
                return self.send_error(403)
            profile = profile_for(data["ssid"][0], data["password"][0])
        except (ValueError, KeyError):
            return self.send_error(400)
        self.show("Trying your Wi-Fi now. Rejoin your home Wi-Fi. If Rabbit-Setup returns, reconnect to it and try again.")
        self.wfile.flush()
        self.server.profile = profile


if __name__ == "__main__":
    # Give a saved home network the first opportunity on each boot.
    for _ in range(18):
        address = wifi_address()
        if address and not address.startswith("192.168.77.1/"):
            raise SystemExit(0)
        time.sleep(2)
    hotspot()
    while True:
        with HTTPServer((ADDRESS, 80), Page) as server:
            server.profile = None
            while server.profile is None:
                server.handle_request()
            profile = server.profile
        time.sleep(2)
        result = subprocess.run(["bash", "-c", REMOTE], input=profile, text=True)
        if result.returncode == 0 and wifi_address():
            break
        hotspot()
