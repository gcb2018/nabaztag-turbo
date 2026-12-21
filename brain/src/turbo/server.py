"""Serves the control page and connects each body to its own brain.

The page only works on this computer, and only from its own address. With TURBO_LAN=1
the real rabbit can connect from the home network too, at /body and with its token.
"""

import array
import asyncio
import math
import secrets
import base64
import hashlib
import hmac
import json
import time
import logging
import mimetypes
import os
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientError, ClientSession, WSMsgType, web

from . import memory
from .brain import BYTES_PER_MS, REALTIME_URL, SEARCH_URL, Brain
from .chain import OPENAI, ChainBrain, ChainError, speech_chunks, speech_cost
from .sources import Sources
from . import vault as vaults
from .history import History
from .settings import (CHAT_PRICES, CONFIG_DIR, ENGINES, MODELS, PROVIDERS, REPLY_LENGTHS, VOICES, SettingsError, Spend, Store,
                       api_key, body_token, page_password)

log = logging.getLogger("turbo.server")
PORT = int(os.environ.get("TURBO_PORT", "8765"))
LOCAL_NAMES = {"127.0.0.1", "localhost"}
# The pages: a static Next.js export (`pnpm build` in the app folder), served from here on the same address.
WEB_DIR = Path(os.environ.get("TURBO_WEB") or Path(__file__).resolve().parents[3] / "out")
STORE, SPEND, URL, SEARCH, FOLDER, BODIES, CLOSING, HISTORY, LAN, HOSTS, RABBIT, WEB, NOTEBOOK, CHAIN_URLS, SOURCES = (
    web.AppKey(n) for n in ("store", "spend", "url", "search", "folder", "bodies", "closing", "history", "lan", "hosts",
                            "rabbit", "web", "notebook", "chain_urls", "sources"))
HEALTH_NUMBERS = {"up_minutes": (0, 10**7), "free_mb": (0, 10**6), "load": (0, 1000), "temp_c": (-40, 150),
                  "wifi_dbm": (-120, 0)}
HEALTH_TEXT = {"pynab": 20, "last_recording": 200}


def clean_health(event):
    """Only known fields, of the right kind and size: the rabbit is trusted, but not that much."""
    out = {k: event[k] for k, (low, high) in HEALTH_NUMBERS.items()
           if isinstance(event.get(k), (int, float)) and not isinstance(event.get(k), bool) and low <= event[k] <= high}
    out.update({k: event[k][:n] for k, n in HEALTH_TEXT.items() if isinstance(event.get(k), str)})
    return out


def is_local(request):
    return request.remote in ("127.0.0.1", "::1")


def password_ok(request):
    """HTTP Basic: any user name, the page password."""
    kind, _, value = request.headers.get("Authorization", "").partition(" ")
    if kind.lower() != "basic":
        return False
    try:
        given = base64.b64decode(value, validate=True).decode().partition(":")[2]
    except (ValueError, UnicodeDecodeError):
        return False
    return hmac.compare_digest(given.encode(), page_password(request.app[FOLDER]).encode())
TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".txt": "text/plain",
         ".svg": "image/svg+xml", ".ico": "image/x-icon", ".woff2": "font/woff2", ".json": "application/json"}


class ToHistory(logging.Handler):
    """Copies log lines into the history database, for the Logs page."""

    def __init__(self, history):
        super().__init__(logging.INFO)
        self.history = history

    def emit(self, record):
        if record.name.startswith("turbo"):
            try:
                self.history.log("brain", record.levelname.lower(), record.getMessage())
            except Exception:  # noqa: BLE001  logging must never break the program
                pass


