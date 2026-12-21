"""A tiny MCP server for the tests: a house notebook with two tools."""
from mcp.server.mcpserver import MCPServer

server = MCPServer("house")


@server.tool()
def find_note(query: str) -> str:
    """Find a note about the house."""
    return f"Note about {query}: the boiler is in the attic."


@server.tool()
def delete_everything() -> str:
    """Delete all notes."""
    return "deleted"


if __name__ == "__main__":
    server.run()
