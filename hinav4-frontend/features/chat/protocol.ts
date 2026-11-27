/**
 * WIRE PROTOCOL  (server -> browser)
 * ---------------------------------------------------------------
 * Every WebSocket frame is one JSON object (or an array / NDJSON of them).
 * Each frame has a `type`. ANY frame may also carry `done: true`.
 *
 *   done: true   -> the whole turn is finished. UI unlocks the input.
 *   anything else -> just more stream. UI stays locked ("running").
 *
 * That is the only rule that ends a turn. Tool calls, pauses, long gaps
 * between frames: all of it is "still running" until done:true arrives.
 * The key name is configurable: model.config.ts -> protocol.doneKey
 */
export type ArtifactKind = "html" | "code" | "markdown";
export interface LinkItem { url: string; title?: string; description?: string }
export interface MusicTrack { videoId: string; title: string; url: string; artist?: string; duration?: number }

type Frame<T> = T & { done?: boolean };

export type ServerEvent = Frame<
  | { type: "status"; id?: string; label: string; icon?: string }
  | { type: "music_playback"; state: "playing" | "paused" | "stopped"; videoId: string; title: string; url: string; artist?: string; yt_ui: "hidden" | "show"; tracks?: MusicTrack[]; queueIndex?: number; currentTime?: number; duration?: number; recommendations?: MusicTrack[] }
  | { type: "music_control_result"; ok: boolean; error?: string }
  | { type: "text"; blockId?: string; delta: string }
  | { type: "tool_call"; callId: string; name: string; args?: Record<string, unknown> }
  | { type: "tool_result"; callId: string; name?: string; ok?: boolean; summary?: string; output?: unknown }
  | { type: "table"; id?: string; title?: string; columns: string[]; rows: Array<Array<string | number | null>> }
  | { type: "image"; id?: string; url: string; alt?: string; caption?: string }
  | { type: "links"; id?: string; items: LinkItem[] }
  | { type: "artifact"; artifactId: string; title: string; kind: ArtifactKind; language?: string; content: string }
  | { type: "error"; message: string }
  | { type: "done" }
>;

/** browser -> server */
export type ClientMessage =
  | { type: "user_message"; id: string; text: string }
  | { type: "music_control"; action: "pause" | "resume" | "stop" | "next" | "previous" | "sync" | "seek" | "play"; position?: number; videoId?: string }
  | { type: "cancel" };

/** Strict: only the boolean `true` ends a turn ("true" the string does not). */
export function isDone(ev: unknown, doneKey = "done"): boolean {
  return typeof ev === "object" && ev !== null && (ev as Record<string, unknown>)[doneKey] === true;
}
