import asyncio
import base64
import json
import time

import pytest
from aiohttp import WSServerHandshakeError, web
from aiohttp.test_utils import TestClient, TestServer

from turbo import server
from turbo.history import History
from turbo.memory import Notebook
from turbo.settings import SettingsError, Spend, clean, instructions, usage_cost

SECOND = b"\x01\x00" * 24000


class FakeOpenAI:
    """Plays OpenAI's side of the conversation."""

    def __init__(self):
        self.got, self.finish, self.only_ears, self.n = [], True, False, 0
        self.refuse = self.warm_up = self.look_up = False
        self.note = None  # arguments for a remember call
        self.note_tool = "remember"  # which tool that call uses
        self.no_words = False  # speech-to-text never answers
        self.searched = []
        self.ended = asyncio.Event()

    async def handler(self, request):
        assert request.headers["Authorization"] == "Bearer test-key"
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        active = None
        async for msg in ws:
            e = json.loads(msg.data)
            self.got.append(e)
            if self.refuse and e["type"] == "input_audio_buffer.clear":
                await ws.send_json({"type": "error", "error": {"code": "x", "message": "No credits."}})
                await ws.close()
                break
            if e["type"] == "response.create":
                self.n += 1
                active = f"item{self.n}"
                if self.only_ears:
                    self.only_ears = False
                    await ws.send_json({"type": "response.function_call_arguments.done", "name": "express",
                                        "call_id": "c1", "arguments": '{"mood": "happy"}'})
                    await self.done(ws, [{"type": "function_call", "call_id": "c1"}])
                    continue
                await ws.send_json({"type": "response.output_audio.delta", "item_id": active,
                                    "delta": base64.b64encode(SECOND).decode()})
                if self.look_up:
                    self.look_up = False
                    await ws.send_json({"type": "response.function_call_arguments.done", "name": "search_web",
                                        "call_id": "s1", "arguments": '{"query": "news"}'})
                    await self.done(ws, [{"type": "message", "phase": "commentary"},
                                         {"type": "function_call", "call_id": "s1"}])
                    continue
                if self.note:
                    note, self.note = self.note, None
                    await ws.send_json({"type": "response.function_call_arguments.done", "name": self.note_tool,
                                        "call_id": "n1", "arguments": note})
                    await self.done(ws, [{"type": "function_call", "call_id": "n1", "name": self.note_tool}])
                    continue
                if self.warm_up:
                    self.warm_up = False
                    await self.done(ws, [{"type": "message", "phase": "commentary"},
                                         {"type": "function_call", "call_id": "c1"}])
                    continue
                await ws.send_json({"type": "response.output_audio_transcript.delta", "item_id": active, "delta": "Hi"})
                if self.finish:
                    await self.done(ws, [{"type": "message", "id": active}])
            elif e["type"] == "input_audio_buffer.commit" and not self.no_words:
                await ws.send_json({"type": "conversation.item.input_audio_transcription.completed",
                                    "item_id": "u", "transcript": "How are you?"})
            elif e["type"] == "response.cancel":
                await ws.send_json({"type": "response.output_audio.delta", "item_id": active,
                                    "delta": base64.b64encode(b"\x09\x00" * 10).decode()})
                await self.done(ws, [], "cancelled")
        self.ended.set()
        return ws

    async def done(self, ws, output, status="completed"):
        await ws.send_json({"type": "response.done", "response": {
            "status": status, "output": output,
            "usage": {"input_token_details": {"audio_tokens": 1000}, "output_token_details": {"audio_tokens": 1000}}}})

    async def search(self, request):
        assert request.headers["Authorization"] == "Bearer test-key"
        self.searched.append(await request.json())
        return web.json_response({"output": [
            {"type": "web_search_call", "status": "completed"},
            {"type": "message", "content": [{"type": "output_text", "text": "The rabbit won. ([example.com](https://example.com/race))", "annotations": [
                {"type": "url_citation", "url": "https://example.com/race", "title": "Race news"},
                {"type": "url_citation", "url": "javascript:alert(1)", "title": "bad"}]}]}],
            "usage": {"input_tokens": 1000, "output_tokens": 100}})

    def types(self):
        return [e["type"] for e in self.got]


