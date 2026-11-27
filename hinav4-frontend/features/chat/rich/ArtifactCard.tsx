"use client";
import { Code2, FileText, Loader2, PanelRight } from "lucide-react";
import { useCanvasLink, type CanvasDoc } from "../canvas-context";
import { useModelConfig } from "../config-context";

const kindIcon = { html: PanelRight, code: Code2, markdown: FileText } as const;
const kindLabel = { html: "Live preview", code: "Code", markdown: "Document" } as const;

/** Card that opens a doc in the canvas panel. Used for artifact events AND ```canvas fences. */
export function ArtifactCard({ doc, live, writing }: { doc: CanvasDoc; live?: boolean; writing?: boolean }) {
  const { config } = useModelConfig();
  const link = useCanvasLink(doc, live);
  const Icon = kindIcon[doc.kind];
  const canOpen = config.features.canvas;
  return (
    <button type="button" className="artifact" data-open={link.isOpen} onClick={link.open} disabled={!canOpen}>
      <Icon size={18} aria-hidden />
      <span className="artifact-text">
        <strong>{doc.title}</strong>
        <small>{writing ? "Writing…" : kindLabel[doc.kind]}</small>
      </span>
      {writing ? <Loader2 size={15} className="spin" /> : canOpen && <span className="artifact-open">{link.isOpen ? "Open" : "View"}</span>}
    </button>
  );
}
