// Gateway between the browser chat UI and your Python agent.
//
//   browser  --ws://localhost:8787/        (role: ui)
//   python   --ws://localhost:8787/agent   (role: agent, any number: host process + MCP subprocess)
//
// ui -> agents : user_message / cancel   (forwarded to every agent, raw and untouched)
// agents -> ui : every frame, untouched  (broadcast to every UI tab by default)
//
// Behaviour kept from the original gateway (same protocol, same frames, same /health keys):
//   * no agent connected when the user sends  -> error frame with done:true
//   * last agent disconnects mid-turn         -> error frame with done:true
//   * duplicate bare {"done":true} after done -> swallowed
//   * AGENT_TOKEN protects /agent (?token=...), now also via "Authorization: Bearer ..."
//
// What is new (everything optional or safe-by-default):
//   * Origin check: unrelated websites cannot open the gateway and drive your agent.
//     Localhost and same-host browser origins are accepted; non-browser clients (no Origin) are too.
//   * Turn routing (HINA_GATEWAY_ROUTING=turn): replies go only to the tab that asked, matched by the
//     message "id" (then "sessionId"). Frames that match nothing are still broadcast, so nothing is lost.
//   * Per-connection rate limit, UI connection cap, slow-client protection, optional turn timeout.
//   * Graceful shutdown on SIGTERM/SIGINT, richer /health.
//
// Local startup: run `npm run dev` in hinav4-frontend; its launcher starts this gateway.
// Manual startup: run `node server/gateway.mjs` from the repository root.
//
// Env (all optional):
//   HINA_GATEWAY_PORT / PORT = 8787          HINA_GATEWAY_HOST / HOST = 127.0.0.1
//   AGENT_TOKEN = secret                      agent must connect with ?token=secret
//   HINA_GATEWAY_ROUTING = broadcast|turn     default broadcast (identical to the old behaviour)
//   HINA_GATEWAY_ALLOWED_ORIGINS = https://a.example,https://b.example   extra browser origins
//   HINA_GATEWAY_ALLOW_ANY_ORIGIN = 1         disable the origin check (not recommended)
//   HINA_GATEWAY_MAX_UI = 50                  max simultaneous browser connections
//   HINA_GATEWAY_RATE_PER_MIN = 60            user_message limit per browser connection (0 = off)
//   HINA_GATEWAY_TURN_TIMEOUT_MS = 0          end a turn after this much silence (0 = off)
//   HINA_GATEWAY_CANCEL_ON_CLOSE = 0          send cancel to agents when the asking tab closes (1 = on)
import http from "node:http";
import crypto from "node:crypto";
import { createRequire } from "node:module";

const require = createRequire(new URL("../hinav4-frontend/package.json", import.meta.url));
const { WebSocketServer } = require("ws");

const env = process.env;
const PORT = Number(env.HINA_GATEWAY_PORT ?? env.PORT ?? 8787);
const HOST = env.HINA_GATEWAY_HOST ?? env.HOST ?? "127.0.0.1"; // keep loopback unless you set AGENT_TOKEN
const TOKEN = env.AGENT_TOKEN ?? "";
const ROUTING = String(env.HINA_GATEWAY_ROUTING ?? "broadcast").toLowerCase() === "turn" ? "turn" : "broadcast";
const MAX_UI_BYTES = 100_000;
const MAX_UI_CLIENTS = Number(env.HINA_GATEWAY_MAX_UI ?? 50);
const RATE_PER_MIN = Number(env.HINA_GATEWAY_RATE_PER_MIN ?? 60);
const TURN_TIMEOUT_MS = Number(env.HINA_GATEWAY_TURN_TIMEOUT_MS ?? 0);
const CANCEL_ON_CLOSE = env.HINA_GATEWAY_CANCEL_ON_CLOSE === "1";
const ANY_ORIGIN = env.HINA_GATEWAY_ALLOW_ANY_ORIGIN === "1";
const EXTRA_ORIGINS = String(env.HINA_GATEWAY_ALLOWED_ORIGINS ?? "")
  .split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
const MAX_BUFFERED_BYTES = 8 * 1024 * 1024;
const STARTED_AT = Date.now();

const LOCAL_ORIGIN = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/i;
function sameGatewayHost(origin, req) {
  if (!origin || !req.headers.host) return false;
  try {
    const originUrl = new URL(origin);
    const gatewayUrl = new URL(`http://${req.headers.host}`);
    return ["http:", "https:"].includes(originUrl.protocol) &&
      originUrl.hostname.toLowerCase() === gatewayUrl.hostname.toLowerCase();
  } catch {
    return false;
  }
}

const uiOriginOk = (origin, req) =>
  ANY_ORIGIN ||
  !origin ||
  LOCAL_ORIGIN.test(origin) ||
  EXTRA_ORIGINS.includes(String(origin).toLowerCase()) ||
  sameGatewayHost(origin, req);
const agentOriginOk = (origin) => ANY_ORIGIN || !origin || LOCAL_ORIGIN.test(origin);

const digest = (s) => crypto.createHash("sha256").update(String(s)).digest();
const sameSecret = (a, b) => crypto.timingSafeEqual(digest(a), digest(b));

