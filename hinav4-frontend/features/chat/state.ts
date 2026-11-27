import type { ArtifactKind, LinkItem, ServerEvent } from "./protocol";
import { isDone } from "./protocol";

export type Part =
  | { kind: "status"; id: string; label: string; icon?: string }
  | { kind: "text"; id: string; blockId: string; text: string }
  | { kind: "tool"; id: string; callId: string; name: string; args?: Record<string, unknown>; state: "running" | "ok" | "error" | "cancelled"; summary?: string; output?: unknown; startedAt?: number; durationMs?: number }
  | { kind: "table"; id: string; title?: string; columns: string[]; rows: Array<Array<string | number | null>> }
  | { kind: "image"; id: string; url: string; alt?: string; caption?: string }
  | { kind: "links"; id: string; items: LinkItem[] }
  | { kind: "artifact"; id: string; artifactId: string; title: string; artifactKind: ArtifactKind; language?: string; content: string }
  | { kind: "error"; id: string; message: string };

export interface Message {
  id: string;
  role: "user" | "assistant";
  parts: Part[];
  done: boolean;
  interrupted?: boolean;
}

export interface MusicPlayback {
  state: "playing" | "paused";
  videoId: string;
  title: string;
  url: string;
  yt_ui: "hidden" | "show";
}

/** idle = input unlocked. streaming/stalled = locked until a frame has done:true */
export type Phase = "idle" | "streaming" | "stalled";
export type Connection = "connecting" | "open" | "closed";

export interface ChatState {
  messages: Message[];
  phase: Phase;
  connection: Connection;
  musicPlayback: MusicPlayback | null;
  /** after Stop: swallow late frames until the server's done:true */
  cancelled: boolean;
}

export type Action =
  | { type: "send"; id: string; text: string }
  | { type: "event"; event: ServerEvent; doneKey: string }
  | { type: "connection"; status: Connection }
  | { type: "stalled" }
  | { type: "stop" }
  | { type: "clear" };

export const initialState: ChatState = {
  messages: [],
  phase: "idle",
  connection: "connecting",
  musicPlayback: null,
  cancelled: false,
};

export const uid = () => Math.random().toString(36).slice(2, 10);

function isToolFailure(value: unknown): boolean {
  if (typeof value === "string") {
    const text = value.trim();
    if (/^(?:error executing tool\b|tool execution error\b|local tool error\b|(?:\d+\s+)?validation error\b)/i.test(text)) return true;
    try {
      const parsed: unknown = JSON.parse(text);
      return typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)
        && typeof (parsed as Record<string, unknown>).error === "string";
    } catch {
      return false;
    }
  }
  return typeof value === "object" && value !== null && !Array.isArray(value)
    && typeof (value as Record<string, unknown>).error === "string";
}

function applyEvent(msg: Message, ev: ServerEvent) {
  const parts = msg.parts;
  const last = parts[parts.length - 1];
  switch (ev.type) {
    case "status": {
      const p: Part = { kind: "status", id: last?.kind === "status" ? last.id : ev.id ?? uid(), label: ev.label, icon: ev.icon };
      if (last?.kind === "status") parts[parts.length - 1] = p; else parts.push(p);
      break;
    }
    case "text": {
      const blockId = ev.blockId ?? "default";
      // only extend the LAST part, so text / tool / text keeps its real order
      if (last?.kind === "text" && last.blockId === blockId) parts[parts.length - 1] = { ...last, text: last.text + ev.delta };
      else parts.push({ kind: "text", id: uid(), blockId, text: ev.delta });
      break;
    }
    case "tool_call":
      parts.push({ kind: "tool", id: uid(), callId: ev.callId, name: ev.name, args: ev.args, state: "running", startedAt: Date.now() });
      break;
    case "tool_result": {
      const i = parts.findIndex((p) => p.kind === "tool" && p.callId === ev.callId);
      const state = ev.ok === false || isToolFailure(ev.summary) || isToolFailure(ev.output) ? "error" : "ok";
      if (i >= 0) {
        const t = parts[i] as Extract<Part, { kind: "tool" }>;
        parts[i] = {
          ...t,
          state,
          summary: ev.summary ?? t.summary,
          output: ev.output ?? t.output,
          durationMs: t.startedAt === undefined ? undefined : Math.max(0, Date.now() - t.startedAt),
        };
      } else parts.push({
        kind: "tool", id: uid(), callId: ev.callId, name: ev.name ?? "tool",
        state, summary: ev.summary, output: ev.output,
      });
      break;
    }
    case "table": parts.push({ kind: "table", id: ev.id ?? uid(), title: ev.title, columns: ev.columns, rows: ev.rows }); break;
    case "image": {
      const existingIndex = parts.findIndex((part) => part.kind === "image" && part.url === ev.url);
      if (existingIndex >= 0) {
        const existing = parts[existingIndex];
        if (existing.kind === "image" && ((!existing.alt && ev.alt) || (!existing.caption && ev.caption))) {
          parts[existingIndex] = {
            ...existing,
            alt: existing.alt || ev.alt,
            caption: existing.caption || ev.caption,
          };
        }
      } else {
        parts.push({ kind: "image", id: ev.id ?? uid(), url: ev.url, alt: ev.alt, caption: ev.caption });
      }
      break;
    }
    case "links": parts.push({ kind: "links", id: ev.id ?? uid(), items: ev.items }); break;
    case "artifact": {
      const p: Part = { kind: "artifact", id: ev.artifactId, artifactId: ev.artifactId, title: ev.title, artifactKind: ev.kind, language: ev.language, content: ev.content };
      const i = parts.findIndex((x) => x.kind === "artifact" && x.artifactId === ev.artifactId);
      if (i >= 0) parts[i] = p; else parts.push(p); // same id = streamed update
      break;
    }
    case "error": parts.push({ kind: "error", id: uid(), message: ev.message }); break;
    default: break; // unknown / "done": nothing to draw (done flag is handled by the caller)
  }
}

