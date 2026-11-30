import type { ArtifactKind, LinkItem, MusicPlayerState, MusicTrack, ServerEvent } from "./protocol";
import { isDone } from "./protocol";

export type Part =
  | { kind: "status"; id: string; label: string; icon?: string }
  | { kind: "text"; id: string; blockId: string; text: string }
  | { kind: "question"; id: string; questionId: string; prompt: string; options: string[]; questionKind: "clarification" | "approval"; allowFreeText?: boolean; answered?: string }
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
  attachments?: string[];
  requestText?: string;
  done: boolean;
  interrupted?: boolean;
}

export interface MusicPlayback {
  state: Exclude<MusicPlayerState, "stopped" | "ended">;
  commandId: number;
  videoId: string;
  title: string;
  url: string;
  artist?: string;
  tracks: MusicTrack[];
  queueIndex: number;
  currentTime: number;
  duration: number | null;
  errorMessage?: string;
  ytErrorCode?: number;
  updatedAt?: number;
  yt_ui: "hidden" | "show";
}

/** idle = input unlocked. streaming/stalled = locked until a frame has done:true */
export type Phase = "idle" | "streaming" | "stalled" | "awaiting_input";
export type Connection = "connecting" | "open" | "closed";

export interface ChatState {
  messages: Message[];
  phase: Phase;
  connection: Connection;
  agentCount: number | null;
  musicPlayback: MusicPlayback | null;
  musicRecommendations: MusicTrack[];
  musicRecommendationsHasMore: boolean;
  musicRecommendationsPending: boolean;
  musicSearchQuery: string;
  musicSearchResults: MusicTrack[];
  musicSearchHasMore: boolean;
  musicSearchPending: boolean;
  musicSearchError: string | null;
  musicControlPending: boolean;
  musicControlError: string | null;
  /** after Stop: swallow late frames until the server's done:true */
  cancelled: boolean;
}

export type Action =
  | { type: "send"; id: string; text: string; requestText?: string; attachments?: string[] }
  | { type: "event"; event: ServerEvent; doneKey: string }
  | { type: "question_answered"; questionId: string; answer: string }
  | { type: "music_control_pending" }
  | { type: "music_control_timeout" }
  | { type: "music_search_pending"; query: string; append?: boolean }
  | { type: "music_recommendations_pending" }
  | { type: "connection"; status: Connection }
  | { type: "agent_status"; count: number | null }
  | { type: "restore"; messages: Message[] }
  | { type: "stalled" }
  | { type: "stop" }
  | { type: "clear" };

