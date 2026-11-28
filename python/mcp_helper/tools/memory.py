"""MCP tools for searching conversation history and saving durable notes."""

import json
import sys
from pathlib import Path

PYTHON_DIR = Path(__file__).resolve().parents[2]
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

from mcp_helper.core.history import save_memory, search_history, search_memories

mcp = MCPServer("Hina Memory")


@mcp.tool()
def search_past_chats(query: str, limit: int = 5) -> str:
    """Find older user conversations using exact keywords and fuzzy matching."""
    return json.dumps(search_history(query, limit), ensure_ascii=False)


@mcp.tool()
def search_saved_memories(query: str, limit: int = 5) -> str:
    """Find short facts saved for future conversations."""
    return json.dumps(search_memories(query, limit), ensure_ascii=False)


@mcp.tool()
def save_memory_note(content: str, tags: str = "") -> str:
    """Save a useful, non-sensitive preference or fact the user asked Hina to remember."""
    memory_id = save_memory(content, tags)
    return json.dumps({"saved": True, "id": memory_id}, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()
