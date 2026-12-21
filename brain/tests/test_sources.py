"""Connected sources: MCP servers whose tools the rabbit can use. Against a real tiny MCP server."""

import asyncio
import json
import sys
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from turbo import server
from turbo.settings import clean
from turbo.sources import Sources, tool_name
from test_turbo import FakeOpenAI, built_pages, talk, until

HOUSE = str(Path(__file__).with_name("house_mcp.py"))


def config(folder, servers):
    path = folder / "mcp.json"
    path.write_text(json.dumps({"mcpServers": servers}))
    return path


async def connected(sources):
    async with asyncio.timeout(20):
        while any(s.state == "starting" for s in sources.sources.values()):
            await asyncio.sleep(0.05)


async def test_a_source_connects_and_is_off_until_switched_on(tmp_path):
    sources = Sources(config(tmp_path, {
        "house": {"command": sys.executable, "args": [HOUSE]},
        "broken": {"command": "/no/such/program"}}))
    await sources.start()
    try:
        await connected(sources)
        status = sources.status()
        assert status["servers"]["house"]["state"] == "connected"
        assert {t["name"] for t in status["servers"]["house"]["tools"]} == {"find_note", "delete_everything"}
        assert status["servers"]["broken"]["state"] == "failed" and status["servers"]["broken"]["error"]
        assert sources.tools(clean({})) == []  # new servers start switched off
        on = clean({"mcp": {"house": {"on": True, "tools_off": ["delete_everything"]}}})
        tools = sources.tools(on)
        assert [t["name"] for t in tools] == ["house__find_note"] and tools[0]["parameters"]["type"] == "object"
        assert sources.names(on) == ["house"]
        found = json.loads(await sources.call(on, "house__find_note", '{"query": "boiler"}'))
        assert found == {"result": "Note about boiler: the boiler is in the attic."}
        refused = json.loads(await sources.call(on, "house__delete_everything", "{}"))
        assert "switched off" in refused["error"]
    finally:
        await sources.stop()


def test_a_wrong_file_is_reported_not_fatal(tmp_path):
    (tmp_path / "mcp.json").write_text("{not json")
    sources = Sources(tmp_path / "mcp.json")
    assert sources.read() == {} and "could not be read" in sources.problem
    assert Sources(tmp_path / "missing.json").read() == {}
    assert tool_name("my notes", "find.it") == "my_notes__find_it"


@pytest.fixture
async def rabbit_with_house(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    fake = FakeOpenAI()
    upstream = web.Application()
    upstream.router.add_get("/v1", fake.handler)
    upstream.router.add_post("/v1/responses", fake.search)
    openai = TestServer(upstream)
    await openai.start_server()
    sources = Sources(config(tmp_path, {"house": {"command": sys.executable, "args": [HOUSE]}}))
    client = TestClient(TestServer(server.make_app(tmp_path, str(openai.make_url("/v1")), str(openai.make_url("/v1/responses")),
                                                   web_dir=built_pages(tmp_path / "out"), sources=sources)))
    await client.start_server()
    client.origin = {"Origin": f"http://127.0.0.1:{client.port}"}
    await connected(sources)
    yield client, fake
    await client.close()
    await openai.close()


async def test_the_rabbit_uses_a_switched_on_source(rabbit_with_house):
    client, fake = rabbit_with_house
    status = await (await client.get("/api/sources")).json()
    assert status["servers"]["house"]["state"] == "connected"
    await client.put("/api/settings", json={"memory": False, "mcp": {"house": {"on": True}}}, headers=client.origin)
    fake.note, fake.note_tool = '{"query": "boiler"}', "house__find_note"
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    seen = await until(ws, {"state": "done"})
    session = fake.got[0]["session"]
    assert "house__find_note" in {t["name"] for t in session["tools"]} and "Connected sources" in session["instructions"]
    told = next(e["item"]["output"] for e in fake.got
                if e["type"] == "conversation.item.create" and e["item"]["type"] == "function_call_output")
    assert "attic" in json.loads(told)["result"]
    assert {"type": "state", "state": "searching"} in seen


async def test_switched_off_sources_are_invisible_and_reload_reconnects(rabbit_with_house):
    client, fake = rabbit_with_house
    ws = await client.ws_connect("/ws", headers=client.origin)
    await talk(ws)
    await until(ws, {"state": "done"})
    session = fake.got[0]["session"]
    assert not any("__" in t["name"] for t in session["tools"]) and "Connected sources" not in session["instructions"]
    status = await (await client.post("/api/sources/reload", headers=client.origin)).json()
    assert status["servers"]["house"]["state"] == "connected"
    assert (await client.post("/api/sources/reload")).status == 403  # other websites can't trigger it
