import type { ClientMessage, ServerEvent } from "../protocol";
import type { ModelConfig } from "../model.config";
import type { Connection } from "../state";
import { expandUnified } from "./unify";

export interface ChatSocket { send: (m: ClientMessage) => boolean; reconnect: () => boolean; close: () => void }

/** A frame may be one JSON object, an array of objects, or NDJSON. Objects without `type` are unified frames. */
export function parseFrame(raw: string, plainTextFallback: boolean, doneKey = "done"): ServerEvent[] {
  const tryJson = (s: string): unknown => { try { return JSON.parse(s); } catch { return undefined; } };
  const whole = tryJson(raw);
  const items: unknown[] = whole !== undefined
    ? (Array.isArray(whole) ? whole : [whole])
    : raw.split("\n").filter(Boolean).map((l) => tryJson(l) ?? l);

  const out: ServerEvent[] = [];
  for (const it of items) {
    if (typeof it === "object" && it !== null) {
      if (typeof (it as { type?: unknown }).type === "string") out.push(it as ServerEvent);
      else out.push(...expandUnified(it as Record<string, unknown>, doneKey));
    } else if (plainTextFallback && typeof it === "string") out.push({ type: "text", delta: it });
  }
  return out;
}

export function createChatSocket(
  url: string,
  h: { onStatus: (s: Connection) => void; onEvent: (e: ServerEvent) => void },
  getProtocol: () => ModelConfig["protocol"],
): ChatSocket {
  let ws: WebSocket | null = null;
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stableTimer: ReturnType<typeof setTimeout> | undefined;
  let attempts = 0;
  let retryImmediately = false;

  const connect = () => {
    if (stopped) return;
    h.onStatus("connecting");
    try {
      const current = new WebSocket(url);
      ws = current;
      current.onopen = () => {
        clearTimeout(timer);
        clearTimeout(stableTimer);
        // Keep exponential backoff through short-lived opens. Reset only after
        // a stable connection so a flapping gateway cannot reconnect every 2s.
        stableTimer = setTimeout(() => { attempts = 0; }, 10_000);
        h.onStatus("open");
      };
      current.onmessage = (m) => {
        const p = getProtocol();
        for (const e of parseFrame(String(m.data), p.plainTextFallback, p.doneKey)) h.onEvent(e);
      };
      current.onclose = () => {
        if (ws !== current) return;
        clearTimeout(stableTimer);
        h.onStatus("closed");
        if (!stopped) {
          const base = Math.max(500, getProtocol().reconnectMs);
          const delay = retryImmediately ? 0 : Math.min(12_000, base * (2 ** Math.min(attempts, 4)));
          retryImmediately = false;
          attempts += 1;
          timer = setTimeout(connect, delay);
        }
      };
      current.onerror = () => {
        if (current.readyState < WebSocket.CLOSING) current.close();
      };
    } catch {
      h.onStatus("closed");
      if (!stopped) {
        const base = Math.max(500, getProtocol().reconnectMs);
        const delay = Math.min(12_000, base * (2 ** Math.min(attempts, 4)));
        attempts += 1;
        timer = setTimeout(connect, delay);
      }
    }
  };
  connect();

  return {
    send: (msg) => {
      if (!ws || ws.readyState !== WebSocket.OPEN) return false;
      try {
        ws.send(JSON.stringify(msg));
        return true;
      } catch {
        return false;
      }
    },
    reconnect: () => {
      if (stopped) return false;
      clearTimeout(timer);
      attempts = 0;
      if (ws && ws.readyState < WebSocket.CLOSING) {
        retryImmediately = true;
        ws.close();
      } else {
        retryImmediately = false;
        connect();
      }
      return true;
    },
    close: () => { stopped = true; clearTimeout(timer); clearTimeout(stableTimer); ws?.close(); },
  };
}