def built_pages(folder):
    """A tiny stand-in for the Next.js export."""
    (folder / "_next" / "static").mkdir(parents=True)
    (folder / "index.html").write_text("<html><script>self.start=1</script><script src=\"/_next/static/a.js\"></script></html>")
    (folder / "history.html").write_text("<html>history</html>")
    (folder / "_next" / "static" / "a.js").write_text("console.log(1)")
    (folder / "mic.js").write_text("registerProcessor()")
    return folder


@pytest.fixture
async def rabbit(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    fake = FakeOpenAI()
    upstream = web.Application()
    upstream.router.add_get("/v1", fake.handler)
    upstream.router.add_post("/v1/responses", fake.search)
    openai = TestServer(upstream)
    await openai.start_server()
    client = TestClient(TestServer(server.make_app(tmp_path, str(openai.make_url("/v1")),
                                                   str(openai.make_url("/v1/responses")),
                                                   web_dir=built_pages(tmp_path / "out"))))
    await client.start_server()
    client.origin = {"Origin": f"http://127.0.0.1:{client.port}"}
    yield client, fake
    await client.close()
    await openai.close()


async def until(ws, want):
    """Read messages until one matches; returns everything read."""
    seen = []
    async with asyncio.timeout(5):
        while True:
            m = await ws.receive()
            assert m.type.name in ("TEXT", "BINARY"), m
            seen.append(m.data if m.type.name == "BINARY" else json.loads(m.data))
            if isinstance(seen[-1], dict) and all(seen[-1].get(k) == v for k, v in want.items()):
                return seen


async def talk(ws, played=0):
    await ws.send_json({"type": "press", "played_ms": played})
    await until(ws, {"state": "listening"})
    await ws.send_bytes(SECOND)
    await ws.send_json({"type": "release"})


async def test_a_question_gets_a_spoken_answer(rabbit):
    client, fake = rabbit
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    seen = await until(ws, {"state": "done"})
    assert SECOND in seen
    assert {"type": "said", "id": "item1", "delta": "Hi"} in seen
    assert fake.types() == ["session.update", "input_audio_buffer.clear", "input_audio_buffer.append",
                            "input_audio_buffer.commit", "conversation.item.create", "response.create"]
    words = next(e["item"] for e in fake.got if e["type"] == "conversation.item.create")
    assert words["role"] == "user" and words["content"][0]["text"] == 'Speech-to-text: "How are you?"'
    assert "Speech-to-text:" in fake.got[0]["session"]["instructions"]
    assert fake.got[0]["session"]["audio"]["input"]["turn_detection"] is None
    assert fake.got[0]["session"]["audio"]["input"]["transcription"]["model"] == "gpt-4o-transcribe"
    assert fake.got[0]["session"]["audio"]["input"]["noise_reduction"] is None  # it ate words on the rabbit
    assert client.app[server.SPEND].today() == pytest.approx(0.096 + 0.006 / 60)


async def test_pressing_again_interrupts_and_tells_what_was_heard(rabbit):
    client, fake = rabbit
    fake.finish = False
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"type": "said"})
    fake.finish = True
    await talk(ws, played=400)
    seen = await until(ws, {"state": "done"})
    assert b"\x09\x00" * 10 not in seen
    cut = next(e for e in fake.got if e["type"] == "conversation.item.truncate")
    assert (cut["item_id"], cut["audio_end_ms"]) == ("item1", 400)
    assert fake.types().count("response.create") == 2


async def test_it_still_speaks_after_only_moving_its_ears(rabbit):
    client, fake = rabbit
    fake.only_ears = True
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    seen = await until(ws, {"state": "done"})
    assert any(isinstance(m, dict) and m.get("mood") == "happy" for m in seen)
    assert SECOND in seen
    assert "conversation.item.create" in fake.types()


