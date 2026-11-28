# Hina model runtime

The launcher remains `model_host.py` for compatibility. The implementation and shared services are in `core/`:

- `core/model_host.py` coordinates turns and provider calls.
- `core/config.py` loads environment and MCP settings.
- `core/file_requests.py` detects file and research requests.
- `core/skills.py` reads only the skills needed by selected MCP servers.
- `core/history.py` stores chats in `data/conversation_history.sqlite3` and retrieves relevant history with SQLite FTS5 plus fuzzy ranking.
- `tools/file_tools.py` handles PDFs, ZIP archives, downloads, and live HTML artifacts; `tools/memory.py` exposes history search and saved memory MCP tools.

Each MCP entry in `mcp_servers.json` may set `skillPath` to a Markdown file under `skills/`. The runtime loads skills only for servers relevant to the request and includes those instructions before tool planning. Keep skills concise and focused on that server.

The runtime adds the last two conversations plus a small number of relevant older matches to model context. The full local history stays in SQLite and can be searched through the `memory` MCP server.

PDFs can be uploaded from the chat composer (2 MB limit), read with `read_pdf`, or generated with `create_pdf`. Other text or base64 files can be created with `create_file` and bundled with `create_zip`. HTML pages use `create_html_artifact`; the app opens a responsive preview inside a sandboxed iframe and also saves a downloadable `.html` file.

PDF extraction and generation use `pypdf` and `reportlab` from `requirements-ai.txt`.
