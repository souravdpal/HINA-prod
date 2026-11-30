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
export type MusicPlayerState = "loading" | "playing" | "paused" | "buffering" | "blocked" | "error" | "ended" | "stopped";

type Frame<T> = T & { done?: boolean; turnId?: string };

export type ServerEvent = Frame<
  | { type: "gateway_status"; agentCount: number }
  | { type: "status"; id?: string; label: string; icon?: string }
  | { type: "music_playback"; state: MusicPlayerState; isPlaying?: boolean; positionSec?: number; durationSec?: number; updatedAt?: number; commandId?: number; videoId: string; title: string; url: string; artist?: string; errorMessage?: string; ytErrorCode?: number; yt_ui: "hidden" | "show"; tracks?: MusicTrack[]; queueIndex?: number; currentTime?: number; duration?: number; recommendations?: MusicTrack[] }
  | { type: "music_control_result"; ok: boolean; error?: string }
  | { type: "music_search_result"; query: string; tracks: MusicTrack[]; recommendations?: MusicTrack[]; offset?: number; hasMore?: boolean; append?: boolean; error?: string }
  | { type: "music_recommendations_result"; tracks: MusicTrack[]; offset?: number; hasMore?: boolean; append?: boolean; error?: string }
  | { type: "text"; blockId?: string; delta: string }
  | { type: "question"; questionId: string; prompt: string; options: string[]; kind: "clarification" | "approval"; allowFreeText?: boolean }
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
  | { type: "user_message"; id: string; text: string; sessionId?: string }
  | { type: "question_answer"; turnId: string; questionId: string; answer: string }
  | { type: "music_control"; action: "next" | "previous" | "sync" | "play" | "search" | "recommendations"; videoId?: string; query?: string; offset?: number; limit?: number; append?: boolean }
  | { type: "music_state"; state: MusicPlayerState; videoId: string; commandId: number; currentTime: number; duration: number | null; errorMessage?: string; ytErrorCode?: number }
  | { type: "cancel" };

/** Strict: only the boolean `true` ends a turn ("true" the string does not). */
export function isDone(ev: unknown, doneKey = "done"): boolean {
  return typeof ev === "object" && ev !== null && (ev as Record<string, unknown>)[doneKey] === true;
}
