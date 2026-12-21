"""The chain engine: speech-to-text, a text model of your choice, text-to-speech. Against pretend providers."""

import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from turbo import server
from turbo.chain import anthropic_messages, chat_cost

SPEECH = b"\x05\x00" * 4800  # 0.1 s of answer


class FakeProviders:
    def __init__(self):
        self.chats, self.speeches, self.heard = [], [], "What is your name?"
        self.first_call = None  # a tool call the model makes before answering
        self.cost = 0.002  # what OpenRouter reports

    async def transcribe(self, request):
        assert request.headers["Authorization"] == "Bearer test-key"
        form = await request.post()
        assert form["model"] == "gpt-transcribe" and form["file"].file.read(4) == b"RIFF"
        return web.json_response({"text": self.heard})

    async def speech(self, request):
        self.speeches.append(await request.json())
        return web.Response(body=SPEECH, content_type="application/octet-stream")

    async def chat(self, request):
        body = await request.json()
        self.chats.append({"headers": dict(request.headers), "body": body})
        if self.first_call and len(self.chats) == 1:
            name, args = self.first_call
            message = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "call1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}
        else:
            message = {"role": "assistant", "content": "I'm Bunny."}
        return web.json_response({"choices": [{"message": message}], "usage": {
            "prompt_tokens": 1000, "completion_tokens": 100, "cost": self.cost}})

    async def messages(self, request):
        body = await request.json()
        self.chats.append({"headers": dict(request.headers), "body": body})
        if self.first_call and len(self.chats) == 1:
            name, args = self.first_call
            content = [{"type": "text", "text": "Ears up!"}, {"type": "tool_use", "id": "toolu_1", "name": name, "input": args}]
        else:
            content = [{"type": "text", "text": "I'm Bunny."}]
        return web.json_response({"content": content, "usage": {"input_tokens": 1000, "output_tokens": 100}})


