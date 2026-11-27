"use client";
import { useCallback, useEffect, useReducer, useRef } from "react";
import type { ModelConfig } from "../model.config";
import type { ServerEvent } from "../protocol";
import { initialState, reducer, uid } from "../state";
import { createChatSocket, type ChatSocket } from "../lib/socket";

export function useChat(config: ModelConfig) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const cfg = useRef(config);
  const stateRef = useRef(state);
  const sock = useRef<ChatSocket | null>(null);

  useEffect(() => { cfg.current = config; stateRef.current = state; });

  // one socket per URL
  useEffect(() => {
    const s = createChatSocket(
      config.protocol.socketUrl,
      {
        onStatus: (status) => dispatch({ type: "connection", status }),
        onEvent: (event) => dispatch({ type: "event", event, doneKey: cfg.current.protocol.doneKey }),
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

  const send = useCallback((text: string) => {
    const s = stateRef.current;
    if (s.phase !== "idle" || s.connection !== "open" || !sock.current) return false;
    const id = uid();
    if (!sock.current.send({ type: "user_message", id, text })) return false;
    dispatch({ type: "send", id, text });
    return true;
  }, []);

  const stop = useCallback(() => {
    sock.current?.send({ type: "cancel" });
    dispatch({ type: "stop" });
  }, []);

  const clear = useCallback(() => dispatch({ type: "clear" }), []);

  /** Plays frames locally as if the server sent them (used by the playground). */
  const simulate = useCallback(async (frames: ServerEvent[], delay = 250) => {
    if (stateRef.current.phase !== "idle") return;
    dispatch({ type: "send", id: uid(), text: "Playground run" });
    for (const event of frames) {
      await new Promise((r) => setTimeout(r, delay));
      dispatch({ type: "event", event, doneKey: cfg.current.protocol.doneKey });
    }
  }, []);

  return { state, send, stop, clear, simulate };
}
