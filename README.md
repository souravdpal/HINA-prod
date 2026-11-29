# Hina v4

Hina is a local AI workspace made up of a Next.js web app, a Node.js
WebSocket gateway, and a Python model host. The model host connects AI
providers and Model Context Protocol (MCP) tools to the chat UI.

## Quick start

Run the launcher without arguments to see the available commands:

```bash
./hina.sh
```

Check prerequisites and start the full local stack:

```bash
./hina.sh doctor
./hina.sh start
```

Open [http://localhost:3000](http://localhost:3000). Stop the app, gateway,
and model host with:

```bash
./hina.sh stop
```

The first start creates the `python/hinav4` virtual environment, installs
Python dependencies from [`requirements.txt`](./requirements.txt), and runs
`npm ci` for the frontend. The launcher reuses these installs until the
dependency manifests change. Node.js/npm and Python 3 with venv support must be
installed on the system first.

## Launcher commands

| Command | Description |
| --- | --- |
| `./hina.sh` or `./hina.sh help` | Show all available commands. |
| `./hina.sh start` | Install missing dependencies and start Hina locally. |
| `./hina.sh start-agent` | Start only the Python model host when the gateway is already running. |
| `./hina.sh stop` | Stop services managed by the launcher. |
| `./hina.sh restart` | Restart Hina in its current local or exposed mode. |
| `./hina.sh status` | Show app, model host, gateway, proxy, and tunnel status. |
| `./hina.sh logs <service>` | Follow app, gateway, proxy, or tunnel logs. |
| `./hina.sh doctor` | Check required tools and local configuration. |
| `./hina.sh install-tunnel [provider]` | Install cloudflared or ngrok. |
| `./hina.sh auth-ngrok <authtoken>` | Configure ngrok authentication. |
| `./hina.sh expose [provider]` | Start Hina behind a private tunnel link. |
| `./hina.sh link` | Print the active private tunnel link again. |
| `./hina.sh unexpose` | Stop the tunnel and return to local mode. |

Exposing Hina makes the local app and its connected tools reachable through
the private link. Share it only with people you trust, and run
`./hina.sh unexpose` when it is no longer needed.

## Components and ports

| Component | Location | Default |
| --- | --- | --- |
| Web app | [`hinav4-frontend/`](./hinav4-frontend/) | `http://localhost:3000` |
| WebSocket gateway | [`server/gateway.mjs`](./server/gateway.mjs) | `127.0.0.1:8787` |
| Private tunnel proxy | [`server/expose-proxy.mjs`](./server/expose-proxy.mjs) | `127.0.0.1:8080` |
| Python model host | [`python/mcp_helper/model_host.py`](./python/mcp_helper/model_host.py) | Connects to the local gateway |
| MCP configuration | [`python/mcp_helper/mcp_servers.json`](./python/mcp_helper/mcp_servers.json) | Local configuration |

The web and gateway ports can be changed with `HINA_WEB_PORT` and
`HINA_GATEWAY_PORT`. The proxy uses `HINA_PROXY_PORT` or defaults to 8080. For
automatic tunnels, the launcher selects a nearby free port if 8080 is occupied.
For a named tunnel, set `HINA_PROXY_PORT` to the port configured in its route.
The gateway binds to loopback by default. Do not expose it directly to an
untrusted network; use the launcher's `expose` command instead.

## Configuration

- Add at least one AI provider key to a local `.env` file or the environment.
  The model host reads configuration from the repository root and
  `python/mcp_helper/`. Never commit credentials.
- Configure MCP servers in
  [`python/mcp_helper/mcp_servers.json`](./python/mcp_helper/mcp_servers.json).
  Some entries contain local paths; update them if the repository is moved.
- The model host connects to the local gateway by default. For a custom
  connection, configure `HINA_UI_WS` and `NEXT_PUBLIC_CHAT_WS_URL` consistently.
- Optional npm-based MCP servers are downloaded by `npx` when first used.

## Local data

Conversation history and model state are stored under
`python/mcp_helper/data/`. Generated files and research caches use
`python/outputs/` and `python/search_data/`. Runtime databases, temporary
state, logs, caches, virtual environments, and build products are excluded by
the root `.gitignore`; back up anything important from those locations
separately.

## Documentation and development

- [Architecture and repository map](./hina_struct.md)
- [Practical feature checklist](./Hina_v4_practical_feature_checklist.md)
- [Frontend documentation](./hinav4-frontend/README.md)
- [Python model runtime](./python/mcp_helper/README.md)

To build the frontend:

```bash
cd hinav4-frontend
npm run build
```
