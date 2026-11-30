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

function displayValue(value: unknown) {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (value === null || value === undefined) return "—";
  if (Array.isArray(value)) return value.map((item) => typeof item === "string" ? item : JSON.stringify(item)).join(", ");
  return JSON.stringify(value, null, 2);
}

function KeyValueDetails({ title, value }: { title: string; value: Record<string, unknown> }) {
  const entries = Object.entries(value).filter(([, item]) => item !== undefined && item !== null && item !== "");
  if (!entries.length) return null;
  return (
    <section className="tool-detail-section">
      <span>{title}</span>
      <dl className="tool-kv-list">
        {entries.map(([key, item]) => <div key={key} className="tool-kv-row">
          <dt>{key.replaceAll("_", " ")}</dt>
          <dd>{displayValue(item)}</dd>
        </div>)}
      </dl>
    </section>
  );
}

function DockerDetails({ args, output }: { args?: Record<string, unknown>; output: unknown }) {
  const data = outputRecord(output);
  const verification = outputRecord(data?.verification);
  const checks = outputRecord(verification?.checks);
  const stdout = typeof data?.stdout === "string" ? data.stdout : "";
  const stderr = typeof data?.stderr === "string" ? data.stderr : "";
  const ok = typeof data?.ok === "boolean" ? data.ok : verification?.ok === true;
  const hasCodeOutput = Boolean(stdout.trim() || stderr.trim());
  const command = typeof args?.command === "string" ? args.command : typeof data?.command === "string" ? data.command : "";
  const commandParts = command.split(/&&|;|\|\|/).map((part) => part.trim()).filter((part) => part && !/^(?:cd|pwd)\b/.test(part));
  const syntaxOnly = commandParts.length > 0 && commandParts.every((part) =>
    /^(?:(?:sh|bash)\s+-n\b|python3?\s+-m\s+py_compile\b|node\s+--check\b)/.test(part),
  );
  const isStage = data && (Array.isArray(data.workspace_paths) || Array.isArray(data.staged_files));
  const isExport = data && typeof data.download_url === "string";
  return (
    <div className="docker-tool-details">
      {args && Boolean(command || args.container || args.files || args.filename) && (
        <section className="tool-detail-section">
          <span>Workspace action</span>
          {command && <pre className="tool-command">{command}</pre>}
          <KeyValueDetails title="Details" value={Object.fromEntries(Object.entries(args).filter(([key]) => key !== "command"))} />
        </section>
      )}
      {data && <section className="tool-detail-section">
        <span>Result</span>
        <div className="docker-result-badge" data-ok={ok}>
          <strong>{ok && syntaxOnly ? "Syntax valid" : ok ? "Command succeeded" : "Command failed"}</strong>
          {typeof data.exit_code === "number" && <small>Exit code {data.exit_code}{syntaxOnly ? " · syntax check only" : ""}</small>}
          {typeof data.error === "string" && <small>{data.error}</small>}
          {typeof data.summary === "string" && <small>{data.summary}</small>}
        </div>
        {isStage && <div className="docker-file-list">
          {(Array.isArray(data.workspace_paths) ? data.workspace_paths : data.staged_files as unknown[]).map((item, index) => <code key={`${String(item)}-${index}`}>{String(item)}</code>)}
        </div>}
        {isExport && <a className="docker-download-link" href={String(data.download_url)}>Download {String(data.filename ?? data.file_name ?? "verified file")}</a>}
        {checks && <div className="docker-check-list">
          {Object.entries(checks).map(([key, value]) => <span key={key} data-ok={value === true}>{value === true ? "✓" : value === false ? "×" : "•"} {key.replaceAll("_", " ")}</span>)}
        </div>}
        {stdout.trim() && <div className="tool-output-block"><b>Output</b><pre>{stdout.slice(0, 5000)}{stdout.length > 5000 ? "\n… output shortened" : ""}</pre></div>}
        {stderr.trim() && <div className="tool-output-block" data-error="true"><b>Error output</b><pre>{stderr.slice(-3000)}{stderr.length > 3000 ? "\n… earlier output omitted" : ""}</pre></div>}
        {!hasCodeOutput && !isStage && !isExport && !checks && <KeyValueDetails title="Details" value={Object.fromEntries(Object.entries(data).filter(([key]) => !["ok", "exit_code", "error", "summary"].includes(key)))} />}
      </section>}
      {!data && output !== undefined && <section className="tool-detail-section"><span>Result</span><pre>{pretty(output)}</pre></section>}
    </div>
  );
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
            {part.name.startsWith("docker_")
              ? <DockerDetails args={config.toolCalls.showArgs ? part.args : undefined} output={part.output} />
              : <>
                {config.toolCalls.showArgs && part.args && <KeyValueDetails title="Arguments" value={part.args} />}
                {part.output !== undefined && (outputRecord(part.output)
                  ? <KeyValueDetails title="Result" value={outputRecord(part.output)!} />
                  : <section className="tool-detail-section"><span>Result</span><pre>{pretty(part.output)}</pre></section>)}
              </>}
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