const ui = new Set();
const agents = new Set();
const turns = new Map();     // turn key -> { ws, sid, started, last }
const sessions = new Map();  // sessionId -> ui ws (latest tab that used it)
let anonSeq = 0;
const turnOpen = () => turns.size > 0;

const server = http.createServer((req, res) => {
  if (req.url === "/health") {
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify({
      ui: ui.size,
      agents: agents.size,
      turnOpen: turnOpen(),
      turns: turns.size,
      routing: ROUTING,
      uptimeSeconds: Math.round((Date.now() - STARTED_AT) / 1000),
    }));
    return;
  }
  res.writeHead(404).end();
});

const wss = new WebSocketServer({
  server,
  maxPayload: 16 * 1024 * 1024,
  verifyClient: ({ origin, req }, done) => {
    const pathname = new URL(req.url ?? "/", "http://localhost").pathname;
    const isAgent = pathname === "/agent";
    if (isAgent ? !agentOriginOk(origin) : !uiOriginOk(origin, req)) {
      console.warn(`[blocked] ${isAgent ? "agent" : "ui"} connection from origin ${origin}`);
      return done(false, 403, "Origin not allowed");
    }
    if (!isAgent && ui.size >= MAX_UI_CLIENTS) return done(false, 503, "Too many connections");
    return done(true);
  },
});

const OPEN = 1;
function send(ws, data) {
  if (ws.readyState !== OPEN) return;
  if (ws.bufferedAmount > MAX_BUFFERED_BYTES) { ws.terminate(); return; } // stuck or very slow client
  ws.send(typeof data === "string" ? data : JSON.stringify(data));
}
const broadcast = (set, data) => { for (const ws of set) send(ws, data); };
const broadcastAgentStatus = () => broadcast(ui, { type: "gateway_status", agentCount: agents.size });

const frames = (raw) => {
  try { const j = JSON.parse(raw); return Array.isArray(j) ? j : [j]; } catch { return []; }
};
const hasDone = (list) => list.some((f) => f && f.done === true);
const isBareDone = (list) =>
  list.length > 0 &&
  list.every((f) => f && f.done === true && Object.keys(f).every((k) => k === "done" || (k === "type" && f.type === "done")));

// ---- turn routing -------------------------------------------------------
const ID_FIELDS = ["id", "turnId", "replyTo", "requestId"];
const keyOf = (v) => (typeof v === "string" || typeof v === "number" ? String(v) : "");

function frameTurnKey(f) {
  if (!f || typeof f !== "object") return "";
  for (const name of ID_FIELDS) {
    const k = keyOf(f[name]);
    if (k && turns.has(k)) return k;
  }
  return "";
}

function ownerOf(f) {
  const key = frameTurnKey(f);
  if (key) return turns.get(key).ws;
  const sid = keyOf(f?.sessionId);
  if (sid && sessions.has(sid)) return sessions.get(sid);
  return null;
}

// One UI socket if every frame in the message belongs to the same tab, otherwise null (= broadcast).
function routeTarget(list) {
  if (ROUTING !== "turn" || list.length === 0) return null;
  let target = null;
  for (const f of list) {
    const owner = ownerOf(f);
    if (!owner || owner.readyState !== OPEN) return null;
    if (target && target !== owner) return null;
    target = owner;
  }
  return target;
}

function touchTurns(list, target) {
  const now = Date.now();
  if (ROUTING !== "turn") { for (const t of turns.values()) t.last = now; return; }
  let touched = false;
  for (const f of list) {
    const key = frameTurnKey(f);
    if (key) { turns.get(key).last = now; touched = true; }
  }
  if (!touched) for (const t of turns.values()) if (!target || t.ws === target) t.last = now;
}

function finishTurns(list, target) {
  if (!hasDone(list)) return;
  if (ROUTING !== "turn") { turns.clear(); return; } // old behaviour: one global flag
  let closed = false;
  for (const f of list) {
    if (f && f.done === true) {
      const key = frameTurnKey(f);
      if (key && turns.delete(key)) closed = true;
    }
  }
  if (closed) return;
  for (const [key, t] of turns) { // done without a matching id: close that tab's oldest turn
    if (!target || t.ws === target) { turns.delete(key); return; }
  }
}

function endTurnsWithError(message, only) {
  const owners = new Set();
  for (const [key, t] of turns) {
    if (!only || t.ws === only) { owners.add(t.ws); turns.delete(key); }
  }
  if (ROUTING === "turn") for (const ws of owners) send(ws, { type: "error", message, done: true });
  else broadcast(ui, { type: "error", message, done: true });
}

function dropUi(ws) {
  ui.delete(ws);
  for (const [sid, owner] of sessions) if (owner === ws) sessions.delete(sid);
  const mine = [...turns].filter(([, t]) => t.ws === ws);
  for (const [key, t] of mine) {
    turns.delete(key);
    if (CANCEL_ON_CLOSE) broadcast(agents, { type: "cancel", id: key, sessionId: t.sid || undefined });
  }
}

