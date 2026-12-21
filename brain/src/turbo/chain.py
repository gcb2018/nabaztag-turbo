"""The chain engine: speech-to-text, then a text model of your choice, then text-to-speech.

Slower than voice-to-voice (OpenAI Realtime), but any text model works: OpenAI, OpenRouter, Anthropic (Claude)
or a local model through Ollama. Speech-to-text and text-to-speech use OpenAI, so an OpenAI key is still needed.
Everything about the rabbit itself (microphones, moods, history, memory, notebook, web search, spending limit)
comes from Brain.
"""

import asyncio
import io
import json
import logging
import time
import wave
from datetime import datetime

import aiohttp

from . import memory, vault as vaults
from .brain import BYTES_PER_MS, EXPRESS_TOOL, FORGET_TOOL, MIN_SPEECH_MS, REMEMBER_TOOL, SEARCH_TOOL, Brain, best_side, \
    remove_rumble, to_24k
from .settings import (CHAT_PRICES, PROVIDERS, TRANSCRIBE_MODEL, TRANSCRIBE_USD_PER_MINUTE, TTS_MODEL, TTS_PRICE,
                       TTS_USD_PER_MINUTE, api_key, instructions)

log = logging.getLogger("turbo.chain")

OPENAI = "https://api.openai.com/v1"
MAX_ROUNDS = 4  # tool calls before it must answer
PROBLEMS = {401: "did not accept the key", 402: "is out of credit", 429: "is out of credit or too busy"}


class ChainError(Exception):
    pass


def wav(pcm, rate=24000):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return out.getvalue()


# --- text models: one internal message format (OpenAI chat style), translated for Anthropic ---

def openai_tools(tools):
    return [{"type": "function", "function": {k: t[k] for k in ("name", "description", "parameters")}} for t in tools]


def anthropic_messages(messages):
    """OpenAI-style messages to Anthropic's: tool calls become tool_use blocks, tool results a user message."""
    out = []
    for m in messages:
        if m["role"] == "tool":
            block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        elif m["role"] == "assistant" and m.get("tool_calls"):
            blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
            blocks += [{"type": "tool_use", "id": c["id"], "name": c["function"]["name"],
                        "input": json.loads(c["function"]["arguments"] or "{}")} for c in m["tool_calls"]]
            out.append({"role": "assistant", "content": blocks})
        else:
            out.append({"role": m["role"], "content": m["content"] or ""})
    return out


def chat_cost(provider, model, usage):
    """USD for one text-model answer. OpenRouter reports it (in credits, which are dollars); Ollama is free."""
    usage = usage or {}
    if provider == "openrouter":
        return float(usage.get("cost") or 0)
    if provider == "ollama":
        return 0.0
    price = CHAT_PRICES[provider][model]
    if provider == "anthropic":
        return (usage.get("input_tokens", 0) * price["in"] + usage.get("cache_read_input_tokens", 0) * price["cached"]
                + (usage.get("cache_creation_input_tokens") or 0) * price["write"]
                + usage.get("output_tokens", 0) * price["out"]) / 1_000_000
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
    return ((usage.get("prompt_tokens", 0) - cached) * price["in"] + cached * price["cached"]
            + usage.get("completion_tokens", 0) * price["out"]) / 1_000_000


