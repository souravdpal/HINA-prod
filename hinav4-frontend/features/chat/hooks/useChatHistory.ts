"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import type { Message } from "../state";
import { uid } from "../state";

const STORAGE_KEY = "hina.chat-history.v1";
const MAX_CHATS = 12;
const MAX_STORAGE_CHARS = 1_500_000;

export interface SavedChat {
  id: string;
  title: string;
  updatedAt: number;
  messages: Message[];
  customTitle?: boolean;
}

function isMessage(value: unknown): value is Message {
  if (typeof value !== "object" || value === null) return false;
  const item = value as Record<string, unknown>;
  return typeof item.id === "string"
    && (item.role === "user" || item.role === "assistant")
    && Array.isArray(item.parts);
}

function readHistory(): SavedChat[] {
  try {
    const raw: unknown = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? "[]");
    if (!Array.isArray(raw)) return [];
    return raw.flatMap((entry): SavedChat[] => {
      if (typeof entry !== "object" || entry === null) return [];
      const item = entry as Record<string, unknown>;
      if (typeof item.id !== "string" || !Array.isArray(item.messages)) return [];
      const messages = item.messages.filter(isMessage);
      if (!messages.length) return [];
      return [{
        id: item.id,
        title: typeof item.title === "string" ? item.title.slice(0, 80) : "Conversation",
        updatedAt: typeof item.updatedAt === "number" ? item.updatedAt : 0,
        messages,
        customTitle: item.customTitle === true,
      }];
    }).sort((a, b) => b.updatedAt - a.updatedAt).slice(0, MAX_CHATS);
  } catch {
    return [];
  }
}

function titleFor(messages: Message[]): string {
  const first = messages.find((message) => message.role === "user");
  const part = first?.parts.find((entry) => entry.kind === "text");
  if (!part || part.kind !== "text") return "Conversation";
  const title = part.text.replace(/\s+/g, " ").trim();
  return title.length > 56 ? `${title.slice(0, 53)}…` : title || "Conversation";
}

export function useChatHistory(
  messages: Message[],
  restore: (messages: Message[]) => void,
) {
  const [items, setItems] = useState<SavedChat[]>([]);
  // Keep the server render deterministic. The real ID is assigned after localStorage hydrates.
  const [activeId, setActiveId] = useState("pending-chat");
  const hydrated = useRef(false);
  const itemsRef = useRef(items);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const saved = readHistory();
      itemsRef.current = saved;
      setItems(saved);
      if (saved[0]) {
        setActiveId(saved[0].id);
        restore(saved[0].messages);
      } else {
        setActiveId(uid());
      }
      hydrated.current = true;
    }, 0);
    return () => window.clearTimeout(timer);
  }, [restore]);

  useEffect(() => {
    if (!hydrated.current || messages.length === 0) return;
    const timer = window.setTimeout(() => {
      const next: SavedChat[] = [
        {
          id: activeId,
          title: itemsRef.current.find((item) => item.id === activeId && item.customTitle)?.title ?? titleFor(messages),
          updatedAt: Date.now(),
          messages,
          customTitle: itemsRef.current.find((item) => item.id === activeId)?.customTitle,
        },
        ...itemsRef.current.filter((item) => item.id !== activeId),
      ].slice(0, MAX_CHATS);
      let encoded = JSON.stringify(next);
      while (encoded.length > MAX_STORAGE_CHARS && next.length > 1) {
        next.pop();
        encoded = JSON.stringify(next);
      }
      itemsRef.current = next;
      setItems(next);
      try {
        if (encoded.length <= MAX_STORAGE_CHARS) window.localStorage.setItem(STORAGE_KEY, encoded);
      } catch {
        // Storage may be disabled or full; the in-memory chat still works.
      }
    }, 250);
    return () => window.clearTimeout(timer);
  }, [activeId, messages]);

  const startNew = useCallback(() => {
    setActiveId(uid());
  }, []);

  const open = useCallback((item: SavedChat) => {
    setActiveId(item.id);
    restore(item.messages);
  }, [restore]);

  const rename = useCallback((id: string, title: string) => {
    const trimmed = title.trim().slice(0, 80);
    if (!trimmed) return;
    const next = itemsRef.current.map((item) => item.id === id ? { ...item, title: trimmed, customTitle: true } : item);
    itemsRef.current = next;
    setItems(next);
    try { window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next)); } catch { /* Keep the in-memory title. */ }
  }, []);

  const remove = useCallback((id: string) => {
    const next = itemsRef.current.filter((item) => item.id !== id);
    itemsRef.current = next;
    setItems(next);
    try { window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next)); } catch { /* Keep the in-memory history. */ }
  }, []);

  return { items, activeId, startNew, open, rename, remove };
}
