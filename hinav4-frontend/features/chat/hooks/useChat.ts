"use client";
import { useCallback, useEffect, useReducer, useRef } from "react";
import type { ModelConfig } from "../model.config";
import type { MusicPlayerState, ServerEvent } from "../protocol";
import { initialState, reducer, uid, type ChatState } from "../state";
import { createChatSocket, type ChatSocket } from "../lib/socket";

export function useChat(config: ModelConfig) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const cfg = useRef(config);
  const stateRef = useRef(state);
  const sock = useRef<ChatSocket | null>(null);
  const searchAbortRef = useRef<AbortController | null>(null);
  const activeTurnIdRef = useRef("");
  useEffect(() => { cfg.current = config; stateRef.current = state; });

  useEffect(() => {
    if (state.connection !== "open") return;
    sock.current?.send({ type: "music_control", action: "sync" });
  }, [state.connection]);

  useEffect(() => {
    if (!state.musicControlPending) return;
    const timer = window.setTimeout(() => dispatch({ type: "music_control_timeout" }), 25000);
    return () => window.clearTimeout(timer);
  }, [state.musicControlPending]);

  // one socket per URL
  useEffect(() => {
    const s = createChatSocket(
      config.protocol.socketUrl,
      {
        onStatus: (status) => dispatch({ type: "connection", status }),
        onEvent: (event) => {
          // Ignore late frames from a cancelled/previous turn so an old done
          // event cannot close the current answer or overwrite its activity.
          if (event.turnId && activeTurnIdRef.current && event.turnId !== activeTurnIdRef.current) return;
          if (event.type === "gateway_status") {
            const count = Number.isFinite(event.agentCount) ? Math.max(0, Math.floor(event.agentCount)) : null;
            dispatch({ type: "agent_status", count });
            return;
          }
          dispatch({ type: "event", event, doneKey: cfg.current.protocol.doneKey });
        },
      },
      () => cfg.current.protocol,
    );
    sock.current = s;
    return () => { s.close(); sock.current = null; };
  }, [config.protocol.socketUrl]);

  // every frame changes `messages`, which re-arms this timer. Silence => "stalled" (never "done").
  useEffect(() => {
    if (state.phase !== "streaming") return;
    const t = setTimeout(() => dispatch({ type: "stalled" }), config.protocol.stallMs);
    return () => clearTimeout(t);
  }, [state.phase, state.messages, config.protocol.stallMs]);

  const send = useCallback((text: string, sessionId?: string, thinking = false, attachments: string[] = []) => {
    const s = stateRef.current;
    if (s.phase !== "idle" || s.connection !== "open" || s.agentCount === 0 || !sock.current) return false;
    const id = uid();
    if (!sock.current.send({ type: "user_message", id, text, sessionId, thinking, attachments } as Parameters<ChatSocket["send"]>[0])) return false;
    activeTurnIdRef.current = id;
    const visibleText = text.replace(/^@(web-research|image-search)\s+/i, "");
    dispatch({ type: "send", id, text: visibleText, requestText: text === visibleText ? undefined : text, attachments });
    return true;
  }, []);

  const answerQuestion = useCallback((questionId: string, answer: string) => {
    const turnId = activeTurnIdRef.current;
    if (!turnId || !questionId || !answer.trim() || stateRef.current.phase !== "awaiting_input" || !sock.current) return false;
    if (!sock.current.send({ type: "question_answer", turnId, questionId, answer: answer.trim() })) return false;
    dispatch({ type: "question_answered", questionId, answer: answer.trim() });
    return true;
  }, []);

  const controlMusic = useCallback((action: "next" | "previous" | "play", videoId?: string) => {
    const s = stateRef.current;
    if (s.connection !== "open" || s.musicControlPending || !sock.current) return false;
    if (!sock.current.send({ type: "music_control", action, videoId })) return false;
    dispatch({ type: "music_control_pending" });
    return true;
  }, []);

  const searchMusic = useCallback((
    query: string,
    options?: { offset?: number; limit?: number; append?: boolean },
  ) => {
    const cleaned = query.trim().replace(/\s+/g, " ");
    const s = stateRef.current;
    if (!cleaned) return false;
    const offset = Math.max(0, options?.offset ?? 0);
    const limit = Math.max(1, Math.min(30, options?.limit ?? 15));
    const append = Boolean(options?.append) && offset > 0;
    if (append && s.musicSearchPending) return false;

    searchAbortRef.current?.abort();
    const controller = new AbortController();
    searchAbortRef.current = controller;
    const timeoutId = window.setTimeout(() => controller.abort(), 16000);

    dispatch({ type: "music_search_pending", query: cleaned, append });

    void fetch("/api/music/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({
        mode: "search",
        query: cleaned,
        offset,
        limit,
      }),
    })
      .then(async (res) => {
        const data = (await res.json().catch(() => ({}))) as {
          query?: string;
          tracks?: ServerEvent extends never ? never : unknown[];
          recommendations?: unknown[];
          offset?: number;
          hasMore?: boolean;
          error?: string;
        };
        if (!res.ok && !Array.isArray(data.tracks)) {
          throw new Error(data.error || `Search failed (${res.status})`);
        }
        dispatch({
          type: "event",
          event: {
            type: "music_search_result",
            query: data.query ?? cleaned,
            tracks: Array.isArray(data.tracks) ? (data.tracks as never[]) : [],
            recommendations: Array.isArray(data.recommendations) ? (data.recommendations as never[]) : undefined,
            offset: data.offset ?? offset,
            hasMore: Boolean(data.hasMore),
            append,
            error: data.error,
          },
          doneKey: cfg.current.protocol.doneKey,
        });
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") {
          dispatch({
            type: "event",
            event: {
              type: "music_search_result",
              query: cleaned,
              tracks: [],
              hasMore: false,
              append,
              error: "Music search timed out. Showing cached matches.",
            },
            doneKey: cfg.current.protocol.doneKey,
          });
          return;
        }
        const message = error instanceof Error ? error.message : "Music search failed.";
        dispatch({
          type: "event",
          event: {
            type: "music_search_result",
            query: cleaned,
            tracks: [],
            hasMore: false,
            append,
            error: message,
          },
          doneKey: cfg.current.protocol.doneKey,
        });
      })
      .finally(() => {
        window.clearTimeout(timeoutId);
      });

    return true;
  }, []);

  const loadMoreRecommendations = useCallback((offset: number, limit = 15) => {
    const s = stateRef.current;
    if (s.musicRecommendationsPending) return false;
    const safeOffset = Math.max(0, offset);
    const safeLimit = Math.max(1, Math.min(30, limit));
    dispatch({ type: "music_recommendations_pending" });

    void fetch("/api/music/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mode: "recommendations",
        offset: safeOffset,
        limit: safeLimit,
        currentTitle: s.musicPlayback?.title ?? "",
        currentArtist: s.musicPlayback?.artist ?? "",
      }),
    })
      .then(async (res) => {
        const data = (await res.json().catch(() => ({}))) as {
          tracks?: unknown[];
          offset?: number;
          hasMore?: boolean;
          error?: string;
        };
        dispatch({
          type: "event",
          event: {
            type: "music_recommendations_result",
            tracks: Array.isArray(data.tracks) ? (data.tracks as never[]) : [],
            offset: data.offset ?? safeOffset,
            hasMore: Boolean(data.hasMore),
            append: true,
            error: data.error,
          },
          doneKey: cfg.current.protocol.doneKey,
        });
      })
      .catch(() => {
        dispatch({
          type: "event",
          event: {
            type: "music_recommendations_result",
            tracks: [],
            offset: safeOffset,
            hasMore: false,
            append: true,
          },
          doneKey: cfg.current.protocol.doneKey,
        });
      });

    return true;
  }, []);

  const reportMusicState = useCallback((snapshot: {
    state: MusicPlayerState;
    videoId: string;
    commandId: number;
    currentTime: number;
    duration: number | null;
    errorMessage?: string;
    ytErrorCode?: number;
  }) => sock.current?.send({ type: "music_state", ...snapshot }) ?? false, []);

  const stop = useCallback(() => {
    sock.current?.send({ type: "cancel" });
    dispatch({ type: "stop" });
  }, []);

  const clear = useCallback(() => dispatch({ type: "clear" }), []);
  const restore = useCallback((messages: ChatState["messages"]) => dispatch({ type: "restore", messages }), []);
  const setAgentCount = useCallback((count: number | null) => dispatch({ type: "agent_status", count }), []);
  const reconnect = useCallback(() => sock.current?.reconnect() ?? false, []);

  /** Plays frames locally as if the server sent them (used by the playground). */
  const simulate = useCallback(async (frames: ServerEvent[], delay = 250) => {
    if (stateRef.current.phase !== "idle") return;
    dispatch({ type: "send", id: uid(), text: "Playground run" });
    for (const event of frames) {
      await new Promise((r) => setTimeout(r, delay));
      dispatch({ type: "event", event, doneKey: cfg.current.protocol.doneKey });
    }
  }, []);

  return {
    state,
    send,
    answerQuestion,
    stop,
    clear,
    restore,
    setAgentCount,
    reconnect,
    simulate,
    controlMusic,
    searchMusic,
    loadMoreRecommendations,
    reportMusicState,
  };
}
