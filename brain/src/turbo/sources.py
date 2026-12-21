"""Connected sources: MCP servers whose tools the rabbit can use (a vault, notes, a memory service, ...).

Servers are defined in ~/.config/nabaztag-turbo/mcp.json, in the format Claude Desktop uses:

    {"mcpServers": {
        "notes": {"command": "npx", "args": ["-y", "some-mcp-server"], "env": {"TOKEN": "..."}},
        "wiki": {"url": "https://example.com/mcp", "headers": {"Authorization": "Bearer ..."}}}}

The file, not the web page, says what runs: a server can be a program on this computer, and the page must never
be able to start programs. The Settings page only switches servers and their tools on and off. New servers start
switched off. Everything a tool returns goes to the AI provider and can be read aloud, so each switch is a choice.
"""

import asyncio
import json
import logging
import re
from pathlib import Path

log = logging.getLogger("turbo.sources")

MAX_TOOLS = 24  # in total, so the model's instructions stay small and quick
CALL_SECONDS = 20
RESULT_CHARS = 3000


def tool_name(server, tool):
    """A function name every provider accepts: letters, digits, _ and -, at most 64."""
    clean = lambda x: re.sub(r"[^A-Za-z0-9_-]", "_", x)
    return f"{clean(server)}__{clean(tool)}"[:64]


class Source:
    def __init__(self, name, spec):
        self.name, self.spec = name, spec
        self.state, self.error, self.tools = "starting", "", []
        self.session = None
        self.stop = asyncio.Event()
        self.task = None

    def transport(self):
        if self.spec.get("url"):
            import httpx2
            from mcp.client.streamable_http import streamable_http_client
            client = httpx2.AsyncClient(headers={str(k): str(v) for k, v in (self.spec.get("headers") or {}).items()},
                                        timeout=30)
            return streamable_http_client(str(self.spec["url"]), http_client=client)
        from mcp import StdioServerParameters
        from mcp.client.stdio import stdio_client
        import os
        params = StdioServerParameters(command=str(self.spec["command"]), args=[str(a) for a in self.spec.get("args") or []],
                                       env={**os.environ, **{str(k): str(v) for k, v in (self.spec.get("env") or {}).items()}})
        return stdio_client(params, errlog=open(os.devnull, "w"))

    async def run(self):
        from mcp import ClientSession
        try:
            async with self.transport() as streams:
                read, write = streams[0], streams[1]
                async with ClientSession(read, write) as session:
                    await asyncio.wait_for(session.initialize(), 30)
                    listed = await asyncio.wait_for(session.list_tools(), 30)
                    self.tools = [{"name": t.name, "description": (t.description or "")[:500],
                                   "schema": t.input_schema or {"type": "object", "properties": {}}}
                                  for t in listed.tools]
                    self.session, self.state, self.error = session, "connected", ""
                    log.info("source %s connected, %d tools", self.name, len(self.tools))
                    await self.stop.wait()
        except asyncio.CancelledError:
            raise
        except BaseException as e:  # noqa: BLE001  one broken source must not take the brain down
            if isinstance(e, BaseExceptionGroup) and e.exceptions:
                e = e.exceptions[0]
            self.state, self.error = "failed", f"{type(e).__name__}: {e}"[:300]
            log.warning("source %s failed: %s", self.name, self.error)
        finally:
            self.session = None
            if self.state == "connected":
                self.state = "stopped"

    async def call(self, tool, args):
        if not self.session:
            return {"error": f"{self.name} is not connected."}
        try:
            result = await asyncio.wait_for(self.session.call_tool(tool, args), CALL_SECONDS)
        except asyncio.TimeoutError:
            return {"error": f"{self.name} took too long."}
        except Exception as e:  # noqa: BLE001
            log.warning("source %s, tool %s failed: %s", self.name, tool, type(e).__name__)
            return {"error": f"{self.name} could not do that."}
        parts = [getattr(c, "text", None) or f"[{getattr(c, 'type', 'content')}]" for c in getattr(result, "content", []) or []]
        text = "\n".join(parts).strip()[:RESULT_CHARS]
        return {"error": text or "failed"} if getattr(result, "is_error", False) else {"result": text or "(nothing)"}