@pytest.fixture
async def chain(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "claude-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "router-key")
    fake = FakeProviders()
    upstream = web.Application()
    upstream.router.add_post("/v1/audio/transcriptions", fake.transcribe)
    upstream.router.add_post("/v1/audio/speech", fake.speech)
    upstream.router.add_post("/v1/chat/completions", fake.chat)
    upstream.router.add_post("/v1/messages", fake.messages)
    providers = TestServer(upstream)
    await providers.start_server()
    url = lambda path: str(providers.make_url(path))
    urls = {"transcribe": url("/v1/audio/transcriptions"), "speech": url("/v1/audio/speech"),
            "chat": url("/v1/chat/completions")}
    from turbo.memory import Notebook
    book = Notebook(tmp_path / "notebook.md")
    from turbo.sources import Sources
    client = TestClient(TestServer(server.make_app(tmp_path, notebook=book, chain_urls=urls,
                                                   sources=Sources(tmp_path / "mcp.json"))))
    await client.start_server()
    client.origin = {"Origin": f"http://127.0.0.1:{client.port}"}
    client.urls, client.book = urls, book
    client.url = url
    await client.put("/api/settings", json={"engine": "chain", "memory": False}, headers=client.origin)
    yield client, fake
    await client.close()
    await providers.close()


async def until(ws, want):
    seen = []
    async with asyncio.timeout(5):
        while True:
            m = await ws.receive()
            assert m.type.name in ("TEXT", "BINARY"), m
            seen.append(m.data if m.type.name == "BINARY" else json.loads(m.data))
            if isinstance(seen[-1], dict) and all(seen[-1].get(k) == v for k, v in want.items()):
                return seen


async def talk(ws):
    await ws.send_json({"type": "press", "rate": 16000, "channels": 2})
    await until(ws, {"state": "listening"})
    await ws.send_bytes(b"\x07\x00\x09\x00" * 16000)  # one second, both microphones
    await ws.send_json({"type": "release"})


async def test_a_question_goes_through_the_chain(chain):
    client, fake = chain
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    seen = await until(ws, {"state": "done"})
    assert {"type": "heard", "text": "What is your name?"} in seen
    assert SPEECH in seen and any(isinstance(m, dict) and m.get("delta") == "I'm Bunny." for m in seen)
    body = fake.chats[0]["body"]
    assert body["model"] == "gpt-6-luna" and body["reasoning_effort"] == "none" and body["messages"][0]["role"] == "system"
    assert "speech-to-text" in body["messages"][0]["content"] and "Speech-to-text:" not in body["messages"][0]["content"]
    assert body["messages"][-1] == {"role": "user", "content": "What is your name?"}
    assert fake.speeches[0]["input"] == "I'm Bunny." and fake.speeches[0]["response_format"] == "pcm"
    # Remembered within the conversation, like the voice-to-voice engine.
    await talk(ws)
    await until(ws, {"state": "done"})
    assert [m["role"] for m in fake.chats[1]["body"]["messages"][1:]] == ["user", "assistant", "user"]
    history = await (await client.get("/api/history")).json()
    assert history[0]["questions"] == 2 and history[0]["cost"] > 0
    conv = await (await client.get(f"/api/history/{history[0]['id']}")).json()
    assert conv["model"] == "openai/gpt-6-luna"


async def test_tools_work_in_the_chain(chain):
    client, fake = chain
    fake.first_call = ("remember", {"fact": "Sam's partner is called Alex."})
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    assert client.book.facts()[-1].endswith("Sam's partner is called Alex.")
    result = fake.chats[1]["body"]["messages"][-1]
    assert result["role"] == "tool" and json.loads(result["content"])["ok"] is True
    assert {t["function"]["name"] for t in fake.chats[0]["body"]["tools"]} >= {"express", "remember", "forget"}


async def test_claude_gets_its_own_message_format(chain):
    client, fake = chain
    client.app[server.CHAIN_URLS]["chat"] = client.url("/v1/messages")
    await client.put("/api/settings", json={"engine": "chain", "memory": False, "chain_provider": "anthropic",
                                            "chain_model": "claude-haiku-5-5"}, headers=client.origin)
    fake.first_call = ("express", {"mood": "happy"})
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    seen = await until(ws, {"state": "done"})
    first, second = fake.chats[0], fake.chats[1]
    assert first["headers"]["Authorization"] == "Bearer claude-key" and "anthropic-version" in first["headers"]
    assert first["body"]["model"] == "claude-haiku-5-5" and isinstance(first["body"]["system"], str)
    assert first["body"]["tools"][0]["input_schema"]["type"] == "object"
    assert second["body"]["messages"][1]["content"][1]["type"] == "tool_use"
    assert second["body"]["messages"][2]["content"][0] == {"type": "tool_result", "tool_use_id": "toolu_1", "content": '{"ok": true}'}
    assert any(isinstance(m, dict) and m.get("mood") == "happy" for m in seen)
    assert [s["input"] for s in fake.speeches] == ["Ears up!", "I'm Bunny."]


async def test_openrouter_cost_counts_toward_the_limit(chain):
    client, fake = chain
    await client.put("/api/settings", json={"engine": "chain", "memory": False, "chain_provider": "openrouter",
                                            "chain_model": "meta-llama/llama-4-scout", "daily_limit_usd": 0.5},
                     headers=client.origin)
    fake.cost = 0.6
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    assert fake.chats[0]["headers"]["Authorization"] == "Bearer router-key"
    assert fake.chats[0]["body"]["max_tokens"] == 1024
    await ws.send_json({"type": "press", "rate": 16000, "channels": 2})
    seen = await until(ws, {"type": "error"})
    assert "spending limit" in seen[-1]["text"]


async def test_a_missing_key_is_said_plainly(chain, monkeypatch):
    client, fake = chain
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    await client.put("/api/settings", json={"engine": "chain", "chain_provider": "anthropic",
                                            "chain_model": "claude-haiku-5-5"}, headers=client.origin)
    state = await (await client.get("/api/settings")).json()
    assert state["providers"]["anthropic"]["has_key"] is False and state["providers"]["ollama"]["has_key"] is True
    ws = await client.ws_connect("/ws", headers=client.origin)
    await ws.send_json({"type": "press", "rate": 16000, "channels": 2})
    seen = await until(ws, {"type": "error"})
    assert "ANTHROPIC_API_KEY" in seen[-1]["text"] and fake.chats == []


async def test_changing_the_engine_takes_effect_at_the_next_press(chain):
    client, fake = chain
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    await client.put("/api/settings", json={"engine": "realtime"}, headers=client.origin)
    bodies = list(client.app[server.BODIES])
    await ws.send_json({"type": "press", "rate": 16000, "channels": 2})
    await until(ws, {"type": "error"})  # no realtime server here, so it can't connect; what matters is the switch
    assert [b.kind for b in client.app[server.BODIES]] == ["realtime"] and bodies[0].kind == "chain"


def test_messages_translate_for_claude():
    msgs = [{"role": "user", "content": "Hi"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "a", "type": "function", "function": {"name": "express", "arguments": '{"mood": "happy"}'}},
                {"id": "b", "type": "function", "function": {"name": "search_web", "arguments": '{"query": "x"}'}}]},
            {"role": "tool", "tool_call_id": "a", "content": "ok"},
            {"role": "tool", "tool_call_id": "b", "content": "found"},
            {"role": "assistant", "content": "Done."}]
    out = anthropic_messages(msgs)
    assert [m["role"] for m in out] == ["user", "assistant", "user", "assistant"]
    assert [b["tool_use_id"] for b in out[2]["content"]] == ["a", "b"]
    assert out[1]["content"][0] == {"type": "tool_use", "id": "a", "name": "express", "input": {"mood": "happy"}}