async def think(http, provider, model, key, system, messages, tools, url=None):
    """One answer from the text model: (text, tool calls in OpenAI style, cost in USD)."""
    url = url or PROVIDERS[provider]["url"]
    if provider == "anthropic":
        body = {"model": model, "max_tokens": 1024, "system": system, "messages": anthropic_messages(messages),
                "tools": [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                          for t in tools]}
        headers = {"Authorization": f"Bearer {key}", "anthropic-version": "2026-10-21"}
    else:
        body = {"model": model, "messages": [{"role": "system", "content": system}, *messages],
                "tools": openai_tools(tools)}
        body["max_completion_tokens" if provider == "openai" else "max_tokens"] = 1024
        if provider == "openai":
            body["reasoning_effort"] = "none"  # a quick spoken answer; also required for tools on gpt-6-luna
        headers = {"Authorization": f"Bearer {key}"} if key else {}
    async with http.post(url, json=body, headers=headers, timeout=aiohttp.ClientTimeout(total=60)) as r:
        data = await r.json(content_type=None)
        if r.status >= 400 or (isinstance(data, dict) and data.get("error")):
            err = (data or {}).get("error") if isinstance(data, dict) else None
            message = (err.get("message") if isinstance(err, dict) else err) or f"status {r.status}"
            log.warning("%s refused: %s", provider, message)
            raise ChainError(f"{PROVIDERS[provider]['label'].split(' (')[0]} "
                             f"{PROBLEMS.get(r.status, 'could not answer')}.")
    cost = chat_cost(provider, model, data.get("usage"))
    if provider == "anthropic":
        text = " ".join(b.get("text", "") for b in data.get("content") or [] if b.get("type") == "text").strip()
        calls = [{"id": b["id"], "type": "function",
                  "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})}}
                 for b in data.get("content") or [] if b.get("type") == "tool_use"]
        return text, calls, cost
    message = ((data.get("choices") or [{}])[0]).get("message") or {}
    return (message.get("content") or "").strip(), message.get("tool_calls") or [], cost


async def transcribe(http, key, pcm, url=f"{OPENAI}/audio/transcriptions"):
    form = aiohttp.FormData()
    form.add_field("model", TRANSCRIBE_MODEL)
    form.add_field("file", wav(pcm), filename="speech.wav", content_type="audio/wav")
    async with http.post(url, data=form, headers={"Authorization": f"Bearer {key}"},
                         timeout=aiohttp.ClientTimeout(total=30)) as r:
        data = await r.json(content_type=None)
        if r.status >= 400:
            raise ChainError(f"Speech-to-text {PROBLEMS.get(r.status, 'did not work')}.")
    return (data.get("text") or "").strip()


async def speech_chunks(http, key, text, s, url):
    body = {"model": TTS_MODEL, "input": text[:4000], "voice": s["voice"], "response_format": "pcm",
            "speed": s["speed"]}
    rest = b""
    async with http.post(url, json=body, headers={"Authorization": f"Bearer {key}"},
                         timeout=aiohttp.ClientTimeout(total=60)) as r:
        if r.status >= 400:
            raise ChainError(f"Text-to-speech {PROBLEMS.get(r.status, 'did not work')}.")
        async for chunk in r.content.iter_chunked(9600):
            chunk, rest = rest + chunk, b""
            if len(chunk) % 2:
                chunk, rest = chunk[:-1], chunk[-1:]
            if chunk:
                yield chunk


def speech_cost(text, size):
    seconds = size / BYTES_PER_MS / 1000
    return len(text) / 4 * TTS_PRICE["text_in"] / 1_000_000 + seconds / 60 * TTS_USD_PER_MINUTE


# --- the brain ---

class ChainBrain(Brain):
    kind = "chain"

    def __init__(self, *args, chain_urls=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.urls = chain_urls or {}  # tests point these at a fake
        self.messages = []
        self.system = ""
        self.tools = []
        self.turn = None  # the task answering the last recording
        self.open = False

    async def _connect(self):
        s = self.store.value
        if self.open and time.monotonic() - self.started <= s["chat_minutes"] * 60:
            return
        await self.close()
        provider = s["chain_provider"]
        need = PROVIDERS[provider]["key"]
        folder = self.keys_folder()
        if need and not api_key(folder, need):
            raise ChainError(f"There is no {need} yet. Add it to ~/.config/nabaztag-turbo/keys.env.")
        self.model = f"{provider}/{s['chain_model']}"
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
        names = self.sources.names(s) if self.sources else ()
        self.vault = self._open_vault()
        self.system = instructions(s, datetime.now(), recent, facts, engine="chain", sources=names, vault=bool(self.vault))
        self.tools = [EXPRESS_TOOL] + ([SEARCH_TOOL] if s["web_search"] else []) + (
            [REMEMBER_TOOL, FORGET_TOOL] if use_notebook else []) + (self.sources.tools(s) if self.sources else []) + (
            vaults.TOOLS if self.vault else [])
        self.messages = []
        self.http = aiohttp.ClientSession()
        self.open = True
        self.watcher = asyncio.create_task(self._watch())

    def keys_folder(self):
        return self.urls.get("keys_folder") or self.store.path.parent

    async def press(self, played_ms=0, rate=24000, channels=1):
        await self._interrupt(played_ms)
        if not self._may_spend():
            await self._refuse()
            return
        try:
            await self._connect()
        except ChainError as e:
            await self.close()
            await self._error(str(e))
            return
        self.heard_now.clear()
        self.recording, self.recorded = True, 0
        self.rate, self.pending = (16000 if rate == 16000 else 24000), bytearray()
        self.channels = 2 if channels == 2 and self.rate == 16000 else 1
        self.active = time.monotonic()
        await self._mood("listening")
        await self.send_json({"type": "state", "state": "listening"})

    async def audio(self, pcm):
        if self.recording and not len(pcm) % 2 and len(self.pending) < 60_000 * (self.rate // 500) * self.channels:
            self.pending += pcm

    async def release(self):
        if not self.recording:
            return
        self.recording = False
        raw, self.pending = bytes(self.pending), bytearray()
        if self.rate == 16000:
            if self.channels == 2:
                pcm, side = best_side(raw)
                log.info("%s: used the %s microphone", self.source, side)
            else:
                pcm = remove_rumble(raw)
            pcm = to_24k(pcm)
        else:
            pcm = raw
        ms = len(pcm) / BYTES_PER_MS
        if ms < MIN_SPEECH_MS:
            await self._mood("neutral")
            await self.send_json({"type": "state", "state": "idle"})
            await self.send_json({"type": "hint", "text": "Hold the button while you talk."})
            return
        self._keep(pcm)
        log.info("%s: %.1f s of speech sent", self.source, ms / 1000)
        await self._mood("thinking")
        await self.send_json({"type": "state", "state": "thinking"})
        self.idle.clear()
        self.turn = asyncio.create_task(self._answer_turn(pcm, ms))

    async def _answer_turn(self, pcm, ms):
        s = self.store.value
        provider, model = s["chain_provider"], s["chain_model"]
        openai_key = api_key(self.keys_folder())
        llm_key = api_key(self.keys_folder(), PROVIDERS[provider]["key"]) if PROVIDERS[provider]["key"] else ""
        try:
            words = await transcribe(self.http, openai_key, pcm, self.urls.get("transcribe", f"{OPENAI}/audio/transcriptions"))
            self._charge("listening", ms / 60_000 * TRANSCRIBE_USD_PER_MINUTE, ms / 1000)
            await self.send_json({"type": "heard", "text": words})
            log.info("%s: heard %r", self.source, words[:200])
            self._note("you", words)
            self.heard = (self.heard + [words])[-3:]
            self.heard_now.set()
            self.messages.append({"role": "user", "content": words or "(Speech-to-text heard nothing clear.)"})
            for _ in range(MAX_ROUNDS):
                if not self._may_spend():
                    await self._refuse()
                    return
                text, calls, cost = await think(self.http, provider, model, llm_key, self.system, self.messages,
                                                self.tools, self.urls.get("chat"))
                self._charge("thinking", cost)
                self.messages.append({"role": "assistant", "content": text or None, **({"tool_calls": calls} if calls else {})})
                if text:
                    await self._speak(text)
                if not calls:
                    break
                for call in calls:
                    self.messages.append({"role": "tool", "tool_call_id": call["id"],
                                          "content": await self._use_tool(call["function"]["name"], call["function"]["arguments"])})
            log.info("%s: answer completed", self.source)
        except ChainError as e:
            await self._error(str(e))
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError) as e:
            log.warning("%s: chain failed: %s", self.source, type(e).__name__)
            await self._error("Something went wrong on the way to the answer. Please try again.")
        finally:
            self.idle.set()
            self.active = time.monotonic()
            await self.send_json({"type": "spend", "today": self.spend.today()})
            if asyncio.current_task() is self.turn and not self.recording:
                await self.send_json({"type": "state", "state": "done"})

    async def _use_tool(self, name, arguments):
        try:
            args = json.loads(arguments or "{}")
        except ValueError:
            return json.dumps({"error": "unreadable arguments"})
        if not isinstance(args, dict):
            return json.dumps({"error": "unreadable arguments"})
        if name == "express":
            await self._mood(args.get("mood"))
            return '{"ok": true}'
        if name == "search_web":
            await self._mood("thinking")
            await self.send_json({"type": "state", "state": "searching"})
            return await self._search(str(args.get("query", ""))[:300])
        if name in ("remember", "forget") and self.notebook:
            change = self.notebook.remember if name == "remember" else self.notebook.forget
            outcome = await asyncio.to_thread(change, str(args.get("fact", "")))
            log.info("%s: notebook %s: %s", self.source, name, outcome.get("result") or outcome.get("error"))
            return json.dumps(outcome)
        if name in ("vault_search", "vault_read") and self.vault:
            log.info("%s: %s", self.source, name)
            await self._mood("thinking")
            await self.send_json({"type": "state", "state": "searching"})
            return await asyncio.to_thread(self.vault.use, name, arguments)
        if self.sources and self.sources.has(self.store.value, name):
            await self._mood("thinking")
            await self.send_json({"type": "state", "state": "searching"})
            return await self.sources.call(self.store.value, name, arguments)
        return json.dumps({"error": f"no tool called {name}"})

    async def _speak(self, text):
        """Text-to-speech, streamed to the body as it arrives."""
        s = self.store.value
        item = f"say{len(self.messages)}"
        self.spoken.append([item, 0])
        await self.send_json({"type": "state", "state": "speaking"})
        await self.send_json({"type": "said", "id": item, "delta": text})
        url = self.urls.get("speech", f"{OPENAI}/audio/speech")
        sent = 0
        async for chunk in speech_chunks(self.http, api_key(self.keys_folder()), text, s, url):
            sent += len(chunk)
            self.spoken[-1][1] += len(chunk) / BYTES_PER_MS
            await self.send_audio(chunk)
        self._charge("speaking", speech_cost(text, sent))
        self._note("rabbit", text)

    async def _interrupt(self, played_ms):
        turn, self.turn = self.turn, None
        if turn and not turn.done():
            turn.cancel()
            try:
                await turn
            except (asyncio.CancelledError, Exception):  # noqa: BLE001  stopping it is all that matters
                pass
        spoken, self.spoken = self.spoken, []
        heard = sum(ms for _, ms in spoken)
        if spoken and played_ms < heard and self.messages and self.messages[-1]["role"] == "assistant":
            # So it knows its last answer was cut off.
            self.messages[-1]["content"] = (self.messages[-1]["content"] or "") + " [interrupted: not all of this was heard]"
        self.idle.set()

    async def close(self):
        turn, self.turn = self.turn, None
        if turn and not turn.done() and turn is not asyncio.current_task():
            turn.cancel()
        self.open = False
        self.messages = []
        await super().close()

    @staticmethod
    def _connect_problem(e):
        return str(e)


assert memory  # the notes after each conversation come from Brain.close