async def test_the_real_answer_follows_a_warm_up_line(rabbit):
    client, fake = rabbit
    fake.warm_up = True
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    seen = await until(ws, {"state": "done"})
    assert seen.count(SECOND) == 2
    # Interrupting halfway through the second part leaves the first part whole.
    await ws.send_json({"type": "press", "played_ms": 1400})
    await until(ws, {"state": "listening"})
    cuts = [(e["item_id"], e["audio_end_ms"]) for e in fake.got if e["type"] == "conversation.item.truncate"]
    assert cuts == [("item2", 400)]


async def test_it_looks_things_up_when_allowed(rabbit):
    client, fake = rabbit
    await client.put("/api/settings", json={"web_search": True}, headers=client.origin)
    fake.look_up = True
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    seen = await until(ws, {"state": "done"})
    assert any(t["name"] == "search_web" for t in fake.got[0]["session"]["tools"])
    assert fake.searched[0]["tools"][0]["type"] == "web_search"
    answer = next(e["item"]["output"] for e in fake.got if e["type"] == "conversation.item.create" and e["item"]["type"] == "function_call_output")
    assert json.loads(answer)["answer"] == "The rabbit won."
    shown = next(m for m in seen if isinstance(m, dict) and m["type"] == "searched")
    assert shown["sources"] == [{"title": "Race news", "url": "https://example.com/race"}]
    assert {"type": "state", "state": "searching"} in seen and SECOND in seen
    assert client.app[server.SPEND].today() > 0.01
    # The voice model can mishear, so the search also gets what speech-to-text heard.
    assert "news" in fake.searched[0]["input"] and "- How are you?" in fake.searched[0]["input"]


async def test_no_searching_when_switched_off(rabbit):
    client, fake = rabbit
    fake.look_up = True  # even if the model tries
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    assert [t["name"] for t in fake.got[0]["session"]["tools"]] == ["express"]
    assert fake.searched == []
    assert "switched off" in next(e["item"]["output"] for e in fake.got if e["type"] == "conversation.item.create" and e["item"]["type"] == "function_call_output")


async def test_a_tap_asks_nothing(rabbit):
    client, fake = rabbit
    ws = await client.ws_connect("/ws", headers=client.origin)
    await ws.send_json({"type": "press"})
    await ws.send_json({"type": "release"})
    await until(ws, {"type": "hint"})
    assert "response.create" not in fake.types()


async def test_the_real_reason_is_shown_when_openai_hangs_up(rabbit):
    client, fake = rabbit
    fake.refuse = True
    ws = await client.ws_connect("/ws", headers=client.origin)
    await ws.send_json({"type": "press"})
    seen = await until(ws, {"type": "error"})
    await asyncio.wait_for(fake.ended.wait(), 3)
    fake.refuse = False
    await talk(ws)
    seen += await until(ws, {"state": "done"})
    assert [m["text"] for m in seen if isinstance(m, dict) and m["type"] == "error"] == ["No credits."]


async def test_a_vanished_page_ends_the_paid_connection(rabbit):
    client, fake = rabbit
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    ws._response.connection.transport.abort()  # like a crashed browser
    await asyncio.wait_for(fake.ended.wait(), 3)


async def test_the_spending_limit_stops_it(rabbit):
    client, fake = rabbit
    client.app[server.SPEND].add(1.0)
    ws = await client.ws_connect("/ws", headers=client.origin)
    await ws.send_json({"type": "press"})
    seen = await until(ws, {"state": "idle"})
    assert "limit" in next(m["text"] for m in seen if m["type"] == "error")
    assert fake.got == []


async def test_new_settings_are_used_in_the_next_chat(rabbit):
    client, fake = rabbit
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    r = await client.put("/api/settings", json={"name": "Flappie", "voice": "cedar"}, headers=client.origin)
    assert r.status == 200
    await talk(ws)
    await until(ws, {"state": "done"})
    sessions = [e["session"] for e in fake.got if e["type"] == "session.update"]
    assert len(sessions) == 2
    assert "Flappie" in sessions[1]["instructions"]
    assert sessions[1]["audio"]["output"]["voice"] == "cedar"


