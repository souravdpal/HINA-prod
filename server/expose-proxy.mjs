import crypto from "node:crypto";
import http from "node:http";

const env = process.env;
const PROXY_PORT = readPort("HINA_PROXY_PORT", 8080);
const WEB_PORT = readPort("HINA_WEB_PORT", 3000);
const GATEWAY_PORT = readPort("HINA_GATEWAY_PORT", 8787);
const SHARE_TOKEN = env.HINA_SHARE_TOKEN ?? "";
const COOKIE_NAME = "hina_access";
const COOKIE_MAX_AGE = 7 * 24 * 60 * 60;
const HOP_BY_HOP_HEADERS = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "proxy-connection",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
]);
const connections = new Set();

if (!SHARE_TOKEN) {
  throw new Error("HINA_SHARE_TOKEN must be set before starting the Hina access proxy.");
}

function readPort(name, fallback) {
  const value = Number(env[name] ?? fallback);
  if (!Number.isInteger(value) || value < 1 || value > 65_535) {
    throw new Error(`${name} must be a port number between 1 and 65535.`);
  }
  return value;
}

function matchesToken(value) {
  if (typeof value !== "string" || value.length !== SHARE_TOKEN.length) return false;
  const supplied = crypto.createHash("sha256").update(value).digest();
  const expected = crypto.createHash("sha256").update(SHARE_TOKEN).digest();
  return crypto.timingSafeEqual(supplied, expected);
}

function cookieValue(req) {
  for (const item of String(req.headers.cookie ?? "").split(";")) {
    const separator = item.indexOf("=");
    if (separator < 0 || item.slice(0, separator).trim() !== COOKIE_NAME) continue;
    return item.slice(separator + 1).trim();
  }
  return "";
}

function hasAccessCookie(req) {
  return matchesToken(cookieValue(req));
}

function accessCookie() {
  return `${COOKIE_NAME}=${SHARE_TOKEN}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${COOKIE_MAX_AGE}`;
}

function cleanPath(url) {
  url.searchParams.delete("key");
  return `${url.pathname}${url.search}`;
}

function sendText(res, status, message) {
  const body = `${message}\n`;
  res.writeHead(status, {
    "content-type": "text/plain; charset=utf-8",
    "content-length": Buffer.byteLength(body),
    "cache-control": "no-store",
    "referrer-policy": "no-referrer",
    "x-content-type-options": "nosniff",
  });
  res.end(body);
}

function authorizeHttp(req, res) {
  let url;
  try {
    url = new URL(req.url ?? "/", "http://localhost");
  } catch {
    sendText(res, 400, "Invalid request URL.");
    return null;
  }

  if (hasAccessCookie(req)) {
    if (url.searchParams.has("key")) {
      res.writeHead(303, {
        location: cleanPath(url),
        "cache-control": "no-store",
        "referrer-policy": "no-referrer",
      });
      res.end();
      return null;
    }
    return url;
  }

  const key = url.searchParams.get("key");
  if (["GET", "HEAD"].includes(req.method) && matchesToken(key)) {
    res.writeHead(303, {
      location: cleanPath(url),
      "set-cookie": accessCookie(),
      "cache-control": "no-store",
      "referrer-policy": "no-referrer",
    });
    res.end();
    return null;
  }

  sendText(res, 401, "This Hina link is private. Open it using the private access link.");
  return null;
}

function stripAccessCookie(headers) {
  if (typeof headers.cookie !== "string") return;
  const cookies = headers.cookie
    .split(";")
    .map((item) => item.trim())
    .filter((item) => {
      const separator = item.indexOf("=");
      return item && (separator < 0 || item.slice(0, separator).trim() !== COOKIE_NAME);
    });
  if (cookies.length) headers.cookie = cookies.join("; ");
  else delete headers.cookie;
}

function forwardHeaders(req, port, upgrade = false) {
  const headers = { ...req.headers };
  const connectionTokens = String(headers.connection ?? "")
    .split(",")
    .map((value) => value.trim().toLowerCase())
    .filter(Boolean);

  for (const name of HOP_BY_HOP_HEADERS) delete headers[name];
  for (const name of connectionTokens) delete headers[name];
  stripAccessCookie(headers);

  headers.host = req.headers.host ?? `127.0.0.1:${port}`;
  headers["x-forwarded-host"] = req.headers.host ?? headers.host;
  headers["x-forwarded-proto"] = "https";
  headers["x-forwarded-for"] = req.socket.remoteAddress ?? "";
  delete headers.forwarded;

  if (upgrade) {
    headers.connection = "Upgrade";
    headers.upgrade = "websocket";
  }
  return headers;
}

function withoutHopByHop(headers) {
  const result = { ...headers };
  const connectionTokens = String(result.connection ?? "")
    .split(",")
    .map((value) => value.trim().toLowerCase())
    .filter(Boolean);
  for (const name of HOP_BY_HOP_HEADERS) delete result[name];
  for (const name of connectionTokens) delete result[name];
  return result;
}

