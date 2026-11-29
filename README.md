# Hina v4

Hina is a local AI workspace with a Next.js web app, a Node.js WebSocket
gateway, and a Python model host. The model host routes requests to configured
AI providers and starts MCP tools when needed.

## Quick start

From the repository root:

```bash
./hina.sh start
```

The first start creates `python/hinav4`, installs Python packages from
[`requirements.txt`](./requirements.txt), and installs locked frontend packages
with `npm ci`. Later starts reuse those installs unless the dependency manifests
change. It then starts the web app, gateway, and Python model host and prints the
web URL. To stop the processes started by the script:

```bash
./hina.sh stop
```

Install Node.js/npm and Python 3 with venv support on the system before using the
launcher. Optional npm-based MCP servers are downloaded by `npx` when those
servers are first used.

## Configuration

- Configure at least one supported provider credential in the environment or
  in a local `.env` file. The model host checks the repository root and
  `python/mcp_helper/` for environment files. Never commit credentials.
- MCP server configuration lives in
  [`python/mcp_helper/mcp_servers.json`](./python/mcp_helper/mcp_servers.json).
  Some entries use absolute paths; update them if the checkout moves.
- The local launcher connects the model host to its local gateway by default.
  For a custom gateway, export `HINA_UI_WS` before starting and configure the
  browser WebSocket URL to match.
- The gateway binds to loopback by default. Do not expose it to an untrusted
  network; it does not provide user authentication.

## Runtime and local data

- Web app: `hinav4-frontend/` (Next.js; normally port `3000`).
- WebSocket gateway: `server/gateway.mjs` (normally port `8787`).
- Python model host: `python/mcp_helper/model_host.py`.
- Conversation history and model state: `python/mcp_helper/data/`.
- Generated files and research caches: `python/outputs/` and
  `python/search_data/`.

Runtime databases, temporary state, generated outputs, caches, virtual
environments, and build products are excluded by the root `.gitignore`. Keep
anything important from those local folders backed up separately.

## Documentation

- [Architecture and file map](./hina_struct.md)
- [Practical feature checklist](./Hina_v4_practical_feature_checklist.md)
- [Frontend documentation](./hinav4-frontend/README.md)
- [Python model runtime](./python/mcp_helper/README.md)

## Build

```bash
cd hinav4-frontend
npm run build
```
