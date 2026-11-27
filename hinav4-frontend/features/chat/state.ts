import type { ArtifactKind, LinkItem, MusicTrack, ServerEvent } from "./protocol";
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
  artist?: string;
  tracks: MusicTrack[];
  queueIndex: number;
  currentTime: number;
  duration: number | null;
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
  musicRecommendations: MusicTrack[];
  musicControlPending: boolean;
  musicControlError: string | null;
  /** after Stop: swallow late frames until the server's done:true */
  cancelled: boolean;
}

export type Action =
  | { type: "send"; id: string; text: string }
  | { type: "event"; event: ServerEvent; doneKey: string }
  | { type: "music_control_pending" }
  | { type: "music_control_timeout" }
  | { type: "connection"; status: Connection }
  | { type: "stalled" }
  | { type: "stop" }
  | { type: "clear" };

export const initialState: ChatState = {
  messages: [],
  phase: "idle",
  connection: "connecting",
  musicPlayback: null,
  musicRecommendations: [],
  musicControlPending: false,
  musicControlError: null,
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

function musicQueue(value: unknown): MusicTrack[] | undefined {
  let parsed = value;
  for (let attempt = 0; attempt < 2 && typeof parsed === "string"; attempt++) {
    try {
      parsed = JSON.parse(parsed);
    } catch {
      return undefined;
    }
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return undefined;
  const payload = parsed as Record<string, unknown>;
  if (payload.hina_music_queue !== true || !Array.isArray(payload.tracks)) return undefined;

  const tracks = payload.tracks.flatMap((item): MusicTrack[] => {
    if (typeof item !== "object" || item === null || Array.isArray(item)) return [];
    const track = item as Record<string, unknown>;
    if (
      typeof track.videoId !== "string"
      || !/^[A-Za-z0-9_-]{11}$/.test(track.videoId)
      || typeof track.title !== "string"
      || !track.title.trim()
      || typeof track.url !== "string"
      || !track.url.startsWith("https://www.youtube.com/watch?v=")
    ) return [];
    return [{
      videoId: track.videoId,
      title: track.title.trim(),
      url: track.url,
      ...(typeof track.artist === "string" && track.artist.trim() ? { artist: track.artist.trim() } : {}),
      ...(typeof track.duration === "number" && Number.isFinite(track.duration) && track.duration > 0 ? { duration: track.duration } : {}),
    }];
  });
  return tracks.length ? tracks : undefined;
}

function validMusicTracks(value: unknown): MusicTrack[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item): MusicTrack[] => {
    if (typeof item !== "object" || item === null || Array.isArray(item)) return [];
    const track = item as Record<string, unknown>;
    if (
      typeof track.videoId !== "string"
      || !/^[A-Za-z0-9_-]{11}$/.test(track.videoId)
      || typeof track.title !== "string"
      || !track.title.trim()
      || typeof track.url !== "string"
      || !track.url.startsWith("https://www.youtube.com/watch?v=")
    ) return [];
    return [{
      videoId: track.videoId,
      title: track.title.trim(),
      url: track.url,
      ...(typeof track.artist === "string" && track.artist.trim() ? { artist: track.artist.trim() } : {}),
      ...(typeof track.duration === "number" && Number.isFinite(track.duration) && track.duration > 0 ? { duration: track.duration } : {}),
    }];
  });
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
      if (a.event.type === "music_control_result") {
        return {
          ...state,
          musicControlPending: false,
          musicControlError: a.event.ok ? null : a.event.error ?? "Music control failed.",
        };
      }

      let event = a.event;
      let musicPlayback = state.musicPlayback;
      if (a.event.type === "tool_result" && a.event.ok !== false) {
        const tracks = musicQueue(a.event.output) ?? musicQueue(a.event.summary);
        if (tracks) {
          const current = tracks[0];
          musicPlayback = {
            state: "playing",
            videoId: current.videoId,
            title: current.title,
            url: current.url,
            artist: current.artist,
            tracks,
            queueIndex: 0,
            currentTime: 0,
            duration: current.duration ?? null,
            yt_ui: "hidden",
          };
          event = {
            ...a.event,
            summary: `Playing ${current.title} · ${tracks.length - 1} related tracks cached`,
            output: undefined,
          };
        }
      }

      if (a.event.type === "music_playback") {
        if (a.event.state === "stopped") {
          return {
            ...state,
            musicPlayback: null,
            musicRecommendations: a.event.recommendations === undefined ? state.musicRecommendations : validMusicTracks(a.event.recommendations),
            musicControlPending: false,
            musicControlError: null,
          };
        }
        return {
          ...state,
          musicControlPending: false,
          musicControlError: null,
          musicRecommendations: a.event.recommendations === undefined ? state.musicRecommendations : validMusicTracks(a.event.recommendations),
          musicPlayback: {
            state: a.event.state,
            videoId: a.event.videoId,
            title: a.event.title,
            url: a.event.url,
            artist: a.event.artist,
            tracks: a.event.tracks ?? state.musicPlayback?.tracks ?? [],
            queueIndex: a.event.queueIndex ?? state.musicPlayback?.queueIndex ?? 0,
            currentTime: a.event.currentTime ?? state.musicPlayback?.currentTime ?? 0,
            duration: a.event.duration ?? state.musicPlayback?.duration ?? null,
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
      applyEvent(msg, event);
      if (finished) msg.done = true;
      return {
        ...state,
        messages: msgs,
        musicPlayback,
        musicControlPending: musicPlayback === state.musicPlayback ? state.musicControlPending : false,
        musicControlError: musicPlayback === state.musicPlayback ? state.musicControlError : null,
        phase: finished ? "idle" : "streaming",
      };
    }
    case "stalled":
      return state.phase === "streaming" ? { ...state, phase: "stalled" } : state;
    case "music_control_pending":
      return { ...state, musicControlPending: true, musicControlError: null };
    case "music_control_timeout":
      return { ...state, musicControlPending: false, musicControlError: "The music player did not respond. Try that control again." };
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
        musicControlPending: lost || a.type === "stop" ? false : state.musicControlPending,
        musicControlError: lost ? "The music player connection was interrupted." : state.musicControlError,
        cancelled: a.type === "stop" ? true : state.cancelled,
      };
    }
    case "clear":
      return {
        ...initialState,
        connection: state.connection,
        musicPlayback: state.musicPlayback,
        musicRecommendations: state.musicRecommendations,
      };
  }
}