class Sources:
    def __init__(self, path):
        self.path = Path(path)
        self.sources = {}
        self.problem = ""

    def read(self):
        """The servers in mcp.json, or {} with a note in self.problem when the file is wrong."""
        self.problem = ""
        if not self.path.exists():
            return {}
        try:
            servers = json.loads(self.path.read_text()).get("mcpServers") or {}
            if not isinstance(servers, dict):
                raise ValueError("mcpServers must be an object")
        except (ValueError, AttributeError) as e:
            self.problem = f"{self.path.name} could not be read: {e}"
            log.warning(self.problem)
            return {}
        good = {}
        for name, spec in list(servers.items())[:20]:
            if isinstance(spec, dict) and (spec.get("command") or spec.get("url")) and re.fullmatch(r"[\w.-]{1,40}", str(name)):
                good[str(name)] = spec
            else:
                self.problem = f"{name}: needs a 'command' or a 'url', and a short name"
        return good

    async def start(self):
        for name, spec in self.read().items():
            source = Source(name, spec)
            source.task = asyncio.create_task(source.run())
            self.sources[name] = source

    async def stop(self):
        for source in self.sources.values():
            source.stop.set()
        tasks = [s.task for s in self.sources.values() if s.task]
        if tasks:
            done, pending = await asyncio.wait(tasks, timeout=5)
            for task in pending:
                task.cancel()
        self.sources = {}

    async def reload(self):
        await self.stop()
        await self.start()
        for _ in range(100):  # give them a moment to connect, so the page shows the result
            if all(s.state != "starting" for s in self.sources.values()):
                break
            await asyncio.sleep(0.1)

    def status(self):
        return {"file": str(self.path), "problem": self.problem, "servers": {
            name: {"state": s.state, "error": s.error, "kind": "url" if s.spec.get("url") else "command",
                   "tools": [{"name": t["name"], "description": t["description"]} for t in s.tools]}
            for name, s in self.sources.items()}}

    def _chosen(self, settings):
        """(function name, source, tool) for each tool that is switched on, up to MAX_TOOLS."""
        out = []
        for name, source in self.sources.items():
            choice = (settings.get("mcp") or {}).get(name) or {}
            if not choice.get("on") or source.state != "connected":
                continue
            for tool in source.tools:
                if tool["name"] not in (choice.get("tools_off") or []):
                    out.append((tool_name(name, tool["name"]), source, tool))
        return out[:MAX_TOOLS]

    def tools(self, settings):
        """Function definitions, in the format Brain uses for its own tools."""
        return [{"type": "function", "name": fn, "parameters": tool["schema"],
                 "description": f"From {source.name}: {tool['description']}"[:1000]}
                for fn, source, tool in self._chosen(settings)]

    def names(self, settings):
        return sorted({source.name for _, source, _ in self._chosen(settings)})

    def has(self, settings, fn):
        return any(f == fn for f, _, _ in self._chosen(settings))

    async def call(self, settings, fn, arguments):
        """Run one tool. Returns JSON text for the model."""
        for f, source, tool in self._chosen(settings):
            if f == fn:
                try:
                    args = json.loads(arguments or "{}") if isinstance(arguments, str) else (arguments or {})
                except ValueError:
                    return json.dumps({"error": "unreadable arguments"})
                log.info("used %s: %s (%s)", source.name, tool["name"], ", ".join(sorted(args)) if isinstance(args, dict) else "")
                return json.dumps(await source.call(tool["name"], args if isinstance(args, dict) else {}))
        return json.dumps({"error": "that source is switched off"})