def test_costs_follow_each_providers_prices():
    assert chat_cost("anthropic", "claude-haiku-5-5", {"input_tokens": 1_000_000, "output_tokens": 1_000_000}) == pytest.approx(0.60)
    assert chat_cost("openai", "gpt-5.4-mini", {"prompt_tokens": 1_000_000, "completion_tokens": 0,
                                                "prompt_tokens_details": {"cached_tokens": 1_000_000}}) == pytest.approx(0.075)
    assert chat_cost("openrouter", "anything", {"cost": 0.0123}) == pytest.approx(0.0123)
    assert chat_cost("ollama", "llama3", {}) == 0


async def test_the_chain_uses_connected_sources(chain, tmp_path):
    import sys
    from pathlib import Path
    client, fake = chain
    (tmp_path / "mcp.json").write_text(json.dumps({"mcpServers": {"house": {
        "command": sys.executable, "args": [str(Path(__file__).with_name("house_mcp.py"))]}}}))
    status = await (await client.post("/api/sources/reload", headers=client.origin)).json()
    assert status["servers"]["house"]["state"] == "connected"
    await client.put("/api/settings", json={"engine": "chain", "memory": False, "mcp": {"house": {"on": True}}},
                     headers=client.origin)
    fake.first_call = ("house__find_note", {"query": "boiler"})
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    result = fake.chats[1]["body"]["messages"][-1]
    assert result["role"] == "tool" and "attic" in json.loads(result["content"])["result"]


async def test_read_aloud(chain):
    from turbo.settings import body_token
    client, fake = chain

    async def speak(text):
        return await client.post("/api/speak", headers=client.origin, json={"text": text})

    assert (await client.post("/api/speak", json={"text": "Hi"})).status == 403
    assert (await speak("   ")).status == 400
    assert (await speak("a" * 501)).status == 400
    assert (await speak("Hi")).status == 503
    token = body_token(client.app[server.FOLDER])
    ws = await client.ws_connect("/body", headers={"Authorization": f"Bearer {token}"})
    await until(ws, {"type": "config"})
    assert (await speak(" Dinner is ready! ")).status == 200
    assert SPEECH in await until(ws, {"state": "done"})
    assert fake.speeches[0]["input"] == "Dinner is ready!"
    assert not fake.chats and client.app[server.SPEND].today() > 0
    assert (await speak("Again")).status == 409
    await ws.send_json({"type": "press"})
    await until(ws, {"state": "listening"})
    assert (await speak("Busy")).status == 409
    assert len(fake.speeches) == 1
    await ws.close()


@pytest.mark.parametrize("played", [True, False])
async def test_message_waits_for_player(chain, played):
    from turbo.settings import body_token
    client, fake = chain
    token = body_token(client.app[server.FOLDER])
    ws = await client.ws_connect("/body", headers={"Authorization": f"Bearer {token}"})
    await until(ws, {"type": "config"})
    await ws.send_json({"type": "playback_ready"})
    pending = asyncio.ensure_future(client.post("/api/speak", headers=client.origin, json={"text": "Hi"}))
    frames = await until(ws, {"state": "done"})
    assert frames[:-1] == [server.CHIME, SPEECH]
    assert not pending.done()
    await ws.send_json({"type": "playback", "id": frames[-1]["playback_id"], "ok": played})
    response = await pending
    if played:
        assert (await response.json())["confirmed"]
    else:
        assert response.status == 502
    await ws.close()
