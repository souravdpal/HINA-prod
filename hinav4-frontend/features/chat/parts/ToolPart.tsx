"use client";
import { useState } from "react";
import {
  AlertTriangle, Ban, Calculator, CheckCircle2, ChevronDown, Clock3, Database, FileText,
  Globe, Image as ImageIcon, Loader2, Music2, Terminal, Wrench,
} from "lucide-react";
import { useModelConfig } from "../config-context";
import type { Part } from "../state";
import type { PartProps } from "./types";

const pretty = (value: unknown) => (typeof value === "string" ? value : JSON.stringify(value, null, 2));

function ToolIcon({ name }: { name: string }) {
  switch (name) {
    case "Globe": return <Globe size={16} aria-hidden />;
    case "FileText": return <FileText size={16} aria-hidden />;
    case "Terminal": return <Terminal size={16} aria-hidden />;
    case "Database": return <Database size={16} aria-hidden />;
    case "Calculator": return <Calculator size={16} aria-hidden />;
    case "ImageIcon": return <ImageIcon size={16} aria-hidden />;
    case "Music2": return <Music2 size={16} aria-hidden />;
    default: return <Wrench size={16} aria-hidden />;
  }
}

function outputRecord(value: unknown): Record<string, unknown> | undefined {
  let parsed = value;
  for (let attempt = 0; attempt < 2 && typeof parsed === "string"; attempt++) {
    try {
      parsed = JSON.parse(parsed);
    } catch {
      return undefined;
    }
  }
  return typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)
    ? parsed as Record<string, unknown>
    : undefined;
}

function isMusicQueue(value: unknown) {
  return outputRecord(value)?.hina_music_queue === true;
}

function argumentText(args: Record<string, unknown> | undefined) {
  if (!args) return "";
  const value = args.query ?? args.search_query ?? args.term ?? args.prompt ?? args.file ?? args.path;
  return typeof value === "string" ? value.trim().slice(0, 180) : "";
}

