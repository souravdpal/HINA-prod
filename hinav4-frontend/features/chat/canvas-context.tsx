"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { ArtifactKind } from "./protocol";
import { useModelConfig } from "./config-context";

export interface CanvasDoc { id: string; title: string; kind: ArtifactKind; language?: string; content: string }
interface Ctx { doc: CanvasDoc | null; open: (d: CanvasDoc) => void; close: () => void }
const C = createContext<Ctx | null>(null);

export function CanvasProvider({ children }: { children: ReactNode }) {
  const [doc, setDoc] = useState<CanvasDoc | null>(null);
  const open = useCallback((d: CanvasDoc) => setDoc(d), []);
  const close = useCallback(() => setDoc(null), []);
  const value = useMemo(() => ({ doc, open, close }), [doc, open, close]);
  return <C.Provider value={value}>{children}</C.Provider>;
}

export function useCanvas() {
  const v = useContext(C);
  if (!v) throw new Error("useCanvas must be used inside <CanvasProvider>");
  return v;
}

/** Keeps an open canvas in sync with a streaming doc, and auto-opens it if configured. */
export function useCanvasLink(doc: CanvasDoc, live?: boolean) {
  const { doc: cur, open } = useCanvas();
  const { config } = useModelConfig();
  const opened = useRef(false);
  useEffect(() => {
    if (cur && cur.id === doc.id && cur.content !== doc.content) open(doc);
  }, [cur, doc, open]);
  useEffect(() => {
    if (!opened.current && live && config.features.canvas && config.canvas.autoOpen) { opened.current = true; open(doc); }
  }, [live, config.features.canvas, config.canvas.autoOpen, doc, open]);
  return { isOpen: cur?.id === doc.id, open: () => open(doc) };
}