async def test_other_websites_are_refused(rabbit):
    client, _ = rabbit
    evil = {"Origin": "http://evil.example"}
    for headers in (evil, {}):
        with pytest.raises(WSServerHandshakeError):
            await client.ws_connect("/ws", headers=headers)
        assert (await client.put("/api/settings", json={}, headers=headers)).status == 403
    assert (await client.get("/api/settings", headers={"Host": "evil.example"})).status == 403


async def test_the_page_never_contains_the_key(rabbit):
    client, _ = rabbit
    for path in ("/", "/history", "/mic.js", "/_next/static/a.js", "/api/settings"):
        r = await client.get(path)
        assert r.status == 200
        assert "test-key" not in await r.text()


async def test_pages_come_from_the_build_and_only_their_own_scripts_run(rabbit):
    client, _ = rabbit
    r = await client.get("/")
    assert r.content_type == "text/html"
    csp = r.headers["Content-Security-Policy"]
    assert "'sha256-" in csp and "unsafe-inline" not in csp.split("style-src")[0] and "frame-ancestors 'none'" in csp
    assert (await client.get("/history")).headers["Cache-Control"] == "no-store"
    assert "immutable" in (await client.get("/_next/static/a.js")).headers["Cache-Control"]
    for path in ("/nope", "/../settings.json", "/%2e%2e/settings.json", "/api/nope"):
        assert (await client.get(path)).status == 404


async def test_it_says_so_when_the_pages_are_not_built(tmp_path):
    client = TestClient(TestServer(server.make_app(tmp_path, web_dir=tmp_path / "missing")))
    await client.start_server()
    try:
        r = await client.get("/")
        assert r.status == 503 and "pnpm build" in await r.text()
    finally:
        await client.close()


@pytest.mark.parametrize("bad", [{"web_search": "yes"}, {"search_country": "NLD"}, {"model": "other"}, {"daily_limit_usd": 999}, {"humour": "lots"}, {"nope": 1},
                                 {"speed": float("nan")}, {"protocols": [{"when": "x"}]}, {"guardrails": "x"}, []])
def test_wrong_settings_are_refused(bad):
    with pytest.raises(SettingsError):
        clean(bad)


def test_instructions_hold_rules_and_only_active_protocols():
    text = instructions(clean({"guardrails": ["No spoilers."], "protocols": [
        {"name": "A", "when": "noon", "do": "ring", "enabled": True},
        {"name": "B", "when": "dusk", "do": "whistle", "enabled": False}]}))
    assert "No spoilers." in text and "when noon, ring" in text and "whistle" not in text


def test_cached_tokens_are_cheaper(tmp_path):
    usage = {"input_token_details": {"audio_tokens": 1000, "cached_tokens_details": {"audio_tokens": 1000}}}
    assert usage_cost("gpt-realtime-2.1", usage) == pytest.approx(0.0004)
    Spend(tmp_path).add(0.5)
    assert Spend(tmp_path).today() == 0.5


async def test_conversations_are_kept_and_shown(rabbit):
    client, fake = rabbit
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    await ws.close()
    async with asyncio.timeout(5):  # the note for next time is written once the conversation has ended
        while not client.app[server.HISTORY].recent_summaries():
            await asyncio.sleep(0.05)
    listed = await (await client.get("/api/history")).json()
    assert len(listed) == 1 and listed[0]["questions"] == 1 and listed[0]["first"] == "How are you?"
    assert listed[0]["cost"] > 0 and listed[0]["source"] == "page"
    conv = await (await client.get(f"/api/history/{listed[0]['id']}")).json()
    assert [(line["who"], line["text"]) for line in conv["lines"]] == [("you", "How are you?"), ("rabbit", "Hi")]
    assert conv["ended"]
    assert await (await client.get("/api/history?q=nothing-like-this")).json() == []
    usage = await (await client.get("/api/usage")).json()
    assert usage["days"][0]["conversations"] == 1 and usage["days"][0]["cost"] == pytest.approx(listed[0]["cost"])
    assert usage["days"][0]["talked"] == pytest.approx(1.0)