function readableSummary(value: string | undefined) {
  const text = value?.trim();
  return text && !/^(?:\{|\[)/.test(text) ? text : "";
}

function actionDescription(name: string, args: Record<string, unknown> | undefined) {
  const query = argumentText(args);
  if (!query) return "";
  if (name === "play_music") return `Finding and playing "${query}"`;
  if (name === "read_file") return `Reading "${query}"`;
  return `Searching for "${query}"`;
}

function resultDescription(part: PartProps<"tool">["part"]) {
  if (part.state === "running") return actionDescription(part.name, part.args);
  if (part.state === "cancelled") return "Cancelled";

  const summaryData = outputRecord(part.summary);
  const outputData = outputRecord(part.output);
  const data = outputData ?? summaryData;
  const summary = readableSummary(part.summary);

  if (data?.hina_music_queue === true) {
    const tracks = Array.isArray(data.tracks) ? data.tracks : [];
    const first = tracks[0];
    const title = outputRecord(first)?.title;
    const label = typeof title === "string" && title.trim() ? title.trim() : "your track";
    return `Playing ${label} · ${Math.max(0, tracks.length - 1)} related tracks cached`;
  }

  if (part.state === "error") {
    const error = data?.error ?? data?.message;
    if (typeof error === "string") return error;
    if (summary) return summary;
    if (typeof part.output === "string" && readableSummary(part.output)) return part.output.trim();
    return "The tool could not complete.";
  }

  const toolName = part.name.toLowerCase();
  if ((toolName === "web_search" || toolName === "read_website") && data) {
    const searchSummary = data.summary ?? data.content ?? data.text;
    if (typeof searchSummary === "string" && searchSummary.trim()) {
      const excerpt = searchSummary.replace(/\s+/g, " ").trim();
      return excerpt.length > 150 ? `${excerpt.slice(0, 147)}…` : excerpt;
    }
    const sourceCount = Array.isArray(data.links) ? data.links.length : 0;
    if (sourceCount > 0) return `${sourceCount} sources found`;
  }

  const imageCount = Array.isArray(data?.images)
    ? data.images.length
    : typeof data?.count === "number" ? data.count : undefined;
  if (imageCount !== undefined && toolName.includes("image")) {
    return `${imageCount} ${imageCount === 1 ? "image" : "images"} found`;
  }
  if (summary) return summary;
  if (typeof part.output === "string" && readableSummary(part.output)) return part.output.trim();
  return "Completed";
}

function formatDuration(durationMs: number) {
  return durationMs < 1000 ? `${durationMs} ms` : `${(durationMs / 1000).toFixed(1)} s`;
}

export function ToolPart({ part }: PartProps<"tool">) {
  const { config } = useModelConfig();
  const def = config.tools[part.name] ?? config.toolFallback;
  const [detailsOpen, setDetailsOpen] = useState(false);
  const musicInternals = ["play_music", "pause_music", "stop_music"].includes(part.name)
    || isMusicQueue(part.summary)
    || isMusicQueue(part.output);
  const hasDetails = !musicInternals && Boolean((config.toolCalls.showArgs && part.args) || part.output !== undefined);
  const durationMs = part.durationMs;
  const summary = resultDescription(part);
  const action = actionDescription(part.name, part.args);

  return (
    <article className="part part-node part-tool" data-state={part.state}>
      <button
        type="button"
        className="tool-head"
        aria-expanded={detailsOpen}
        disabled={!hasDetails}
        onClick={() => setDetailsOpen((open) => !open)}
      >
        <ToolIcon name={def.icon} />
        <span className="tool-label">{def.label}</span>
        <span className="tool-state">
          {part.state === "running" && <><Loader2 size={13} className="spin" /><span>Running</span></>}
          {part.state === "ok" && <><CheckCircle2 size={14} /><span>Completed</span></>}
          {part.state === "error" && <><AlertTriangle size={14} /><span>Failed</span></>}
          {part.state === "cancelled" && <><Ban size={14} /><span>Cancelled</span></>}
        </span>
        {durationMs !== undefined && (
          <span className="tool-duration"><Clock3 size={12} aria-hidden />{formatDuration(durationMs)}</span>
        )}
        {hasDetails && <ChevronDown size={14} className="tool-chev" data-open={detailsOpen} aria-hidden />}
      </button>
      {(part.state === "running" ? action : summary) && (
        <p className="tool-summary" data-error={part.state === "error"}>
          {part.state === "running" ? action : summary}
        </p>
      )}
      {hasDetails && detailsOpen && (
        <div className="tool-details">
          <span className="tool-details-label">Execution details</span>
          <div className="tool-detail-content">
            {config.toolCalls.showArgs && part.args && (
              <section className="tool-detail-section">
                <span>Arguments</span>
                <pre>{pretty(part.args)}</pre>
              </section>
            )}
            {part.output !== undefined && (
              <section className="tool-detail-section">
                <span>Tool response</span>
                <pre>{pretty(part.output)}</pre>
              </section>
            )}
          </div>
        </div>
      )}
    </article>
  );
}

export function ToolGroup({ parts }: { parts: Extract<Part, { kind: "tool" }>[] }) {
  const { config } = useModelConfig();
  const [open, setOpen] = useState(false);
  const running = parts.some((part) => part.state === "running");
  const failed = parts.some((part) => part.state === "error");
  const cancelled = !running && parts.some((part) => part.state === "cancelled");
  const state = running ? "running" : failed ? "error" : cancelled ? "cancelled" : "ok";
  const labels = [...new Set(parts.map((part) => config.tools[part.name]?.label ?? config.toolFallback.label))].slice(0, 3);

  return (
    <section className="part part-node part-tool part-tool-group" data-state={state}>
      <button
        type="button"
        className="tool-head tool-group-head"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <Wrench size={16} aria-hidden />
        <span className="tool-label">Tool activity</span>
        <span className="tool-group-count">{parts.length} actions</span>
        <span className="tool-state">
          {state === "running" && <><Loader2 size={13} className="spin" /><span>Running</span></>}
          {state === "ok" && <><CheckCircle2 size={14} /><span>Completed</span></>}
          {state === "error" && <><AlertTriangle size={14} /><span>Failed</span></>}
          {state === "cancelled" && <><Ban size={14} /><span>Cancelled</span></>}
        </span>
        <ChevronDown size={14} className="tool-chev" data-open={open} aria-hidden />
      </button>
      <p className="tool-summary">{labels.join(" · ")}</p>
      {open && (
        <div className="tool-group-details">
          {parts.map((part) => <ToolPart key={part.id} part={part} live={part.state === "running"} />)}
        </div>
      )}
    </section>
  );
}