export function reducer(state: ChatState, a: Action): ChatState {
  switch (a.type) {
    case "send":
      return {
        ...state, cancelled: false, phase: "streaming",
        messages: [
          ...state.messages,
          { id: a.id, role: "user", parts: [{ kind: "text", id: a.id, blockId: "u", text: a.text }], done: true },
          { id: a.id + "-a", role: "assistant", parts: [], done: false },
        ],
      };
    case "event": {
      if (a.event.type === "music_playback") {
        if (a.event.state === "stopped") {
          return { ...state, musicPlayback: null };
        }
        return {
          ...state,
          musicPlayback: {
            state: a.event.state,
            videoId: a.event.videoId,
            title: a.event.title,
            url: a.event.url,
            yt_ui: a.event.yt_ui,
          },
        };
      }

      const finished = isDone(a.event, a.doneKey);
      if (state.cancelled) return finished ? { ...state, cancelled: false } : state;
      const msgs = [...state.messages];
      let last = msgs[msgs.length - 1];
      if (!last || last.role !== "assistant" || last.done) {
        last = { id: uid(), role: "assistant", parts: [], done: false };
        msgs.push(last);
      }
      const msg: Message = { ...last, parts: [...last.parts] };
      msgs[msgs.length - 1] = msg;
      applyEvent(msg, a.event);
      if (finished) msg.done = true;
      return { ...state, messages: msgs, phase: finished ? "idle" : "streaming" };
    }
    case "stalled":
      return state.phase === "streaming" ? { ...state, phase: "stalled" } : state;
    case "stop":
    case "connection": {
      const lost = a.type === "connection" && a.status === "closed";
      if (a.type === "connection" && !lost) return { ...state, connection: a.status };
      const msgs = [...state.messages];
      const last = msgs[msgs.length - 1];
      if (state.phase !== "idle" && last?.role === "assistant" && !last.done) {
        const now = Date.now();
        const parts: Part[] = last.parts.map((part) => part.kind === "tool" && part.state === "running"
          ? {
            ...part,
            state: lost ? "error" : "cancelled",
            summary: lost ? "Connection lost before the tool finished." : "Cancelled",
            durationMs: part.startedAt === undefined ? undefined : Math.max(0, now - part.startedAt),
          }
          : part);
        if (lost) parts.push({ kind: "error", id: uid(), message: "Connection lost before the model sent done:true." });
        msgs[msgs.length - 1] = { ...last, parts, done: true, interrupted: true };
      }
      return {
        ...state, messages: msgs, phase: "idle",
        connection: lost ? "closed" : state.connection,
        cancelled: a.type === "stop" ? true : state.cancelled,
      };
    }
    case "clear":
      return { ...initialState, connection: state.connection, musicPlayback: state.musicPlayback };
  }
}
