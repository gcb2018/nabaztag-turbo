"""The brain: one push-to-talk conversation with OpenAI's Realtime API.

It knows nothing about where the sound comes from. A "body" (the web page now, the
real rabbit later) calls press/audio/release and gets sound and expressions back.
"""

import array
import asyncio
import base64
import json
import logging
import math
import re
import time
import wave
from datetime import datetime
from pathlib import Path

import aiohttp

from . import memory, vault as vaults
from .settings import (MODELS, SEARCH_MODEL, REALTIME_TRANSCRIBE_MODEL, REALTIME_TRANSCRIBE_USD_PER_MINUTE, instructions,
                       search_cost, usage_cost)

log = logging.getLogger("turbo.brain")

REALTIME_URL = "wss://api.openai.com/v1/realtime"
SEARCH_URL = "https://api.openai.com/v1/responses"
BYTES_PER_MS = 48  # 24 kHz, 16 bit, mono
MIN_SPEECH_MS = 250
MAX_SPEECH_MS = 60_000
WORDS_WAIT = 2.5  # seconds to wait for speech-to-text before answering from the sound alone
KEEP_RECORDINGS = 20  # the last recordings, as heard by OpenAI, to listen back when it mishears

# Ear positions run from 0 (straight up) to 16 (all the way down).
MOODS = {
    "neutral": {"left": 2, "right": 2, "color": "#8a5cff"},
    "happy": {"left": 0, "right": 0, "color": "#ffb300"},
    "curious": {"left": 0, "right": 5, "color": "#00c2ff"},
    "cheeky": {"left": 6, "right": 1, "color": "#ff4fa3"},
    "sad": {"left": 13, "right": 13, "color": "#3355ff"},
    "surprised": {"left": 0, "right": 0, "color": "#ffffff"},
    "wiggle": {"left": 0, "right": 0, "color": "#ffb300", "wiggle": True},
    "sleepy": {"left": 11, "right": 13, "color": "#2b2266"},
    "listening": {"left": 0, "right": 0, "color": "#00e07a"},
    "thinking": {"left": 3, "right": 7, "color": "#8a5cff"},
}
EXPRESS_TOOL = {
    "type": "function",
    "name": "express",
    "description": "Show a mood with your ears and lights while you talk. Use wiggle when someone asks you to "
                   "wiggle or move your ears, or when you are very excited.",
    "parameters": {
        "type": "object",
        "properties": {"mood": {"type": "string", "enum": [
            "neutral", "happy", "curious", "cheeky", "sad", "surprised", "sleepy", "wiggle"]}},
        "required": ["mood"],
        "additionalProperties": False,
    },
}
SEARCH_TOOL = {
    "type": "function",
    "name": "search_web",
    "description": "Look up things that change: news, recent releases and events, weather, prices, "
                   "opening hours, schedules and results. Never use it for general knowledge you already "
                   "have, like capitals, history, science or definitions.",
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "What to look up, as a clear question."}},
        "required": ["query"],
        "additionalProperties": False,
    },
}

NOTE_PARAMS = {"type": "object", "properties": {"fact": {"type": "string"}}, "required": ["fact"],
               "additionalProperties": False}
REMEMBER_TOOL = {"type": "function", "name": "remember", "parameters": NOTE_PARAMS,
                 "description": "Write a lasting fact in your notebook, as a short standalone sentence."}
FORGET_TOOL = {"type": "function", "name": "forget", "parameters": NOTE_PARAMS,
               "description": "Remove notebook facts that contain these words."}


