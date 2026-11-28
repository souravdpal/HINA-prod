"use client";
import { useEffect, useRef, useState } from "react";
import { Check, Copy, Monitor, RotateCw, Smartphone, Tablet, X } from "lucide-react";
import { useCanvas } from "../canvas-context";
import { useModelConfig } from "../config-context";
import { CodeBlock } from "../rich/CodeBlock";
import { RichText } from "../rich/RichText";

export function CanvasPanel() {
  const { doc, close } = useCanvas();
  const { config } = useModelConfig();
  const [tab, setTab] = useState<"preview" | "source">("preview");
  const [copied, setCopied] = useState(false);
  const [refreshCount, setRefreshCount] = useState(0);
  const [viewport, setViewport] = useState<"wide" | "tablet" | "mobile">("wide");
  const [previewError, setPreviewError] = useState("");
  const [previewReady, setPreviewReady] = useState(false);
  const preview = useRef<HTMLIFrameElement>(null);
  useEffect(() => { setTab("preview"); }, [doc?.id]);
  useEffect(() => {
    setPreviewError("");
    setPreviewReady(false);
  }, [doc?.id, doc?.content, refreshCount]);
  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.source !== preview.current?.contentWindow) return;
      if (event.data?.source !== "hina-live-preview" || event.data?.id !== doc?.id) return;
      setPreviewError(String(event.data.message ?? "Preview error").slice(0, 240));
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [doc?.id]);

  if (!doc || !config.features.canvas) return null;
  const copy = async () => { try { await navigator.clipboard.writeText(doc.content); setCopied(true); setTimeout(() => setCopied(false), 1400); } catch { /* ignore */ } };

  return (
    <aside className="canvas" aria-label={doc.title}>
      <header>
        <strong>{doc.title}</strong>
        {doc.kind === "html" && tab === "preview" && <span className="canvas-preview-state">{previewError ? "Preview error" : previewReady ? "Live preview" : "Loading preview…"}</span>}
        {doc.kind === "html" && <div className="canvas-actions">
          {tab === "preview" && <div className="canvas-viewports" role="group" aria-label="Preview width">
            <button type="button" aria-pressed={viewport === "wide"} onClick={() => setViewport("wide")} title="Wide preview"><Monitor size={14} /></button>
            <button type="button" aria-pressed={viewport === "tablet"} onClick={() => setViewport("tablet")} title="Tablet preview"><Tablet size={14} /></button>
            <button type="button" aria-pressed={viewport === "mobile"} onClick={() => setViewport("mobile")} title="Mobile preview"><Smartphone size={14} /></button>
          </div>}
          <div className="tabs" role="tablist">
            {(["preview", "source"] as const).map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>{t === "preview" ? "Preview" : "Source"}</button>
            ))}
          </div>
          {tab === "preview" && <button type="button" onClick={() => setRefreshCount((n) => n + 1)} aria-label="Refresh preview" title="Refresh preview"><RotateCw size={15} /></button>}
        </div>}
        <span className="spacer" />
        <button type="button" onClick={copy} aria-label="Copy">{copied ? <Check size={16} /> : <Copy size={16} />}</button>
        <button type="button" onClick={close} aria-label="Close canvas"><X size={16} /></button>
      </header>
      <div className="canvas-body">
        {doc.kind === "html" && tab === "preview" && <div className="canvas-preview" data-viewport={viewport}>
          {/* Scripts run in a unique-origin sandbox with no access to the parent app. */}
          <iframe
            key={`${doc.id}-${refreshCount}`}
            ref={preview}
            title={doc.title}
            sandbox="allow-scripts"
            srcDoc={withPreviewReporter(doc.content, doc.id)}
            onLoad={() => setPreviewReady(true)}
          />
          {previewError && <div className="canvas-preview-error" role="status"><strong>Preview error</strong><span>{previewError}</span></div>}
        </div>}
        {doc.kind === "html" && tab === "source" && <CodeBlock lang="html" code={doc.content} />}
        {doc.kind === "markdown" && <RichText text={doc.content} scope={"canvas:" + doc.id} />}
        {doc.kind === "code" && <CodeBlock lang={doc.language} code={doc.content} />}
      </div>
    </aside>
  );
}

function withPreviewReporter(html: string, id: string) {
  const safeId = JSON.stringify(id).replace(/</g, "\\u003c");
  const reporter = `<script>(function(){const report=(message)=>{try{parent.postMessage({source:"hina-live-preview",id:${safeId},message:String(message)},"*")}catch{}};addEventListener("error",e=>report(e.message||"Script error"));addEventListener("unhandledrejection",e=>report(e.reason?.message||e.reason||"Unhandled promise rejection"));})();</script>`;
  if (/<\/head\s*>/i.test(html)) return html.replace(/<\/head\s*>/i, `${reporter}</head>`);
  if (/<body\b[^>]*>/i.test(html)) return html.replace(/<body\b[^>]*>/i, (body) => `${body}${reporter}`);
  return `${reporter}${html}`;
}