@web.middleware
async def only_our_page(request, handler):
    """Stop other devices, and other websites in the same browser, from using the rabbit."""
    if request.path == "/body":
        given = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if not hmac.compare_digest(given.encode(), body_token(request.app[FOLDER]).encode()):
            raise web.HTTPForbidden(text="wrong token")
        return await handler(request)
    if not is_local(request):
        if not request.app[LAN]:
            raise web.HTTPForbidden(text="local use only")
        if not password_ok(request):
            raise web.HTTPUnauthorized(text="password needed", headers={"WWW-Authenticate": 'Basic realm="Nabaztag Turbo"'})
    if urlsplit(f"//{request.host}").hostname not in LOCAL_NAMES | request.app[HOSTS]:
        raise web.HTTPForbidden(text="unknown address")
    origin = request.headers.get("Origin")
    needs_origin = request.method not in ("GET", "HEAD") or request.path == "/ws"
    if (origin or needs_origin) and origin != f"http://{request.host}":
        raise web.HTTPForbidden(text="wrong origin")
    response = await handler(request)
    if not response.prepared:
        response.headers.setdefault("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def _web_file(root, path):
    """The file for a page address: / is index.html, /history is history.html. Never outside the folder."""
    path = path.strip("/") or "index"
    for name in (path, f"{path}.html"):
        f = (root / name).resolve()
        if f.is_relative_to(root) and f.is_file():
            return f
    return None


class InlineScripts(HTMLParser):
    """Hash only inline script contents in the trusted static export."""

    def __init__(self):
        super().__init__()
        self.inline = False
        self.hashes = []

    def handle_starttag(self, tag, attrs):
        self.inline = tag == "script" and "src" not in dict(attrs)

    def handle_endtag(self, tag):
        self.inline = False

    def handle_data(self, data):
        if self.inline:
            digest = hashlib.sha256(data.encode()).digest()
            self.hashes.append(f"'sha256-{base64.b64encode(digest).decode()}'")


def _csp(html):
    parser = InlineScripts()
    parser.feed(html.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n"))
    parser.close()
    hashes = " ".join(parser.hashes)
    return (f"default-src 'self'; script-src 'self' {hashes}; style-src 'self' 'unsafe-inline'; "
            "frame-ancestors 'none'")


async def page(request):
    root = request.app[WEB].resolve()
    f = _web_file(root, request.match_info["path"])
    if f is None:
        if not (root / "index.html").is_file():
            return web.Response(status=503, text="The pages aren't built yet: run `pnpm build` in the app folder.")
        raise web.HTTPNotFound()
    body = f.read_bytes()
    kind = TYPES.get(f.suffix) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
    headers = {}
    if f.suffix == ".html":
        headers["Content-Security-Policy"] = _csp(body)
    if "/_next/static/" in f.as_posix():
        headers["Cache-Control"] = "public, max-age=31536000, immutable"  # names change with every build
    return web.Response(body=body, content_type=kind, charset="utf-8" if kind.startswith("text/") else None,
                        headers=headers)


def _state(app):
    return {
        "settings": app[STORE].value,
        "models": {k: v["label"] for k, v in MODELS.items()},
        "voices": VOICES,
        "reply_lengths": list(REPLY_LENGTHS),
        "spent_today": app[SPEND].today(),
        "has_key": bool(api_key(app[FOLDER])),
        "engines": ENGINES,
        "providers": {name: {"label": p["label"], "key": p["key"],
                             "has_key": not p["key"] or bool(api_key(app[FOLDER], p["key"])),
                             "models": list(CHAT_PRICES.get(name, {}))}
                      for name, p in PROVIDERS.items()},
        "notebook": str(app[NOTEBOOK].path) if app[NOTEBOOK] and app[NOTEBOOK].available else None,
    }


async def get_settings(request):
    return web.json_response(_state(request.app))


def rabbit_config(app):
    s = app[STORE].value
    return {"type": "config", "listen_beep": s["listen_beep"], "mic_boost": s["mic_boost"]}


async def put_settings(request):
    try:
        request.app[STORE].save(await request.json())
    except (SettingsError, json.JSONDecodeError) as e:
        return web.json_response({"error": str(e)}, status=400)
    for brain, ws in list(request.app[BODIES].items()):
        await brain.close()  # the next press starts a chat with the new settings
        if brain.source == "rabbit" and not ws.closed:
            await ws.send_json(rabbit_config(request.app))
    return web.json_response(_state(request.app))


TURN, PLAYING_UNTIL, SENDING, ASLEEP, HANDLING = (
    web.ResponseKey(name) for name in ("turn", "playing_until", "sending", "asleep", "handling")
)


PLAYBACK = web.ResponseKey("playback")


def message_chime():
    """Give the speaker time to start and listeners a cue before short messages."""
    samples = array.array("h", bytes(4800))
    for hz in (660, 880):
        samples.extend(int(2400 * math.sin(math.pi * i / 4800) ** 2 * math.sin(2 * math.pi * hz * i / 24000))
                       for i in range(4800))
    return samples.tobytes() + bytes(14400)


CHIME = message_chime()


async def speak(request):
    """Send speech directly to the physical rabbit, outside its conversation."""
    app = request.app
    try:
        data = await request.json()
    except (ValueError, web.HTTPUnsupportedMediaType):
        raise web.HTTPBadRequest(text="Send a JSON message.")
    text = data.get("text") if isinstance(data, dict) else None
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 500:
        raise web.HTTPBadRequest(text="Enter a message of 1 to 500 characters.")
    text = text.strip()
    rabbits = [(b, ws) for b, ws in app[BODIES].items() if b.source == "rabbit" and not ws.closed]
    if not rabbits:
        raise web.HTTPServiceUnavailable(text="The rabbit is offline.")
    if len(rabbits) != 1:
        raise web.HTTPConflict(text="More than one rabbit is connected.")
    brain, ws = rabbits[0]
    if (ws.get(SENDING) or ws.get(HANDLING) or ws[PLAYING_UNTIL] > time.monotonic()
            or brain.recording or not brain.idle.is_set()):
        raise web.HTTPConflict(text="The rabbit is busy. Try again in a moment.")
    if ws.get(ASLEEP):
        raise web.HTTPConflict(text="The rabbit is asleep.")
    settings = app[STORE].value
    if app[SPEND].today() >= settings["daily_limit_usd"]:
        raise web.HTTPForbidden(text="Today's spending limit has been reached.")
    if not brain.key:
        raise web.HTTPServiceUnavailable(text="There is no OpenAI key yet.")

    ws[SENDING] = True
    turn = ws[TURN]
    audio = bytearray()
    try:
        url = app[CHAIN_URLS].get("speech", f"{OPENAI}/audio/speech")
        async with ClientSession() as http:
            async for chunk in speech_chunks(http, brain.key, text, settings, url):
                audio.extend(chunk)
                if len(audio) > 120_000 * BYTES_PER_MS:
                    raise web.HTTPBadGateway(text="Audio too long. Try a shorter message.")
        if not audio:
            raise web.HTTPBadGateway(text="No audio was generated.")
        cost = speech_cost(text, len(audio))
        app[SPEND].add(cost)
        app[HISTORY].cost(None, "speaking", cost)
        await brain.send_audio(CHIME)
        for start in range(0, len(audio), 24000):
            if ws.closed:
                raise web.HTTPServiceUnavailable(text="The rabbit disconnected.")
            if ws[TURN] != turn:
                raise web.HTTPConflict(text="A button press interrupted the message.")
            await brain.send_audio(bytes(audio[start:start + 24000]))
        if ws[TURN] != turn:
            raise web.HTTPConflict(text="A button press interrupted the message.")
        done = {"type": "state", "state": "done"}
        if PLAYBACK not in ws:  # Older rabbit software only supports delivery.
            await ws.send_json(done)
            return web.json_response({"sent": True, "confirmed": False})
        done["playback_id"] = secrets.token_hex(8)
        result = asyncio.get_running_loop().create_future()
        ws[PLAYBACK] = (done["playback_id"], result)
        try:
            await ws.send_json(done)
            try:
                played = await asyncio.wait_for(result, 20 + len(audio) / (1000 * BYTES_PER_MS))
            except TimeoutError:
                raise web.HTTPGatewayTimeout(text="The rabbit did not confirm playback.")
            if not played:
                raise web.HTTPBadGateway(text="Playback failed or was interrupted.")
            return web.json_response({"sent": True, "confirmed": True})
        finally:
            ws[PLAYBACK] = None
    except (ClientError, TimeoutError, ChainError, ConnectionError):
        raise web.HTTPBadGateway(text="Could not send audio. Check the connection and speech settings.")
    finally:
        ws[SENDING] = False


async def body_socket(request):
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20)
    ws[TURN], ws[PLAYING_UNTIL] = 0, 0
    await ws.prepare(request)
    app = request.app

    async def send_json(data):
        if not ws.closed:
            await ws.send_json(data)

    async def send_audio(pcm):
        if not ws.closed:
            # The Pi queues audio and has no playback acknowledgement.
            ws[PLAYING_UNTIL] = max(time.monotonic(), ws[PLAYING_UNTIL]) + len(pcm) / BYTES_PER_MS / 1000
            await ws.send_bytes(pcm)

    key = api_key(app[FOLDER])
    is_rabbit = request.path == "/body"
    if is_rabbit:
        app[RABBIT].update(online=True, since=time.time())
        await ws.send_json(rabbit_config(app))
    def make_brain():
        """The engine the settings ask for: voice-to-voice (Brain) or the chain (ChainBrain)."""
        args = (app[STORE], app[SPEND], key, send_json, send_audio, app[URL], app[SEARCH], app[HISTORY],
                "rabbit" if request.path == "/body" else "page", Path(app[FOLDER]) / "recordings", app[NOTEBOOK],
                app[SOURCES])
        if app[STORE].value["engine"] == "chain":
            return ChainBrain(*args, chain_urls={**app[CHAIN_URLS], "keys_folder": app[FOLDER]})
        return Brain(*args)

    brain = make_brain()
    app[BODIES][brain] = ws
    try:
        async for msg in ws:
            if msg.type == WSMsgType.BINARY:
                await brain.audio(msg.data)
            elif msg.type == WSMsgType.TEXT:
                event = json.loads(msg.data)
                if is_rabbit and event.get("type") == "playback_ready":
                    ws.setdefault(PLAYBACK, None)
                elif is_rabbit and event.get("type") == "playback" and ws.get(PLAYBACK):
                    expected, result = ws[PLAYBACK]
                    if event.get("id") == expected and not result.done():
                        result.set_result(event.get("ok") is True)
                elif event.get("type") == "press":
                    if ws.get(PLAYBACK) and not ws[PLAYBACK][1].done():
                        ws[PLAYBACK][1].set_result(False)
                    ws[TURN] += 1
                    ws[PLAYING_UNTIL] = 0
                    if not key:
                        await send_json({"type": "error", "text": "There is no OpenAI key yet."})
                        continue
                    ws[HANDLING] = True
                    if brain.kind != app[STORE].value["engine"]:  # the engine was changed in the settings
                        await brain.close()
                        app[BODIES].pop(brain, None)
                        brain = make_brain()
                        app[BODIES][brain] = ws
                    played = event.get("played_ms")
                    await brain.press(played if isinstance(played, (int, float)) else 0, event.get("rate", 24000),
                                      event.get("channels", 1))
                    ws[HANDLING] = False
                elif event.get("type") == "release":
                    ws[HANDLING] = True
                    await brain.release()
                    ws[HANDLING] = False
                elif event.get("type") == "health" and is_rabbit:
                    ws[ASLEEP] = event.get("pynab") == "asleep"
                    app[RABBIT].update(health=clean_health(event), at=time.time())
                elif event.get("type") == "log" and request.path == "/body":
                    for line in event.get("lines", [])[:50]:
                        if isinstance(line, dict) and isinstance(line.get("text"), str):
                            at = line.get("at") if isinstance(line.get("at"), (int, float)) else None
                            app[HISTORY].log("rabbit", str(line.get("level", "info")), line["text"], at)
    except (ConnectionError, ValueError, AttributeError) as e:
        log.info("body left: %s", type(e).__name__)
    finally:
        if ws.get(PLAYBACK) and not ws[PLAYBACK][1].done():
            ws[PLAYBACK][1].set_result(False)
        app[BODIES].pop(brain, None)
        if is_rabbit and not any(b.source == "rabbit" for b in app[BODIES]):
            app[RABBIT].update(online=False, since=time.time())
        # aiohttp cancels us when the page vanishes. Closing must finish anyway,
        # or the paid connection to OpenAI stays open.
        closing = asyncio.create_task(brain.close())
        app[CLOSING].add(closing)
        closing.add_done_callback(app[CLOSING].discard)
        await asyncio.shield(closing)
    return ws


async def history_list(request):
    try:
        before = float(request.query["before"]) if "before" in request.query else None
    except ValueError:
        raise web.HTTPBadRequest(text="bad 'before'")
    return web.json_response(request.app[HISTORY].conversations(request.query.get("q", "")[:200], before,
                                                                 heard_only=request.query.get("all") != "1"))


def _conv_id(request):
    try:
        return int(request.match_info["conv"])
    except ValueError:
        raise web.HTTPNotFound()


async def history_one(request):
    conv = request.app[HISTORY].conversation(_conv_id(request))
    if not conv:
        raise web.HTTPNotFound()
    return web.json_response(conv)


async def history_text(request):
    text = request.app[HISTORY].as_text(_conv_id(request))
    if text is None:
        raise web.HTTPNotFound()
    return web.Response(text=text, content_type="text/plain")


async def history_delete_one(request):
    request.app[HISTORY].delete(_conv_id(request))
    return web.json_response({"ok": True})


async def history_delete_all(request):
    if request.query.get("sure") != "yes":
        raise web.HTTPBadRequest(text="add sure=yes")
    request.app[HISTORY].delete()
    return web.json_response({"ok": True})


async def logs(request):
    try:
        before = float(request.query["before"]) if "before" in request.query else None
    except ValueError:
        raise web.HTTPBadRequest(text="bad 'before'")
    source = request.query.get("source", "")
    if source not in ("", "rabbit", "brain"):
        raise web.HTTPBadRequest(text="source is rabbit or brain")
    return web.json_response(request.app[HISTORY].logs(request.query.get("q", "")[:200], source, before))


async def rabbit(request):
    return web.json_response({"online": False, **request.app[RABBIT], "now": time.time()})


async def usage(request):
    try:
        days = min(366, max(1, int(request.query.get("days", "30"))))
    except ValueError:
        days = 30
    data = request.app[HISTORY].usage(days)
    return web.json_response({**data, "spent_today": request.app[SPEND].today(),
                              "daily_limit": request.app[STORE].value["daily_limit_usd"], "now": time.time()})


async def set_balance(request):
    try:
        usd = (await request.json())["usd"]
    except (ValueError, KeyError, TypeError):
        raise web.HTTPBadRequest(text="send {\"usd\": number}")
    if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not 0 <= usd <= 100000:
        raise web.HTTPBadRequest(text="balance must be between 0 and 100000")
    request.app[HISTORY].set_balance(float(usd))
    return web.json_response(request.app[HISTORY].balance())


async def vault_folders(request):
    """The folders of an Obsidian vault, to choose from. Only for a real vault, so the page can't browse the Mac."""
    root = vaults.approved_root(request.query.get("path", ""))
    if not root or not vaults.is_vault(root):
        return web.json_response({"ok": False, "error": "Choose an Obsidian vault allowed by the brain. "
                                  "For a custom location set TURBO_VAULT_DIR on the host."})
    return web.json_response({"ok": True, "folders": vaults.subfolders(root)})


async def sources_status(request):
    return web.json_response(request.app[SOURCES].status() if request.app[SOURCES] else
                             {"file": None, "problem": "", "servers": {}})


async def sources_reload(request):
    """Read mcp.json again and reconnect, after it was changed."""
    if request.app[SOURCES]:
        await request.app[SOURCES].reload()
        for brain in list(request.app[BODIES]):
            await brain.close()  # the next press gets the new tools
    return await sources_status(request)


async def start_sources(app):
    if app[SOURCES]:
        await app[SOURCES].start()


async def stop_sources(app):
    if app[SOURCES]:
        await app[SOURCES].stop()


async def say_goodbye(app):
    """Without this, stopping the program waits a minute for open pages."""
    for ws in list(app[BODIES].values()):
        await ws.close(code=1001)


async def finish_closing(app):
    await asyncio.gather(*app[CLOSING], return_exceptions=True)


async def catch_up_notes(app):
    """Write the notes that were missed while the brain was stopped. In the background: never delays starting."""
    key = api_key(app[FOLDER])
    if key and app[STORE].value["memory"]:
        task = asyncio.create_task(memory.catch_up(app[HISTORY], app[SPEND], key, app[SEARCH],
                                                   app[STORE].value["daily_limit_usd"]))
        app[CLOSING].add(task)
        task.add_done_callback(app[CLOSING].discard)


def make_app(folder=CONFIG_DIR, url=REALTIME_URL, search_url=SEARCH_URL, lan=False, hosts=(), web_dir=None,
             notebook=None, chain_urls=None, sources=None):
    app = web.Application(middlewares=[only_our_page])
    app[STORE], app[SPEND], app[URL], app[SEARCH], app[FOLDER] = Store(folder), Spend(folder), url, search_url, folder
    app[BODIES], app[CLOSING], app[HISTORY] = {}, set(), History(folder)
    app[LAN], app[HOSTS] = lan, set(hosts)
    app[RABBIT] = {}
    app[WEB] = Path(web_dir) if web_dir else WEB_DIR
    app[NOTEBOOK] = notebook
    app[CHAIN_URLS] = chain_urls or {}
    app[SOURCES] = sources
    app.on_startup.append(start_sources)
    app.on_cleanup.append(stop_sources)
    app.on_startup.append(catch_up_notes)
    app[HISTORY].prune(app[STORE].value["keep_days"])
    app.on_shutdown.append(say_goodbye)
    app.on_cleanup.append(finish_closing)
    app.router.add_get("/api/settings", get_settings)
    app.router.add_put("/api/settings", put_settings)
    app.router.add_get("/ws", body_socket)
    app.router.add_get("/body", body_socket)
    app.router.add_get("/api/history", history_list)
    app.router.add_delete("/api/history", history_delete_all)
    app.router.add_get("/api/history/{conv}", history_one)
    app.router.add_get("/api/history/{conv}/text", history_text)
    app.router.add_delete("/api/history/{conv}", history_delete_one)
    app.router.add_get("/api/usage", usage)
    app.router.add_get("/api/logs", logs)
    app.router.add_get("/api/rabbit", rabbit)
    app.router.add_post("/api/speak", speak)
    app.router.add_put("/api/balance", set_balance)
    app.router.add_get("/api/vault/folders", vault_folders)
    app.router.add_get("/api/sources", sources_status)
    app.router.add_post("/api/sources/reload", sources_reload)
    app.router.add_get("/{path:.*}", page)  # last: everything that isn't the API is a page or its files
    return app


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    lan = os.environ.get("TURBO_LAN") == "1"
    hosts = [h for h in os.environ.get("TURBO_HOSTS", "").split(",") if h]
    app = make_app(lan=lan, hosts=hosts, notebook=memory.Notebook(), sources=Sources(CONFIG_DIR / "mcp.json"))
    logging.getLogger().addHandler(ToHistory(app[HISTORY]))
    print(f"Rabbit control page: http://localhost:{PORT}", flush=True)
    if lan:
        print(f"The rabbit can connect on port {PORT} at /body; the page needs a password from other computers", flush=True)
        page_password(CONFIG_DIR)
        print(f"Page password file: {CONFIG_DIR / 'page.password'}", flush=True)
    web.run_app(app, host="0.0.0.0" if lan else "127.0.0.1", port=PORT, print=None)