async def test_no_text_is_kept_when_switched_off(rabbit):
    client, fake = rabbit
    await client.put("/api/settings", json={"keep_history": False}, headers=client.origin)
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    assert await (await client.get("/api/history")).json() == []  # nothing heard, so hidden by default
    conv = (await (await client.get("/api/history?all=1")).json())[0]
    assert (await (await client.get(f"/api/history/{conv['id']}")).json())["lines"] == []
    assert conv["cost"] > 0  # costs are still counted


async def test_deleting_keeps_the_usage_figures(rabbit):
    client, fake = rabbit
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    for bad in ({}, {"Origin": "http://evil.example"}):
        assert (await client.delete("/api/history?sure=yes", headers=bad)).status == 403
    assert (await client.delete("/api/history", headers=client.origin)).status == 400
    assert (await client.delete("/api/history?sure=yes", headers=client.origin)).status == 200
    assert await (await client.get("/api/history")).json() == []
    assert (await (await client.get("/api/usage")).json())["days"][0]["cost"] > 0


async def test_the_balance_counts_down(rabbit):
    client, fake = rabbit
    for bad in ({"usd": "8"}, {"usd": -1}, {"usd": True}, {}):
        assert (await client.put("/api/balance", json=bad, headers=client.origin)).status == 400
    b = await (await client.put("/api/balance", json={"usd": 8.9}, headers=client.origin)).json()
    assert b["left"] == 8.9
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    b = (await (await client.get("/api/usage")).json())["balance"]
    assert 8.7 < b["left"] < 8.9 and b["spent_since"] > 0


def test_old_conversations_are_removed(tmp_path):
    from turbo.history import History
    h = History(tmp_path)
    old, new = h.start("page", "m", "v"), h.start("page", "m", "v")
    h.db.execute("UPDATE conversations SET started = started - 10 * 86400 WHERE id = ?", (old,))
    h.db.commit()
    h.prune(5)
    assert [c["id"] for c in h.conversations(heard_only=False)] == [new]
    assert oct((tmp_path / "history.db").stat().st_mode)[-3:] == "600"


async def test_logs_are_kept_and_searchable(rabbit):
    client, fake = rabbit
    from turbo.settings import body_token
    ws = await client.ws_connect("/body", headers={"Authorization": f"Bearer {body_token(client.app[server.FOLDER])}"})
    await ws.send_json({"type": "log", "lines": [{"at": time.time() - 5, "level": "info", "text": "recorded 2.2s"},
                                                 {"level": "warning", "text": "the speaker got stuck"}, "junk"]})
    await talk(ws)
    await until(ws, {"state": "done"})
    found = await (await client.get("/api/logs?q=speaker")).json()
    assert [(x["source"], x["level"], x["text"]) for x in found] == [("rabbit", "warning", "the speaker got stuck")]
    assert len(await (await client.get("/api/logs?source=rabbit")).json()) == 2
    assert (await client.get("/api/logs?source=evil")).status == 400
    # the pretend rabbit in the browser may not write log lines
    page = await client.ws_connect("/ws", headers=client.origin)
    await page.send_json({"type": "log", "lines": [{"text": "fake"}]})
    await asyncio.sleep(0.1)
    assert await (await client.get("/api/logs?q=fake")).json() == []


async def test_a_conversation_can_be_copied_as_text_with_its_logs(rabbit):
    client, fake = rabbit
    from turbo.settings import body_token
    ws = await client.ws_connect("/body", headers={"Authorization": f"Bearer {body_token(client.app[server.FOLDER])}"})
    await ws.send_json({"type": "log", "lines": [{"at": time.time() - 600, "level": "info", "text": "long before"}]})
    await talk(ws)
    await ws.send_json({"type": "log", "lines": [{"level": "warning", "text": "the speaker got stuck"}]})
    await until(ws, {"state": "done"})
    await asyncio.sleep(0.1)
    conv = (await (await client.get("/api/history")).json())[0]
    r = await client.get(f"/api/history/{conv['id']}/text")
    assert r.status == 200 and r.content_type == "text/plain"
    text = await r.text()
    assert "You: How are you?" in text and "Rabbit: Hi" in text and "on the rabbit" in text
    assert "rabbit warning the speaker got stuck" in text and "long before" not in text
    assert text.index("Rabbit: Hi") < text.index("the speaker got stuck")  # words first, then the logs
    assert (await client.get("/api/history/999/text")).status == 404


