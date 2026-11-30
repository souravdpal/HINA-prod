"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { Check, Copy, Download, Monitor, RotateCw, Smartphone, Tablet, X } from "lucide-react";
import { useCanvas } from "../canvas-context";
import { useModelConfig } from "../config-context";
import { CodeBlock } from "../rich/CodeBlock";
import { RichText } from "../rich/RichText";

export function CanvasPanel({ onClose }: { onClose?: () => void }) {
  const { doc, documents, select, close } = useCanvas();
  const { config } = useModelConfig();
  type CanvasTab = "preview" | "code" | "diff";
  const [selectedTab, setSelectedTab] = useState<{ documentId: string; tab: CanvasTab } | null>(null);
  const tab: CanvasTab = selectedTab && doc && selectedTab.documentId === doc.id
    ? selectedTab.tab
    : doc?.kind === "code" ? "code" : "preview";
  const setTab = (next: CanvasTab) => {
    if (doc) setSelectedTab({ documentId: doc.id, tab: next });
  };
  const [copied, setCopied] = useState(false);
  const [refreshCount, setRefreshCount] = useState(0);
  const [viewport, setViewport] = useState<"wide" | "tablet" | "mobile">("wide");
  const [previewState, setPreviewState] = useState<{ key: string; error: string; ready: boolean }>({
    key: "", error: "", ready: false,
  });
  const preview = useRef<HTMLIFrameElement>(null);
  const previewKey = `${doc?.id ?? ""}:${doc?.content ?? ""}:${refreshCount}`;
  const previewError = previewState.key === previewKey ? previewState.error : "";
  const previewReady = previewState.key === previewKey && previewState.ready;
  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.source !== preview.current?.contentWindow) return;
      if (event.data?.source !== "hina-live-preview" || event.data?.id !== doc?.id) return;
      setPreviewState({ key: previewKey, error: String(event.data.message ?? "Preview error").slice(0, 240), ready: true });
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [doc, previewKey]);

  const changes = useMemo(() => doc?.previousContent === undefined ? [] : diffLines(doc.previousContent, doc.content), [doc]);

  if (!doc || !config.features.canvas) return null;
  const copy = async () => { try { await navigator.clipboard.writeText(doc.content); setCopied(true); setTimeout(() => setCopied(false), 1400); } catch { /* ignore */ } };
  const download = () => {
    const extension = doc.kind === "html" ? "html" : doc.kind === "markdown" ? "md" : (doc.language || "txt").replace(/^\./, "");
    const blob = new Blob([doc.content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    const safeTitle = doc.title.replace(/[^a-z0-9._-]+/gi, "-").replace(/^-+|-+$/g, "") || "hina-artifact";
    anchor.download = /\.[a-z0-9]{1,8}$/i.test(safeTitle) ? safeTitle : `${safeTitle}.${extension}`;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return (
    <aside className="canvas" aria-label={doc.title}>
      <header>
        {documents.length > 1
          ? <select className="canvas-file-select" value={doc.id} aria-label="Choose artifact file" onChange={(event) => select(event.currentTarget.value)}>{documents.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}</select>
          : <strong>{doc.title}</strong>}
        {doc.kind === "html" && tab === "preview" && <span className="canvas-preview-state">{previewError ? "Preview error" : previewReady ? "Live preview" : "Loading preview…"}</span>}
        <div className="canvas-actions">
          {doc.kind === "html" && tab === "preview" && <div className="canvas-viewports" role="group" aria-label="Preview width">
            <button type="button" aria-pressed={viewport === "wide"} onClick={() => setViewport("wide")} title="Wide preview"><Monitor size={14} /></button>
            <button type="button" aria-pressed={viewport === "tablet"} onClick={() => setViewport("tablet")} title="Tablet preview"><Tablet size={14} /></button>
            <button type="button" aria-pressed={viewport === "mobile"} onClick={() => setViewport("mobile")} title="Mobile preview"><Smartphone size={14} /></button>
          </div>}
          <div className="tabs" role="tablist" aria-label="Artifact view">
            {(["preview", "code", "diff"] as const).map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} disabled={(doc.kind === "code" && t === "preview") || (t === "diff" && doc.previousContent === undefined)} onClick={() => setTab(t)}>{t === "preview" ? "Preview" : t === "code" ? "Code" : "Diff"}</button>
            ))}
          </div>
          {doc.kind === "html" && tab === "preview" && <button type="button" onClick={() => setRefreshCount((n) => n + 1)} aria-label="Refresh preview" title="Refresh preview"><RotateCw size={15} /></button>}
        </div>
        <span className="spacer" />
        <button type="button" onClick={copy} aria-label="Copy artifact" title="Copy artifact">{copied ? <Check size={16} /> : <Copy size={16} />}</button>
        <button type="button" onClick={download} aria-label="Download artifact" title="Download artifact"><Download size={16} /></button>
        <button type="button" onClick={onClose ?? close} aria-label="Close workspace" title="Close workspace"><X size={16} /></button>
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
            onLoad={() => setPreviewState({ key: previewKey, error: "", ready: true })}
          />
          {previewError && <div className="canvas-preview-error" role="status"><strong>Preview error</strong><span>{previewError}</span></div>}
        </div>}
        {doc.kind === "html" && tab === "code" && <CodeBlock lang="html" code={doc.content} />}
        {doc.kind === "markdown" && tab === "preview" && <RichText text={doc.content} scope={"canvas:" + doc.id} />}
        {doc.kind === "markdown" && tab === "code" && <CodeBlock lang="markdown" code={doc.content} />}
        {doc.kind === "code" && tab === "code" && <CodeBlock lang={doc.language} code={doc.content} />}
        {tab === "diff" && <div className="canvas-diff" aria-label="Artifact changes">{changes.map((line, index) => <div className="canvas-diff-line" data-kind={line.kind} key={`${index}-${line.kind}`}><span>{line.kind === "add" ? "+" : line.kind === "remove" ? "−" : " "}</span><code>{line.text || " "}</code></div>)}</div>}
      </div>
    </aside>
  );
}

