import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer

BASE_DIR = Path(__file__).resolve().parent.parent  # /home/sourav/hina_v4/python
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from subhelper.hina_ui import get_bridge, register_ui_tools

mcp = MCPServer("hina-ui")
register_ui_tools(mcp, bridge=get_bridge(), name="ui_send")


if __name__ == "__main__":
    mcp.run()