export const initialState: ChatState = {
  messages: [],
  phase: "idle",
  connection: "connecting",
  agentCount: null,
  musicPlayback: null,
  musicRecommendations: [],
  musicRecommendationsHasMore: true,
  musicRecommendationsPending: false,
  musicSearchQuery: "",
  musicSearchResults: [],
  musicSearchHasMore: false,
  musicSearchPending: false,
  musicSearchError: null,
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

function mergeUniqueTracks(existing: MusicTrack[], incoming: MusicTrack[]): MusicTrack[] {
  const seen = new Set(existing.map((t) => t.videoId));
  const merged = [...existing];
  for (const track of incoming) {
    if (!seen.has(track.videoId)) {
      seen.add(track.videoId);
      merged.push(track);
    }
  }
  return merged;
}

function applyEvent(msg: Message, ev: ServerEvent) {
  const parts = msg.parts;
  const last = parts[parts.length - 1];
  switch (ev.type) {
    case "status": {
      const previous = parts.find((part) => part.kind === "status");
      const next: Part[] = parts.filter((part) => part.kind !== "status");
      next.push({ kind: "status", id: previous?.id ?? ev.id ?? uid(), label: ev.label, icon: ev.icon });
      msg.parts = next;
      break;
    }
    case "text": {
      const blockId = ev.blockId ?? "default";
      if (last?.kind === "text" && last.blockId === blockId) parts[parts.length - 1] = { ...last, text: last.text + ev.delta };
      else parts.push({ kind: "text", id: uid(), blockId, text: ev.delta });
      break;
    }
    case "question": {
      const prior = parts.find((part) => part.kind === "question" && part.questionId === ev.questionId);
      if (prior?.kind === "question") break;
      parts.push({
        kind: "question", id: ev.questionId, questionId: ev.questionId, prompt: ev.prompt,
        options: ev.options, questionKind: ev.kind, allowFreeText: ev.allowFreeText,
      });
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
      if (i >= 0) parts[i] = p; else parts.push(p);
      break;
    }
    case "error": parts.push({ kind: "error", id: uid(), message: ev.message }); break;
    default: break;
  }
}

export function reducer(state: ChatState, a: Action): ChatState {
  switch (a.type) {
    case "send":
      return {
        ...state, cancelled: false, phase: "streaming",
        messages: [
          ...state.messages,
          { id: a.id, role: "user", parts: [{ kind: "text", id: a.id, blockId: "u", text: a.text }], requestText: a.requestText, attachments: a.attachments, done: true },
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

      if (a.event.type === "music_search_result") {
        const nextTracks = validMusicTracks(a.event.tracks);
        const isAppend = Boolean(a.event.append) && a.event.query === state.musicSearchQuery;
        const mergedResults = isAppend
          ? mergeUniqueTracks(state.musicSearchResults, nextTracks)
          : nextTracks;
        return {
          ...state,
          musicSearchQuery: a.event.query,
          musicSearchResults: mergedResults,
          musicSearchHasMore: a.event.hasMore ?? false,
          musicSearchPending: false,
          musicSearchError: a.event.error ?? null,
          musicRecommendations: a.event.recommendations === undefined
            ? state.musicRecommendations
            : validMusicTracks(a.event.recommendations),
          musicRecommendationsHasMore: a.event.recommendations === undefined
            ? state.musicRecommendationsHasMore
            : true,
        };
      }

      if (a.event.type === "music_recommendations_result") {
        const nextTracks = validMusicTracks(a.event.tracks);
        const isAppend = a.event.append !== false;
        const merged = isAppend
          ? mergeUniqueTracks(state.musicRecommendations, nextTracks)
          : nextTracks;
        return {
          ...state,
          musicRecommendations: merged,
          musicRecommendationsHasMore: a.event.hasMore ?? false,
          musicRecommendationsPending: false,
        };
      }

      const musicPlayback = state.musicPlayback;
      if (a.event.type === "music_playback") {
        if (state.musicPlayback?.updatedAt && a.event.updatedAt && a.event.updatedAt < state.musicPlayback.updatedAt) return state;
        if (a.event.state === "stopped") {
          return {
            ...state,
            musicPlayback: null,
            musicRecommendations: a.event.recommendations === undefined ? state.musicRecommendations : validMusicTracks(a.event.recommendations),
            musicRecommendationsHasMore: a.event.recommendations === undefined ? state.musicRecommendationsHasMore : true,
            musicControlPending: false,
            musicControlError: null,
          };
        }
        return {
          ...state,
          musicControlPending: false,
          musicControlError: null,
          musicRecommendations: a.event.recommendations === undefined ? state.musicRecommendations : validMusicTracks(a.event.recommendations),
          musicRecommendationsHasMore: a.event.recommendations === undefined ? state.musicRecommendationsHasMore : true,
          musicPlayback: {
            state: a.event.state === "ended" ? "paused" : a.event.state,
            commandId: a.event.commandId ?? state.musicPlayback?.commandId ?? 0,
            videoId: a.event.videoId,
            title: a.event.title,
            url: a.event.url,
            artist: a.event.artist,
            tracks: a.event.tracks ?? state.musicPlayback?.tracks ?? [],
            queueIndex: a.event.queueIndex ?? state.musicPlayback?.queueIndex ?? 0,
            currentTime: a.event.positionSec ?? a.event.currentTime ?? state.musicPlayback?.currentTime ?? 0,
            duration: a.event.durationSec ?? a.event.duration ?? state.musicPlayback?.duration ?? null,
            errorMessage: a.event.errorMessage,
            ytErrorCode: a.event.ytErrorCode,
            updatedAt: a.event.updatedAt ?? state.musicPlayback?.updatedAt,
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
      if (finished) {
        msg.parts = msg.parts.filter((part) => part.kind !== "status");
        msg.done = true;
      }
      return {
        ...state,
        messages: msgs,
        musicPlayback,
        musicControlPending: musicPlayback === state.musicPlayback ? state.musicControlPending : false,
        musicControlError: musicPlayback === state.musicPlayback ? state.musicControlError : null,
        phase: finished ? "idle" : a.event.type === "question" ? "awaiting_input" : "streaming",
      };
    }
    case "question_answered": {
      const messages = state.messages.map((message) => ({
        ...message,
        parts: message.parts.map((part) => part.kind === "question" && part.questionId === a.questionId
          ? { ...part, answered: a.answer }
          : part),
      }));
      return { ...state, messages, phase: state.phase === "awaiting_input" ? "streaming" : state.phase };
    }
    case "stalled":
      return state.phase === "streaming" ? { ...state, phase: "stalled" } : state;
    case "music_control_pending":
      return { ...state, musicControlPending: true, musicControlError: null };
    case "music_control_timeout":
      return { ...state, musicControlPending: false, musicControlError: "" };
    case "music_search_pending":
      return {
        ...state,
        musicSearchQuery: a.query,
        musicSearchResults: a.append ? state.musicSearchResults : state.musicSearchResults,
        musicSearchPending: true,
        musicSearchError: null,
      };
    case "music_recommendations_pending":
      return { ...state, musicRecommendationsPending: true };
    case "agent_status":
      return { ...state, agentCount: a.count };
    case "restore":
      return {
        ...state,
        messages: a.messages.map((message) => ({
          ...message,
          done: true,
          parts: message.parts.filter((part) => part.kind !== "status"),
        })),
        phase: "idle",
        cancelled: false,
      };
    case "stop":
    case "connection": {
      const lost = a.type === "connection" && a.status === "closed";
      if (a.type === "connection" && !lost) {
        return { ...state, connection: a.status, agentCount: a.status === "connecting" ? null : state.agentCount };
      }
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
        agentCount: lost ? null : state.agentCount,
        musicControlPending: lost || a.type === "stop" ? false : state.musicControlPending,
        musicSearchPending: lost || a.type === "stop" ? false : state.musicSearchPending,
        musicRecommendationsPending: lost || a.type === "stop" ? false : state.musicRecommendationsPending,
        musicControlError: lost ? "The music player connection was interrupted." : state.musicControlError,
        cancelled: a.type === "stop" ? true : state.cancelled,
      };
    }
    case "clear":
      return {
        ...initialState,
        connection: state.connection,
        agentCount: state.agentCount,
        musicPlayback: state.musicPlayback,
        musicRecommendations: state.musicRecommendations,
        musicRecommendationsHasMore: state.musicRecommendationsHasMore,
      };
  }
}