// ---- connections --------------------------------------------------------
wss.on("connection", (ws, req) => {
  const url = new URL(req.url ?? "/", "http://localhost");
  const isAgent = url.pathname === "/agent";

  if (isAgent && TOKEN) {
    const bearer = /^Bearer\s+(.+)$/i.exec(String(req.headers.authorization ?? ""))?.[1] ?? "";
    const given = url.searchParams.get("token") ?? bearer;
    if (!given || !sameSecret(given, TOKEN)) {
      ws.close(4401, "bad token");
      return;
    }
  }

  ws.isAlive = true;
  ws.on("pong", () => { ws.isAlive = true; });
  ws.on("error", (error) => console.warn(`[ws error] ${error.message}`));

  if (isAgent) {
    agents.add(ws);
    console.log(`[agent+] ${agents.size} connected`);
    broadcastAgentStatus();

    ws.on("message", (data) => {
      const raw = data.toString();
      const list = frames(raw);
      if (!turnOpen() && isBareDone(list)) return; // duplicate done: nothing to tell the UI
      const target = routeTarget(list);
      touchTurns(list, target);
      if (target) send(target, raw);
      else broadcast(ui, raw);
      finishTurns(list, target);
    });

    ws.on("close", () => {
      agents.delete(ws);
      console.log(`[agent-] ${agents.size} connected`);
      broadcastAgentStatus();
      if (agents.size === 0 && turnOpen()) endTurnsWithError("The model disconnected before it finished.");
    });
    return;
  }

  ui.add(ws);
  console.log(`[ui+] ${ui.size} connected`);
  send(ws, { type: "gateway_status", agentCount: agents.size });

  let windowStart = Date.now();
  let windowCount = 0;

  ws.on("message", (data) => {
    const raw = data.toString();
    if (Buffer.byteLength(raw, "utf8") > MAX_UI_BYTES) {
      send(ws, { type: "error", message: "Message is too large.", done: true });
      return;
    }
    let msg;
    try { msg = JSON.parse(raw); } catch { return; }

    if (msg?.type === "user_message") {
      if (RATE_PER_MIN > 0) {
        const now = Date.now();
        if (now - windowStart > 60_000) { windowStart = now; windowCount = 0; }
        if (++windowCount > RATE_PER_MIN) {
          send(ws, { type: "error", message: "Too many messages. Wait a moment and try again.", done: true });
          return;
        }
      }
      if (agents.size === 0) {
        send(ws, { type: "error", message: "No model is connected to the gateway. Start your Python agent.", done: true });
        return;
      }
      const key = keyOf(msg.id) || `anon-${++anonSeq}`;
      const sid = keyOf(msg.sessionId);
      turns.set(key, { ws, sid, started: Date.now(), last: Date.now() });
      if (sid) sessions.set(sid, ws);
    } else if (msg?.type === "question_answer") {
      const key = keyOf(msg.turnId);
      const active = turns.get(key);
      if (!active || active.ws !== ws || !keyOf(msg.questionId)) return;
      const answer = typeof msg.answer === "string" ? msg.answer.trim().slice(0, 2000) : "";
      if (!answer) return;
      active.last = Date.now();
      broadcast(agents, JSON.stringify({
        type: "question_answer",
        turnId: key,
        questionId: keyOf(msg.questionId).slice(0, 80),
        answer,
      }));
      return;
    } else if (msg?.type !== "cancel") {
      return; // ignore anything else from browsers
    }
    broadcast(agents, raw);
  });

  ws.on("close", (code, reason) => {
    dropUi(ws);
    const detail = reason?.length ? ` · ${reason.toString().slice(0, 120)}` : "";
    console.log(`[ui-] ${ui.size} connected · close ${code}${detail}`);
  });
});

// ---- housekeeping -------------------------------------------------------
const heartbeat = setInterval(() => {
  for (const ws of wss.clients) {
    if (ws.readyState !== OPEN) continue;
    if (ws.isAlive === false) { ws.terminate(); continue; }
    ws.isAlive = false;
    ws.ping();
  }
  if (TURN_TIMEOUT_MS > 0) {
    const now = Date.now();
    for (const [key, t] of [...turns]) {
      if (now - t.last > TURN_TIMEOUT_MS) {
        turns.delete(key);
        send(t.ws, { type: "error", message: "The model took too long to respond.", done: true });
        broadcast(agents, { type: "cancel", id: key, sessionId: t.sid || undefined });
      }
    }
  }
}, 25_000);
heartbeat.unref();

function shutdown(signal) {
  console.log(`gateway stopping (${signal})`);
  clearInterval(heartbeat);
  for (const ws of wss.clients) ws.close(1001, "gateway stopping");
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 2000).unref();
}
process.on("SIGTERM", () => shutdown("SIGTERM"));
process.on("SIGINT", () => shutdown("SIGINT"));

server.listen(PORT, HOST, () => {
  console.log(`gateway on ws://${HOST}:${PORT}  (ui: /   agent: /agent)`);
  if (!["127.0.0.1", "localhost", "::1"].includes(HOST) && !TOKEN) {
    console.warn("WARNING: gateway is listening beyond loopback without AGENT_TOKEN. Set AGENT_TOKEN or use 127.0.0.1.");
  }
});