async def test_sixteen_khz_from_the_rabbit_is_converted_by_the_brain(rabbit):
    client, fake = rabbit
    ws = await client.ws_connect("/ws", headers=client.origin)
    await ws.send_json({"type": "press", "rate": 16000})
    await until(ws, {"state": "listening"})
    await ws.send_bytes(b"\x07\x00" * 16000)  # one second at 16 kHz
    await ws.send_json({"type": "release"})
    await until(ws, {"state": "done"})
    heard = b"".join(base64.b64decode(e["audio"]) for e in fake.got if e["type"] == "input_audio_buffer.append")
    assert len(heard) == 23999 * 2  # steady sound is "drift" and is filtered away; the length stays
    kept = list((client.app[server.FOLDER] / "recordings").glob("*.wav"))
    assert len(kept) == 1 and kept[0].stat().st_size == 44 + len(heard)  # to listen back when it mishears


def test_it_knows_the_time_and_asks_instead_of_guessing():
    from datetime import datetime
    text = instructions(clean({}), datetime(2026, 12, 21, 8, 20))
    assert "Monday 21 December 2026, 08:20" in text and "instead of guessing" in text
    assert "It is now" not in instructions(clean({}))


def test_search_is_for_things_that_change():
    text = instructions(clean({"web_search": True}))
    assert "only for things that change" in text and "without searching" in text


@pytest.fixture
async def lan_page(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(server, "is_local", lambda request: False)  # as if from another computer
    client = TestClient(TestServer(server.make_app(tmp_path, lan=True, hosts=["192.0.2.10"])))
    await client.start_server()
    yield client
    await client.close()


async def test_other_computers_need_the_page_password(lan_page):
    from turbo.settings import page_password
    client = lan_page
    host = {"Host": "192.0.2.10:8765"}
    r = await client.get("/api/settings", headers=host)
    assert r.status == 401 and "Basic" in r.headers["WWW-Authenticate"]
    wrong = base64.b64encode(b"me:nope").decode()
    assert (await client.get("/api/settings", headers={**host, "Authorization": f"Basic {wrong}"})).status == 401
    right = base64.b64encode(f"me:{page_password(client.app[server.FOLDER])}".encode()).decode()
    ok = {**host, "Authorization": f"Basic {right}"}
    assert (await client.get("/api/settings", headers=ok)).status == 200
    assert (await client.get("/api/settings", headers={**ok, "Host": "evil.example"})).status == 403
    assert (await client.put("/api/settings", json={}, headers=ok)).status == 403  # no origin: refused
    assert (await client.put("/api/settings", json={}, headers={**ok, "Origin": "http://192.0.2.10:8765"})).status == 200


async def test_without_lan_other_computers_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "is_local", lambda request: False)
    client = TestClient(TestServer(server.make_app(tmp_path)))
    await client.start_server()
    assert (await client.get("/api/settings")).status == 403
    await client.close()


async def test_the_rabbit_reports_how_it_is_doing(rabbit):
    client, fake = rabbit
    from turbo.settings import body_token
    assert (await (await client.get("/api/rabbit")).json())["online"] is False
    ws = await client.ws_connect("/body", headers={"Authorization": f"Bearer {body_token(client.app[server.FOLDER])}"})
    await ws.send_json({"type": "health", "free_mb": 170, "temp_c": 51, "wifi_dbm": -56, "pynab": "idle",
                        "load": "lots", "evil": "<script>", "up_minutes": True, "last_recording": "x" * 999})
    await asyncio.sleep(0.1)
    s = await (await client.get("/api/rabbit")).json()
    assert s["online"] is True
    assert s["health"] == {"free_mb": 170, "temp_c": 51, "wifi_dbm": -56, "pynab": "idle", "last_recording": "x" * 200}
    await ws.close()
    await asyncio.sleep(0.1)
    assert (await (await client.get("/api/rabbit")).json())["online"] is False
    page = await client.ws_connect("/ws", headers=client.origin)  # the page may not pretend to be the rabbit
    await page.send_json({"type": "health", "free_mb": 1})
    await asyncio.sleep(0.1)
    assert (await (await client.get("/api/rabbit")).json())["health"]["free_mb"] == 170