function proxyHttpRequest(req, res, url) {
  const upstream = http.request({
    hostname: "127.0.0.1",
    port: WEB_PORT,
    method: req.method,
    path: `${url.pathname}${url.search}`,
    headers: forwardHeaders(req, WEB_PORT),
  });

  upstream.on("response", (response) => {
    res.writeHead(response.statusCode ?? 502, withoutHopByHop(response.headers));
    response.pipe(res);
  });
  upstream.on("error", (error) => {
    console.error(`[proxy] frontend request failed: ${error.message}`);
    if (!res.headersSent) sendText(res, 502, "The Hina app is temporarily unavailable.");
    else res.destroy(error);
  });
  req.on("aborted", () => upstream.destroy());
  res.on("close", () => {
    if (!res.writableEnded) upstream.destroy();
  });
  req.pipe(upstream);
}

function writeSocketResponse(socket, status, headers = {}, body = "") {
  const responseBody = Buffer.from(body);
  const responseHeaders = {
    connection: "close",
    "content-length": responseBody.length,
    "content-type": "text/plain; charset=utf-8",
    "cache-control": "no-store",
    "referrer-policy": "no-referrer",
    "x-content-type-options": "nosniff",
    ...headers,
  };
  const statusText = http.STATUS_CODES[status] ?? "Error";
  const lines = [`HTTP/1.1 ${status} ${statusText}`];
  for (const [name, value] of Object.entries(responseHeaders)) {
    for (const item of Array.isArray(value) ? value : [value]) {
      lines.push(`${name}: ${item}`);
    }
  }
  socket.end(`${lines.join("\r\n")}\r\n\r\n${responseBody.toString()}`);
}

function proxyUpgrade(req, socket, head) {
  if (!hasAccessCookie(req)) {
    writeSocketResponse(socket, 401, {}, "This Hina link is private.");
    return;
  }

  let url;
  try {
    url = new URL(req.url ?? "/", "http://localhost");
  } catch {
    writeSocketResponse(socket, 400, {}, "Invalid request URL.");
    return;
  }

  const isGateway = url.pathname === "/ws";
  const port = isGateway ? GATEWAY_PORT : WEB_PORT;
  url.searchParams.delete("key");
  const search = url.searchParams.toString();
  const path = isGateway ? `/${search ? `?${search}` : ""}` : `${url.pathname}${search ? `?${search}` : ""}`;
  const upstream = http.request({
    hostname: "127.0.0.1",
    port,
    method: "GET",
    path,
    headers: forwardHeaders(req, port, true),
  });

  connections.add(socket);
  socket.on("close", () => connections.delete(socket));
  socket.on("error", () => upstream.destroy());

  upstream.on("upgrade", (response, upstreamSocket, upstreamHead) => {
    const statusText = response.statusMessage ?? http.STATUS_CODES[response.statusCode ?? 101] ?? "Switching Protocols";
    const lines = [`HTTP/1.1 ${response.statusCode ?? 101} ${statusText}`];
    for (const [name, value] of Object.entries(response.headers)) {
      for (const item of Array.isArray(value) ? value : [value]) {
        lines.push(`${name}: ${item}`);
      }
    }
    socket.write(`${lines.join("\r\n")}\r\n\r\n`);
    if (head.length) upstreamSocket.write(head);
    if (upstreamHead.length) socket.write(upstreamHead);

    upstreamSocket.on("error", () => socket.destroy());
    upstreamSocket.on("close", () => socket.destroy());
    socket.pipe(upstreamSocket);
    upstreamSocket.pipe(socket);
  });

  upstream.on("response", (response) => {
    const statusText = response.statusMessage ?? http.STATUS_CODES[response.statusCode ?? 502] ?? "Error";
    const lines = [`HTTP/1.1 ${response.statusCode ?? 502} ${statusText}`];
    for (const [name, value] of Object.entries(response.headers)) {
      for (const item of Array.isArray(value) ? value : [value]) {
        lines.push(`${name}: ${item}`);
      }
    }
    socket.write(`${lines.join("\r\n")}\r\n\r\n`);
    response.pipe(socket);
  });
  upstream.on("error", (error) => {
    console.error(`[proxy] WebSocket upgrade failed: ${error.message}`);
    if (!socket.destroyed) writeSocketResponse(socket, 502, {}, "The Hina gateway is temporarily unavailable.");
  });
  socket.on("close", () => upstream.destroy());
  upstream.end();
}

const server = http.createServer((req, res) => {
  const url = authorizeHttp(req, res);
  if (url) proxyHttpRequest(req, res, url);
});

server.on("upgrade", proxyUpgrade);
server.on("connection", (socket) => {
  connections.add(socket);
  socket.on("close", () => connections.delete(socket));
});
server.on("clientError", (_error, socket) => {
  if (socket.writable) writeSocketResponse(socket, 400, {}, "Bad request.");
});
server.on("error", (error) => {
  console.error(`[proxy] server failed: ${error.message}`);
  process.exit(1);
});

function shutdown(signal) {
  console.log(`[proxy] stopping (${signal})`);
  server.close(() => process.exit(0));
  for (const socket of connections) socket.destroy();
  setTimeout(() => process.exit(1), 2000).unref();
}

process.on("SIGTERM", () => shutdown("SIGTERM"));
process.on("SIGINT", () => shutdown("SIGINT"));

server.listen(PROXY_PORT, "127.0.0.1", () => {
  console.log(`[proxy] listening on http://127.0.0.1:${PROXY_PORT}`);
});
