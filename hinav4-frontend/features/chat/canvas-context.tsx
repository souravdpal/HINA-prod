"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { ArtifactKind } from "./protocol";
import { useModelConfig } from "./config-context";

export interface CanvasDoc { id: string; title: string; kind: ArtifactKind; language?: string; content: string; previousContent?: string }
interface Ctx { doc: CanvasDoc | null; documents: CanvasDoc[]; open: (d: CanvasDoc) => void; select: (id: string) => void; close: () => void }
const C = createContext<Ctx | null>(null);

export function CanvasProvider({ children }: { children: ReactNode }) {
  const [documents, setDocuments] = useState<CanvasDoc[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const doc = documents.find((item) => item.id === activeId) ?? null;
  const open = useCallback((d: CanvasDoc) => {
    setDocuments((current) => {
      const existing = current.find((item) => item.id === d.id);
      const nextDoc = existing
        ? { ...d, previousContent: existing.content === d.content ? existing.previousContent : existing.previousContent ?? existing.content }
        : d;
      const next = existing ? current.map((item) => item.id === d.id ? nextDoc : item) : [nextDoc, ...current];
      return next.slice(0, 12);
    });
    setActiveId(d.id);
  }, []);
  const select = useCallback((id: string) => setActiveId(id), []);
  const close = useCallback(() => setActiveId(null), []);
  const value = useMemo(() => ({ doc, documents, open, select, close }), [doc, documents, open, select, close]);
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
