import type { ClientMessage, ServerEvent } from "../protocol";
import type { ModelConfig } from "../model.config";
import type { Connection } from "../state";
import { expandUnified } from "./unify";

export interface ChatSocket { send: (m: ClientMessage) => boolean; close: () => void }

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

  const connect = () => {
    h.onStatus("connecting");
    ws = new WebSocket(url);
    ws.onopen = () => h.onStatus("open");
    ws.onmessage = (m) => {
      const p = getProtocol();
      for (const e of parseFrame(String(m.data), p.plainTextFallback, p.doneKey)) h.onEvent(e);
    };
    ws.onclose = () => {
      h.onStatus("closed");
      if (!stopped) timer = setTimeout(connect, getProtocol().reconnectMs);
    };
    ws.onerror = () => ws?.close();
  };
  connect();

  return {
    send: (msg) => {
      if (!ws || ws.readyState !== WebSocket.OPEN) return false;
      ws.send(JSON.stringify(msg));
      return true;
    },
    close: () => { stopped = true; clearTimeout(timer); ws?.close(); },
  };
}