def test_the_start_up_thump_goes_and_speech_stays():
    import array
    import math
    from turbo.brain import remove_rumble
    rate = 16000
    thump = [int(20000 * math.exp(-i / 3000)) for i in range(rate)]  # a big slow drift, like the microphone's
    voice = [int(3000 * math.sin(2 * math.pi * 400 * i / rate)) for i in range(rate)]
    out = array.array("h", remove_rumble(array.array("h", (t + v for t, v in zip(thump, voice))).tobytes()))
    rms = lambda xs: math.sqrt(sum(x * x for x in xs) / len(xs))  # noqa: E731
    assert abs(sum(out[2000:]) / len(out[2000:])) < 200  # no drift left
    assert 0.8 < rms(out[4000:]) / rms(voice[4000:]) < 1.1  # the voice is kept
    assert remove_rumble(b"") == b""


async def test_the_next_conversation_starts_with_notes_from_earlier_ones(rabbit):
    client, fake = rabbit
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    await ws.close()
    history = client.app[server.HISTORY]
    async with asyncio.timeout(5):
        while not history.recent_summaries():
            await asyncio.sleep(0.05)
    assert history.recent_summaries()[0][1] == "The rabbit won."
    asked = fake.searched[-1]["input"]
    assert "Person: How are you?" in asked and "Rabbit: Hi" in asked and "tools" not in fake.searched[-1]
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    told = [e for e in fake.got if e["type"] == "session.update"][-1]["session"]["instructions"]
    assert "# Earlier conversations" in told and "The rabbit won." in told


async def test_no_notes_when_switched_off(rabbit):
    client, fake = rabbit
    await client.put("/api/settings", json={"memory": False}, headers=client.origin)
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    await ws.close()
    await asyncio.sleep(0.3)
    assert fake.searched == [] and client.app[server.HISTORY].recent_summaries() == []


def test_tries_where_nothing_was_heard_are_hidden(tmp_path):
    h = History(tmp_path)
    heard, noise = h.start("rabbit", "m", "v"), h.start("rabbit", "m", "v")
    h.say(heard, "you", "Hello")
    h.say(noise, "rabbit", "I didn't catch that.")
    assert [c["id"] for c in h.conversations()] == [heard]
    assert {c["id"] for c in h.conversations(heard_only=False)} == {heard, noise}
    assert h.transcript(noise) is None and h.transcript(heard) == "Person: Hello"


def test_the_notebook_is_a_plain_note_people_can_edit(tmp_path):
    book = Notebook(tmp_path / "Rabbit notebook.md")
    assert book.facts() == []
    assert book.remember("Sam follows Real Madrid, the Spanish football club.")["ok"]
    assert book.remember("  sam follows real madrid, the spanish football club. ")["ok"]  # not twice
    text = (tmp_path / "Rabbit notebook.md").read_text()
    assert text.startswith("---\ntype: note") and "one person" in text and text.count("Real Madrid") == 1
    # Someone edits it by hand in Obsidian: their words stay, and the rabbit uses their facts.
    (tmp_path / "Rabbit notebook.md").write_text(text.replace("Edit freely", "Edit freely (Sam was here)")
                                                 + "- Robin's school starts at 08:30.\n")
    book.remember("The cat is called Pip.")
    facts = book.facts()
    assert len(facts) == 3 and facts[1] == "Robin's school starts at 08:30." and facts[2].endswith("The cat is called Pip.")
    assert "Sam was here" in (tmp_path / "Rabbit notebook.md").read_text()
    assert book.forget("real madrid")["ok"] and len(book.facts()) == 2
    assert "error" in book.forget("something never said")
    assert "error" in Notebook(tmp_path / "missing" / "x.md").remember("x")