def remove_rumble(pcm, rate=16000, cutoff=100):
    """Take out the slow drift and start-up thump of the rabbit's microphone (a high-pass filter).

    The microphone's signal drifts for about a second after it switches on, far louder than speech.
    Speech sits well above 100 Hz, so cutting below that keeps the voice and drops the thump."""
    a = array.array("h", pcm[:len(pcm) // 2 * 2])
    if not a:
        return b""
    r = 1 - 2 * math.pi * cutoff / rate
    out = array.array("h", bytes(len(a) * 2))
    prev_x, prev_y = a[0], 0.0
    for i, x in enumerate(a):
        y = x - prev_x + r * prev_y
        prev_x, prev_y = x, y
        out[i] = -32768 if y < -32768 else 32767 if y > 32767 else int(y)
    return out.tobytes()


def one_side(stereo, side):
    return array.array("h", stereo[:len(stereo) // 4 * 4])[side::2].tobytes()


def speech_contrast(pcm, rate=16000):
    """How far the loud parts rise above the quiet parts, in dB: speech rises, steady hum does not."""
    samples = array.array("h", pcm[:len(pcm) // 2 * 2])
    step = rate // 10
    rms = sorted(math.sqrt(sum(x * x for x in samples[i:i + step]) / step) + 1
                 for i in range(0, len(samples) - step + 1, step))
    if len(rms) < 3:
        return 0.0
    return 20 * math.log10(rms[len(rms) * 9 // 10] / rms[len(rms) // 10])


def best_side(stereo):
    """The rabbit's microphone where speech stands out most (the right one unless the left is clearly better),
    after the start-up thump is filtered, and a note for the log."""
    left, right = remove_rumble(one_side(stereo, 0)), remove_rumble(one_side(stereo, 1))
    cl, cr = speech_contrast(left), speech_contrast(right)
    return (left, f"left ({cl:.0f} vs {cr:.0f} dB)") if cl > cr + 3 else (right, f"right ({cr:.0f} vs {cl:.0f} dB)")


def to_24k(pcm):
    """16 kHz to the 24 kHz OpenAI expects, with straight-line steps in between."""
    a = array.array("h", pcm[:len(pcm) // 2 * 2])
    if len(a) < 2:
        return b""
    n = (len(a) - 1) * 3 // 2 + 1
    out = array.array("h", bytes(2 * n))
    out[0::3] = a[0::2][:len(out[0::3])]
    for j in range(1, n):
        i, part = divmod(j * 2, 3)
        if part:
            out[j] = (a[i] * (3 - part) + a[i + 1] * part) // 3
    return out.tobytes()


class Brain:
    kind = "realtime"

    def __init__(self, store, spend, key, send_json, send_audio, url=REALTIME_URL, search_url=SEARCH_URL,
                 history=None, source="page", recordings=None, notebook=None, sources=None):
        self.store, self.spend, self.key, self.url, self.search_url = store, spend, key, url, search_url
        self.history, self.source = history, source
        self.recordings = Path(recordings) if recordings else None
        self.notebook = notebook
        self.sources = sources  # connected MCP servers
        self.calls = {}  # call id -> a source's tool running
        self.vault = None  # the notes it may read in this chat
        self.notes = {}  # call id -> notebook change running in a thread
        self.heard = []  # what speech-to-text heard in this chat, newest last
        self.heard_now = asyncio.Event()  # set once this turn's words are in
        self.conv = None  # this chat in the history
        self.said = {}  # item id -> what the rabbit said in it
        self.searches = {}  # call id -> running search
        self.send_json, self.send_audio = send_json, send_audio
        self.http = self.ws = self.reader = self.watcher = None
        self.model = None
        self.recording = False
        self.recorded = 0
        self.rate = 24000  # of the sound coming in; the real rabbit sends 16 kHz, both microphones
        self.channels = 1
        self.pending = bytearray()
        self.idle = asyncio.Event()  # set when no answer is being made
        self.idle.set()
        self.drop = False  # ignore what is left of an interrupted answer
        self.spoken = []  # [item id, ms sent] for each part of the current answer
        self.started = self.active = 0.0

    # --- called by the body ---

    async def press(self, played_ms=0, rate=24000, channels=1):
        await self._interrupt(played_ms)
        if not self._may_spend():
            await self._refuse()
            return
        if self.ws and time.monotonic() - self.started > self.store.value["chat_minutes"] * 60:
            await self.close()
        try:
            await self._connect()
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            await self.close()
            await self._error(self._connect_problem(e))
            return
        await self._send({"type": "input_audio_buffer.clear"})
        self.heard_now.clear()
        self.recording, self.recorded = True, 0
        self.rate, self.pending = (16000 if rate == 16000 else 24000), bytearray()
        self.channels = 2 if channels == 2 and self.rate == 16000 else 1
        self.active = time.monotonic()
        await self._mood("listening")
        await self.send_json({"type": "state", "state": "listening"})

    async def audio(self, pcm):
        if not self.recording or len(pcm) % 2:
            return
        if self.rate == 16000:  # converted all at once when the button is let go
            if len(self.pending) < MAX_SPEECH_MS * 32 * self.channels:
                self.pending += pcm
            return
        if self.recorded >= MAX_SPEECH_MS * BYTES_PER_MS:
            return
        self.recorded += len(pcm)
        await self._send({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm).decode()})

    async def release(self):
        if not self.recording:
            return
        if self.pending:
            if self.channels == 2:
                pcm, side = best_side(bytes(self.pending))
                log.info("%s: used the %s microphone", self.source, side)
            else:
                pcm = remove_rumble(bytes(self.pending))
            pcm, self.pending, self.rate = to_24k(pcm), bytearray(), 24000
            self._keep(pcm)
            for i in range(0, len(pcm), 48000):
                await self.audio(pcm[i:i + 48000])
        self.recording = False
        ms = self.recorded / BYTES_PER_MS
        if ms < MIN_SPEECH_MS:
            await self._send({"type": "input_audio_buffer.clear"})
            await self._mood("neutral")
            await self.send_json({"type": "state", "state": "idle"})
            await self.send_json({"type": "hint", "text": "Hold the button while you talk."})
            return
        self._charge("listening", ms / 60_000 * REALTIME_TRANSCRIBE_USD_PER_MINUTE, ms / 1000)
        log.info("%s: %.1f s of speech sent", self.source, ms / 1000)
        await self._send({"type": "input_audio_buffer.commit"})
        await self._mood("thinking")
        await self.send_json({"type": "state", "state": "thinking"})
        await self._add_words()
        await self._answer()

    async def _add_words(self):
        """Give the voice model what speech-to-text heard, next to the sound.

        The voice model hears the sound itself and often gets short phrases wrong ("What's your name?" as
        "What's for dinner"), while speech-to-text got them right every time. Waiting for it costs under a second."""
        try:
            await asyncio.wait_for(self.heard_now.wait(), WORDS_WAIT)
        except asyncio.TimeoutError:
            log.info("%s: no speech-to-text in time, answering from the sound", self.source)
            return
        words = self.heard[-1] if self.heard else ""
        text = f'Speech-to-text: "{words}"' if words else "Speech-to-text heard nothing clear."
        await self._send({"type": "conversation.item.create", "item": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}})

    def _keep(self, pcm):
        """Save what OpenAI is about to hear as a WAV file, and keep only the last few."""
        if not self.recordings:
            return
        try:
            self.recordings.mkdir(parents=True, exist_ok=True, mode=0o700)
            name = f"{time.strftime('%Y%m%d-%H%M%S')}-chat{self.conv or 0}.wav"
            with wave.open(str(self.recordings / name), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(24000)
                w.writeframes(pcm)
            for old in sorted(self.recordings.glob("*.wav"))[:-KEEP_RECORDINGS]:
                old.unlink()
        except OSError as e:
            log.warning("could not keep the recording: %s", e)

    async def close(self):
        me = asyncio.current_task()
        for task in (self.watcher, self.reader):
            if task and task is not me:
                task.cancel()
        self.watcher = self.reader = None
        for search in self.searches.values():
            search.cancel()
        self.searches = {}
        ws, http = self.ws, self.http
        if self.conv and self.history and self.store.value["memory"]:
            memory.summarize_later(self.conv, self.history, self.spend, self.key, self.search_url,
                                   self.store.value["daily_limit_usd"])
        self.ws = self.http = None
        self.spoken = []
        if self.conv and self.history:
            self.history.end(self.conv)
        self.conv, self.said, self.heard = None, {}, []
        self.recording = self.drop = False
        self.idle.set()
        try:
            if ws:
                await ws.close()
        finally:
            if http:
                await http.close()

    # --- talking to OpenAI ---

    async def _connect(self):
        if self.ws and not self.ws.closed:
            return
        await self.close()
        s = self.store.value
        self.model = s["model"]
        self.http = aiohttp.ClientSession()
        self.ws = await asyncio.wait_for(self.http.ws_connect(
            self.url, params={"model": self.model}, max_msg_size=0, heartbeat=20,
            headers={"Authorization": f"Bearer {self.key}"}), 15)
        self.started = self.active = time.monotonic()
        recent, facts = (), None
        if self.history:
            self.history.prune(s["keep_days"])
            self.conv = self.history.start(self.source, self.model, s["voice"])
            if s["memory"]:
                recent = self.history.recent_summaries()
        use_notebook = bool(s["notebook"] and self.notebook and self.notebook.available)
        if use_notebook:
            facts = await asyncio.to_thread(self.notebook.facts)
        self.vault = self._open_vault()
        await self._send({"type": "session.update", "session": {
            "type": "realtime",
            "output_modalities": ["audio"],
            "instructions": instructions(s, datetime.now(), recent, facts,
                                         sources=self.sources.names(s) if self.sources else (), vault=bool(self.vault)),
            "max_output_tokens": 4096,
            "reasoning": {"effort": "low"},
            "tools": [EXPRESS_TOOL] + ([SEARCH_TOOL] if s["web_search"] else [])
                     + ([REMEMBER_TOOL, FORGET_TOOL] if use_notebook else [])
                     + (self.sources.tools(s) if self.sources else []) + (vaults.TOOLS if self.vault else []),
            "tool_choice": "auto",
            "audio": {
                "input": {
                    "format": {"type": "audio/pcm", "rate": 24000},
                    "turn_detection": None,
                    "transcription": {"model": REALTIME_TRANSCRIBE_MODEL},
                    # Off: OpenAI's "near_field" filter (made for headsets) ate words from the rabbit's microphones.
                    # Replaying four recordings: with it, speech-to-text was right 3/4 and answers 2/4; without, 4/4.
                    # The brain already removes the microphone's rumble itself (remove_rumble).
                    "noise_reduction": None,
                },
                "output": {
                    "format": {"type": "audio/pcm", "rate": 24000},
                    "voice": s["voice"],
                    "speed": s["speed"],
                },
            },
        }})
        self.reader = asyncio.create_task(self._read(self.ws))
        self.watcher = asyncio.create_task(self._watch())

    async def _send(self, event):
        if self.ws and not self.ws.closed:
            await self.ws.send_str(json.dumps(event))

    async def _interrupt(self, played_ms):
        spoken, self.spoken = self.spoken, []
        for search in [*self.searches.values(), *self.calls.values()]:
            search.cancel()
        self.searches, self.calls = {}, {}
        if not self.idle.is_set():
            self.drop = True
            await self._send({"type": "response.cancel"})
        left = max(0, played_ms)
        for item, sent in spoken:
            if left < int(sent):
                # So it knows how much of its answer was really heard.
                await self._send({"type": "conversation.item.truncate", "item_id": item,
                                  "content_index": 0, "audio_end_ms": int(left)})
            left = max(0, left - sent)

    async def _answer(self):
        try:
            await asyncio.wait_for(self.idle.wait(), 5)
        except asyncio.TimeoutError:
            await self.close()
            await self._error("The last answer got stuck. Please try again.")
            return
        if self.recording:
            return
        if not self._may_spend():
            await self._refuse()
            return
        self.idle.clear()
        self.drop = False
        self.active = time.monotonic()
        await self._send({"type": "response.create"})

    async def _read(self, ws):
        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await self._event(json.loads(msg.data))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("conversation failed")
        if ws is self.ws:  # it ended without us closing it
            busy = self.recording or not self.idle.is_set()
            await self.close()
            if busy:
                await self._error("The connection to OpenAI dropped. Please try again.")
            else:
                await self.send_json({"type": "state", "state": "idle"})

    async def _event(self, e):
        kind = e.get("type")
        self.active = time.monotonic()
        if kind == "response.output_audio.delta":
            if self.drop:
                return
            pcm = base64.b64decode(e["delta"])
            if not self.spoken or e["item_id"] != self.spoken[-1][0]:
                self.spoken.append([e["item_id"], 0])
                await self.send_json({"type": "state", "state": "speaking"})
            self.spoken[-1][1] += len(pcm) / BYTES_PER_MS
            await self.send_audio(pcm)
        elif kind == "response.output_audio_transcript.delta":
            if not self.drop:
                self.said[e["item_id"]] = self.said.get(e["item_id"], "") + e["delta"]
                await self.send_json({"type": "said", "id": e["item_id"], "delta": e["delta"]})
        elif kind == "conversation.item.input_audio_transcription.completed":
            await self.send_json({"type": "heard", "text": e.get("transcript", "")})
            log.info("%s: heard %r", self.source, e.get("transcript", "")[:200])
            self._note("you", e.get("transcript", ""))
            self.heard = (self.heard + [e.get("transcript", "").strip()])[-3:]
            self.heard_now.set()
        elif kind == "response.function_call_arguments.done":
            if self.drop:
                return
            try:
                args = json.loads(e["arguments"])
            except ValueError:
                log.warning("unusable %s call", e.get("name"))
                return
            if e.get("name") == "express" and isinstance(args, dict):
                await self._mood(args.get("mood"))
            elif e.get("name") == "search_web" and isinstance(args, dict):
                # Start right away; the answer is handed over when this turn is done.
                self.searches[e["call_id"]] = asyncio.create_task(self._search(str(args.get("query", ""))[:300]))
                await self._mood("thinking")
                await self.send_json({"type": "state", "state": "searching"})
            elif e.get("name") in ("vault_search", "vault_read") and self.vault:
                self.calls[e["call_id"]] = asyncio.create_task(asyncio.to_thread(self.vault.use, e["name"], e.get("arguments")))
                log.info("%s: %s", self.source, e["name"])
                await self._mood("thinking")
                await self.send_json({"type": "state", "state": "searching"})
            elif self.sources and self.sources.has(self.store.value, e.get("name")):
                self.calls[e["call_id"]] = asyncio.create_task(
                    self.sources.call(self.store.value, e["name"], e.get("arguments")))
                await self._mood("thinking")
                await self.send_json({"type": "state", "state": "searching"})
            elif e.get("name") in ("remember", "forget") and isinstance(args, dict) and self.notebook:
                change = self.notebook.remember if e["name"] == "remember" else self.notebook.forget
                self.notes[e["call_id"]] = asyncio.create_task(asyncio.to_thread(change, str(args.get("fact", ""))))
        elif kind == "response.done":
            await self._done(e["response"])
        elif kind == "error":
            err = e.get("error") or {}
            if err.get("code") == "response_cancel_not_active":
                return
            log.warning("OpenAI error %s: %s", err.get("code"), err.get("message"))
            self.idle.set()
            await self._error(err.get("message") or "OpenAI reported a problem.")

    async def _done(self, response):
        log.info("%s: answer %s", self.source, response.get("status"))
        if response.get("usage"):
            self._charge("voice", usage_cost(self.model, response["usage"]))
        for item in response.get("output") or []:
            if item.get("type") == "message" and item.get("id") in self.said:
                text = self.said.pop(item["id"])
                self._note("rabbit", text + (" (interrupted)" if response.get("status") == "cancelled" else ""))
        await self.send_json({"type": "spend", "today": self.spend.today()})
        dropped = self.drop
        self.idle.set()
        status = response.get("status")
        if status == "failed":
            err = (response.get("status_details") or {}).get("error") or {}
            await self._error(err.get("message") or "OpenAI could not answer.")
            return
        if dropped or status == "cancelled":
            return
        output = response.get("output") or []
        calls = [o for o in output if o.get("type") == "function_call"]
        for call in calls:
            result = '{"ok": true}'
            search = self.searches.pop(call["call_id"], None)
            note = self.notes.pop(call["call_id"], None)
            used = self.calls.pop(call["call_id"], None)
            if used:
                try:
                    result = await used
                except asyncio.CancelledError:
                    return  # interrupted while it was looking
            if note:
                outcome = await note
                result = json.dumps(outcome)
                log.info("%s: notebook %s: %s", self.source, call.get("name", "change"), outcome.get("result") or outcome.get("error"))
            if search:
                try:
                    result = await search
                except asyncio.CancelledError:
                    return  # interrupted while searching
            await self._send({"type": "conversation.item.create", "item": {
                "type": "function_call_output", "call_id": call["call_id"], "output": result}})
        if calls and not any(o.get("phase") == "final_answer" for o in output):
            # It often says a warm-up line, moves its ears, and waits for us before the real answer.
            await self._answer()
            return
        await self.send_json({"type": "state", "state": "done"})

    async def _watch(self):
        """End the chat when it goes quiet or has lasted long enough."""
        while True:
            await asyncio.sleep(1)
            if self.recording or not self.idle.is_set():
                continue
            now, s = time.monotonic(), self.store.value
            quiet = now - self.active - sum(ms for _, ms in self.spoken) / 1000
            if quiet > s["idle_seconds"] or now - self.started > s["chat_minutes"] * 60 + 30:
                await self.close()
                await self._mood("neutral")
                await self.send_json({"type": "state", "state": "idle"})
                return

    async def _search(self, query):
        """One web search through OpenAI. Returns what the voice model gets to read."""
        s = self.store.value
        if not s["web_search"] or not query.strip():
            return json.dumps({"error": "Searching is switched off."})
        if not self._may_spend():
            return json.dumps({"error": "Today's spending limit is reached, so no searching."})
        try:  # the voice model can mishear; speech-to-text often got it right, so the search gets both
            await asyncio.wait_for(self.heard_now.wait(), 3)
        except asyncio.TimeoutError:
            pass
        heard = "\n".join(f"- {h}" for h in self.heard if h)
        body = {
            "model": SEARCH_MODEL,
            "input": f"Look this up and answer in at most three short sentences that work when read aloud, "
                     f"with dates where they matter: {query}" + (
                         f"\n\nThis came from someone talking to a voice assistant, which can mishear. "
                         f"Speech-to-text heard them say, newest last:\n{heard}\n"
                         f"If the request above looks like a mishearing of these words, look up what they said."
                         if heard else ""),
            "tools": [{"type": "web_search", "search_context_size": "low",
                       "user_location": {"type": "approximate", "country": s["search_country"]}}],
            "tool_choice": "required",
            "reasoning": {"effort": "low"},
            "max_output_tokens": 800,
            "max_tool_calls": 2,
            "store": False,
        }
        try:
            async with aiohttp.ClientSession() as http, http.post(
                    self.search_url, json=body, timeout=aiohttp.ClientTimeout(total=45),
                    headers={"Authorization": f"Bearer {self.key}"}) as r:
                data = await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            log.warning("search failed: %s", type(e).__name__)
            return json.dumps({"error": "The search did not work."})
        output = data.get("output") or []
        self._charge("search", search_cost(data.get("usage"), sum(o.get("type") == "web_search_call" for o in output)))
        if "error" in data and data["error"]:
            log.warning("search refused: %s", (data["error"] or {}).get("message"))
            return json.dumps({"error": "The search did not work."})
        text, sources = "", []
        for item in output:
            for part in item.get("content") or [] if item.get("type") == "message" else []:
                text += part.get("text", "")
                for a in part.get("annotations") or []:
                    if a.get("type") == "url_citation" and a.get("url", "").startswith(("https://", "http://")):
                        if all(x["url"] != a["url"] for x in sources):
                            sources.append({"title": (a.get("title") or a["url"])[:120], "url": a["url"]})
        await self.send_json({"type": "searched", "query": query, "sources": sources[:5]})
        self._note("search", f"{query}\n{text.strip()}", sources[:5])
        await self.send_json({"type": "spend", "today": self.spend.today()})
        # Links are for the page, not for reading aloud.
        text = re.sub(r"\s*\(?\[([^\]]*)\]\([^)]*\)\)?", "", text)
        text = re.sub(r"https?://\S+", "", text)
        return json.dumps({"answer": text.strip()[:1500], "sources": [x["title"] for x in sources[:3]]})

    # --- small helpers ---

    def _open_vault(self):
        """The notes vault, when it is switched on, points at a real vault and has folders chosen."""
        v = self.store.value["vault"]
        root = vaults.approved_root(v["path"])
        if v["on"] and root and v["folders"] and vaults.is_vault(root):
            return vaults.Vault(root, v["folders"])
        return None

    def _charge(self, kind, usd, seconds=0):
        self.spend.add(usd)
        if self.history:
            self.history.cost(self.conv, kind, usd, seconds)

    def _note(self, who, text, sources=None):
        if self.history and self.store.value["keep_history"]:
            self.history.say(self.conv, who, text, sources)

    def _may_spend(self):
        return self.spend.today() < self.store.value["daily_limit_usd"]

    async def _refuse(self):
        await self._error("Today's spending limit is reached. You can raise it in the settings.")

    async def _error(self, text):
        self.recording = False  # the body stops listening too
        await self._mood("sad")
        await self.send_json({"type": "error", "text": text})
        await self.send_json({"type": "state", "state": "idle"})

    async def _mood(self, name):
        if name in MOODS:
            await self.send_json({"type": "express", "mood": name, **MOODS[name]})

    @staticmethod
    def _connect_problem(e):
        status = getattr(e, "status", None)
        if status == 401:
            return "OpenAI did not accept the key."
        if status == 429:
            return "OpenAI says the account is out of credit or too busy."
        return "Can't reach OpenAI right now."


assert all(m in MOODS for m in EXPRESS_TOOL["parameters"]["properties"]["mood"]["enum"])
assert MODELS
