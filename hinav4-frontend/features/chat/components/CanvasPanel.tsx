"use client";
import { useEffect, useState } from "react";
import { Check, Copy, X } from "lucide-react";
import { useCanvas } from "../canvas-context";
import { useModelConfig } from "../config-context";
import { CodeBlock } from "../rich/CodeBlock";
import { RichText } from "../rich/RichText";

export function CanvasPanel() {
  const { doc, close } = useCanvas();
  const { config } = useModelConfig();
  const [tab, setTab] = useState<"preview" | "source">("preview");
  const [copied, setCopied] = useState(false);
  useEffect(() => { setTab("preview"); }, [doc?.id]);

  if (!doc || !config.features.canvas) return null;
  const copy = async () => { try { await navigator.clipboard.writeText(doc.content); setCopied(true); setTimeout(() => setCopied(false), 1400); } catch { /* ignore */ } };

  return (
    <aside className="canvas" aria-label={doc.title}>
      <header>
        <strong>{doc.title}</strong>
        {doc.kind === "html" && (
          <div className="tabs" role="tablist">
            {(["preview", "source"] as const).map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>{t === "preview" ? "Preview" : "Source"}</button>
            ))}
          </div>
        )}
        <span className="spacer" />
        <button type="button" onClick={copy} aria-label="Copy">{copied ? <Check size={16} /> : <Copy size={16} />}</button>
        <button type="button" onClick={close} aria-label="Close canvas"><X size={16} /></button>
      </header>
      <div className="canvas-body">
        {doc.kind === "html" && tab === "preview" && (
          // sandboxed WITHOUT allow-same-origin: generated pages cannot touch your app, cookies or storage
          <iframe title={doc.title} sandbox="allow-scripts" srcDoc={doc.content} />
        )}
        {doc.kind === "html" && tab === "source" && <CodeBlock lang="html" code={doc.content} />}
        {doc.kind === "markdown" && <RichText text={doc.content} scope={"canvas:" + doc.id} />}
        {doc.kind === "code" && <CodeBlock lang={doc.language} code={doc.content} />}
      </div>
    </aside>
  );
}