type DiffLine = { kind: "context" | "add" | "remove"; text: string };

function diffLines(before: string, after: string): DiffLine[] {
  const oldLines = before.split("\n");
  const newLines = after.split("\n");
  const rows = oldLines.length + 1;
  const columns = newLines.length + 1;
  if (rows * columns > 360_000) {
    let prefix = 0;
    while (prefix < oldLines.length && prefix < newLines.length && oldLines[prefix] === newLines[prefix]) prefix += 1;
    let suffix = 0;
    while (suffix < oldLines.length - prefix && suffix < newLines.length - prefix && oldLines[oldLines.length - suffix - 1] === newLines[newLines.length - suffix - 1]) suffix += 1;
    return [
      ...oldLines.slice(0, prefix).map((text): DiffLine => ({ kind: "context", text })),
      ...oldLines.slice(prefix, oldLines.length - suffix).map((text): DiffLine => ({ kind: "remove", text })),
      ...newLines.slice(prefix, newLines.length - suffix).map((text): DiffLine => ({ kind: "add", text })),
      ...oldLines.slice(oldLines.length - suffix).map((text): DiffLine => ({ kind: "context", text })),
    ];
  }

  const matrix = Array.from({ length: rows }, () => new Uint32Array(columns));
  for (let oldIndex = oldLines.length - 1; oldIndex >= 0; oldIndex -= 1) {
    for (let newIndex = newLines.length - 1; newIndex >= 0; newIndex -= 1) {
      matrix[oldIndex][newIndex] = oldLines[oldIndex] === newLines[newIndex]
        ? matrix[oldIndex + 1][newIndex + 1] + 1
        : Math.max(matrix[oldIndex + 1][newIndex], matrix[oldIndex][newIndex + 1]);
    }
  }

  const result: DiffLine[] = [];
  let oldIndex = 0;
  let newIndex = 0;
  while (oldIndex < oldLines.length && newIndex < newLines.length) {
    if (oldLines[oldIndex] === newLines[newIndex]) {
      result.push({ kind: "context", text: oldLines[oldIndex] });
      oldIndex += 1;
      newIndex += 1;
    } else if (matrix[oldIndex + 1][newIndex] >= matrix[oldIndex][newIndex + 1]) {
      result.push({ kind: "remove", text: oldLines[oldIndex++] });
    } else {
      result.push({ kind: "add", text: newLines[newIndex++] });
    }
  }
  while (oldIndex < oldLines.length) result.push({ kind: "remove", text: oldLines[oldIndex++] });
  while (newIndex < newLines.length) result.push({ kind: "add", text: newLines[newIndex++] });
  return result;
}

function withPreviewReporter(html: string, id: string) {
  const safeId = JSON.stringify(id).replace(/</g, "\\u003c");
  const reporter = `<script>(function(){const report=(message)=>{try{parent.postMessage({source:"hina-live-preview",id:${safeId},message:String(message)},"*")}catch{}};addEventListener("error",e=>report(e.message||"Script error"));addEventListener("unhandledrejection",e=>report(e.reason?.message||e.reason||"Unhandled promise rejection"));})();</script>`;
  if (/<\/head\s*>/i.test(html)) return html.replace(/<\/head\s*>/i, `${reporter}</head>`);
  if (/<body\b[^>]*>/i.test(html)) return html.replace(/<body\b[^>]*>/i, (body) => `${body}${reporter}`);
  return `${reporter}${html}`;
}