async def test_the_rabbit_can_write_in_its_notebook(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    fake = FakeOpenAI()
    upstream = web.Application()
    upstream.router.add_get("/v1", fake.handler)
    upstream.router.add_post("/v1/responses", fake.search)
    openai = TestServer(upstream)
    await openai.start_server()
    book = Notebook(tmp_path / "notebook.md")
    book.remember("Sam likes tea.")
    client = TestClient(TestServer(server.make_app(tmp_path, str(openai.make_url("/v1")), str(openai.make_url("/v1/responses")),
                                                   web_dir=built_pages(tmp_path / "out"), notebook=book)))
    await client.start_server()
    client.origin = {"Origin": f"http://127.0.0.1:{client.port}"}
    try:
        fake.note = '{"fact": "The cat is called Pip."}'
        ws = await client.ws_connect("/ws", headers=client.origin)
        await talk(ws)
        await until(ws, {"state": "done"})
        session = fake.got[0]["session"]
        assert {"remember", "forget"} <= {t["name"] for t in session["tools"]}
        assert "Sam likes tea." in session["instructions"]
        assert book.facts()[-1].endswith("The cat is called Pip.")
        told = next(e["item"]["output"] for e in fake.got if e["type"] == "conversation.item.create" and e["item"]["type"] == "function_call_output")
        assert json.loads(told)["ok"] is True
        await client.put("/api/settings", json={"notebook": False}, headers=client.origin)
        await talk(ws)
        await until(ws, {"state": "done"})
        session = [e for e in fake.got if e["type"] == "session.update"][-1]["session"]
        assert "remember" not in {t["name"] for t in session["tools"]} and "notebook" not in session["instructions"]
    finally:
        await client.close()
        await openai.close()


def test_notes_reach_back_a_month(tmp_path):
    h = History(tmp_path)
    for age_days in (40, 20, 1):
        conv = h.start("rabbit", "m", "v")
        h.say(conv, "you", "Hi")
        h.set_summary(conv, f"{age_days} days ago")
        h.db.execute("UPDATE conversations SET started = started - ? * 86400 WHERE id = ?", (age_days, conv))
    h.db.commit()
    assert [note for _, note in h.recent_summaries()] == ["20 days ago", "1 days ago"]


async def test_it_still_answers_when_speech_to_text_is_slow(rabbit, monkeypatch):
    client, fake = rabbit
    monkeypatch.setattr("turbo.brain.WORDS_WAIT", 0.2)
    fake.no_words = True
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    assert "response.create" in fake.types() and "conversation.item.create" not in fake.types()


def test_the_notebook_waits_for_a_busy_sync_lock(tmp_path):
    lock = tmp_path / "sync.lock"
    book = Notebook(tmp_path / "notebook.md", lock=lock)
    assert book.remember("The cat is called Pip.")["ok"] and not lock.exists()  # taken and given back
    lock.mkdir()  # a sync is running
    assert book._lock(wait=0.3) is None
    lock.rmdir()
    assert Notebook(tmp_path / "other.md").remember("No lock set.")["ok"]  # without TURBO_NOTEBOOK_LOCK


def test_first_lan_start_keeps_password_out_of_logs(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TURBO_LAN", "1")
    monkeypatch.setattr(server, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(server, "make_app", lambda *args, **kwargs: {server.HISTORY: None})
    monkeypatch.setattr(server.logging.Logger, "addHandler", lambda *args: None)
    monkeypatch.setattr(web, "run_app", lambda *args, **kwargs: None)
    server.main()
    password = (tmp_path / "page.password").read_text().strip()
    captured = capsys.readouterr()
    assert password and password not in captured.out + captured.err
    assert "page.password" in captured.out


def test_script_hashes_ignore_external_scripts_and_comments():
    from hashlib import sha256
    page = b'<!-- <script>comment</script> --><script SRC = "a.js"></script><script>1 & 2</script>'
    policy = server._csp(page)
    assert policy.count("sha256-") == 1
    assert base64.b64encode(sha256(b"1 & 2").digest()).decode() in policy
