// Gateway between the browser chat UI and your Python agent.
//
//   browser  --ws://localhost:8787/        (role: ui)
//   python   --ws://localhost:8787/agent   (role: agent, any number: host process + MCP subprocess)
//
// ui -> agents : user_message / cancel   (broadcast to every agent)
// agents -> ui : every frame, untouched   (broadcast to every UI tab)
//
// It also keeps the UI from ever staying locked:
//   * no agent connected when the user sends  -> error frame with done:true
//   * last agent disconnects mid-turn         -> error frame with done:true
//   * duplicate bare {"done":true} after done -> swallowed
//
// Local startup: run `npm run dev` in hinav4-frontend; its launcher starts this gateway.
// Manual startup: run `node server/gateway.mjs` from the repository root.
// Env:  PORT=8787  HOST=127.0.0.1  AGENT_TOKEN=secret (agent must connect with ?token=secret)
import http from "node:http";
import { createRequire } from "node:module";

const require = createRequire(new URL("../hinav4-frontend/package.json", import.meta.url));
const { WebSocketServer } = require("ws");

const PORT = Number(process.env.HINA_GATEWAY_PORT ?? process.env.PORT ?? 8787);
const HOST = process.env.HINA_GATEWAY_HOST ?? process.env.HOST ?? "127.0.0.1"; // keep loopback unless you set AGENT_TOKEN
const TOKEN = process.env.AGENT_TOKEN ?? "";
const MAX_UI_BYTES = 100_000;

const ui = new Set();
const agents = new Set();
let turnOpen = false;

const server = http.createServer((req, res) => {
  if (req.url === "/health") {
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify({ ui: ui.size, agents: agents.size, turnOpen }));
    return;
  }
  res.writeHead(404).end();
});
const wss = new WebSocketServer({ server, maxPayload: 16 * 1024 * 1024 });

const OPEN = 1;
const send = (ws, data) => { if (ws.readyState === OPEN) ws.send(typeof data === "string" ? data : JSON.stringify(data)); };
const broadcast = (set, data) => { for (const ws of set) send(ws, data); };
const broadcastAgentStatus = () => broadcast(ui, { type: "gateway_status", agentCount: agents.size });

const frames = (raw) => {
  try { const j = JSON.parse(raw); return Array.isArray(j) ? j : [j]; } catch { return []; }
};
const hasDone = (list) => list.some((f) => f && f.done === true);
const isBareDone = (list) =>
  list.length > 0 &&
  list.every((f) => f && f.done === true && Object.keys(f).every((k) => k === "done" || (k === "type" && f.type === "done")));

const endTurnWithError = (message) => {
  turnOpen = false;
  broadcast(ui, { type: "error", message, done: true });
};

wss.on("connection", (ws, req) => {
  const url = new URL(req.url ?? "/", "http://localhost");
  const isAgent = url.pathname === "/agent";

  if (isAgent && TOKEN && url.searchParams.get("token") !== TOKEN) {
    ws.close(4401, "bad token");
    return;
  }

  ws.isAlive = true;
  ws.on("pong", () => { ws.isAlive = true; });
  ws.on("error", () => {});

  if (isAgent) {
    agents.add(ws);
    console.log(`[agent+] ${agents.size} connected`);
    broadcastAgentStatus();

    ws.on("message", (data) => {
      const raw = data.toString();
      const list = frames(raw);
      if (!turnOpen && isBareDone(list)) return; // duplicate done: nothing to tell the UI
      if (hasDone(list)) turnOpen = false;
      broadcast(ui, raw);
    });

    ws.on("close", () => {
      agents.delete(ws);
      console.log(`[agent-] ${agents.size} connected`);
      broadcastAgentStatus();
      if (agents.size === 0 && turnOpen) endTurnWithError("The model disconnected before it finished.");
    });
    return;
  }

  ui.add(ws);
  console.log(`[ui+] ${ui.size} connected`);
  send(ws, { type: "gateway_status", agentCount: agents.size });

  ws.on("message", (data) => {
    const raw = data.toString();
    if (raw.length > MAX_UI_BYTES) return;
    let msg;
    try { msg = JSON.parse(raw); } catch { return; }

    if (msg?.type === "user_message") {
      if (agents.size === 0) {
        send(ws, { type: "error", message: "No model is connected to the gateway. Start your Python agent.", done: true });
        return;
      }
      turnOpen = true;
    } else if (msg?.type !== "cancel") {
      return; // ignore anything else from browsers
    }
    broadcast(agents, raw);
  });

  ws.on("close", () => { ui.delete(ws); console.log(`[ui-] ${ui.size} connected`); });
});

setInterval(() => {
  for (const ws of wss.clients) {
    if (ws.isAlive === false) { ws.terminate(); continue; }
    ws.isAlive = false;
    ws.ping();
  }
}, 25_000).unref();

server.listen(PORT, HOST, () => console.log(`gateway on ws://${HOST}:${PORT}  (ui: /   agent: /agent)`));
