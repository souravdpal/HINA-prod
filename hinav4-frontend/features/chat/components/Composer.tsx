"use client";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ChevronRight, FileUp, Image as ImageIcon, Music2, Search, Send, Server, Square } from "lucide-react";
import type { Connection, Phase } from "../state";

interface McpServerOption {
  name: string;
  label: string;
  description: string;
  hint: string;
  enabled: boolean;
  direct: boolean;
}

interface McpServerCatalog {
  servers: McpServerOption[];
}

interface Props {
  phase: Phase; connection: Connection;
  onSubmit: (text: string) => boolean; onStop: () => void;
}

function getMention(text: string, cursor: number) {
  const beforeCursor = text.slice(0, cursor);
  const start = beforeCursor.lastIndexOf("@");
  if (start < 0 || (start > 0 && !/\s/.test(beforeCursor[start - 1]))) return null;

  const query = beforeCursor.slice(start + 1);
  if (/\s/.test(query)) return null;
  return { start, query, key: `${start}:${query.toLowerCase()}` };
}

/** Locked while phase != idle. Only a frame with done:true (reducer -> idle) unlocks it. */
export function Composer({ phase, connection, onSubmit, onStop }: Props) {
  const [text, setText] = useState("");
  const [caretPosition, setCaretPosition] = useState(0);
  const [activeServerIndex, setActiveServerIndex] = useState(0);
  const [dismissedMention, setDismissedMention] = useState<string | null>(null);
  const [servers, setServers] = useState<McpServerOption[]>([]);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState("");
  const [fileStatus, setFileStatus] = useState("");
  const ta = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const locked = phase !== "idle";
  const mention = getMention(text, caretPosition);
  const showPicker = Boolean(mention && mention.key !== dismissedMention && !locked);
  const serverList = Array.isArray(servers) ? servers : [];
  const matchingServers = mention
    ? serverList.filter((server) => `${server.name} ${server.label}`.toLowerCase().includes(mention.query.toLowerCase()))
    : [];
  const selectableServers = matchingServers.filter((server) => server.enabled && server.direct);
  const selectedServerIndex = Math.min(activeServerIndex, Math.max(0, selectableServers.length - 1));

  useEffect(() => {
    let active = true;
    fetch("/api/mcp-servers")
      .then(async (response) => {
        if (!response.ok) throw new Error(`Could not load MCP servers (${response.status}).`);
        return await response.json() as McpServerCatalog;
      })
      .then((catalog) => {
        if (active) setServers(Array.isArray(catalog?.servers) ? catalog.servers : []);
      })
      .catch((error: unknown) => {
        if (active) setCatalogError(error instanceof Error ? error.message : "Could not load MCP servers.");
      })
      .finally(() => {
        if (active) setCatalogLoading(false);
      });
    return () => { active = false; };
  }, []);

  const submit = () => {
    const t = text.trim();
    if (!t || locked) return;
    if (onSubmit(t)) { setText(""); setFileStatus(""); if (ta.current) ta.current.style.height = "auto"; }
  };

  const chooseServer = (server: McpServerOption) => {
    if (!mention || !server.enabled || !server.direct) return;
    const cursor = ta.current?.selectionStart ?? text.length;
    const next = `${text.slice(0, mention.start)}@${server.name} ${text.slice(cursor)}`;
    const nextCursor = mention.start + server.name.length + 2;
    setText(next);
    setCaretPosition(nextCursor);
    setDismissedMention(null);
    requestAnimationFrame(() => {
      ta.current?.focus();
      ta.current?.setSelectionRange(nextCursor, nextCursor);
    });
  };

  const uploadPdf = async (file?: File) => {
    if (!file) return;
    setFileStatus("Uploading PDF…");
    const form = new FormData();
    form.set("file", file);
    try {
      const response = await fetch("/api/uploads", { method: "POST", body: form });
      const result = await response.json() as { filename?: string; error?: string };
      if (!response.ok || !result.filename) throw new Error(result.error || "Could not upload PDF.");
      const prompt = `Read and summarize the uploaded PDF ${result.filename}`;
      setText(prompt);
      setCaretPosition(prompt.length);
      setFileStatus(`PDF ready: ${result.filename}`);
      requestAnimationFrame(() => { ta.current?.focus(); ta.current?.setSelectionRange(prompt.length, prompt.length); });
    } catch (error) {
      setFileStatus(error instanceof Error ? error.message : "Could not upload PDF.");
    }
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (showPicker && selectableServers.length > 0) {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        setActiveServerIndex((index) => (index + 1) % selectableServers.length);
        return;
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        setActiveServerIndex((index) => (index - 1 + selectableServers.length) % selectableServers.length);
        return;
      }
      if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
        event.preventDefault();
        chooseServer(selectableServers[selectedServerIndex]);
        return;
      }
    }

    if (event.key === "Escape" && showPicker && mention) {
      setDismissedMention(mention.key);
      return;
    }
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  };

  const hint =
    phase === "stalled" ? "This is taking longer than usual. You can wait or stop and try again."
    : phase === "streaming" ? "Hina is working on your request…"
    : connection !== "open" ? "Reconnecting to the server…"
    : "Enter to send · Shift+Enter for a new line · @ for direct MCP tools · /clear and /config are commands.";

  return (
    <div className="composer">
      <div className="col">
        <div className="composer-box" data-locked={locked}>
          {showPicker && (
            <div className="mcp-picker" id="mcp-server-options" role="listbox" aria-label="MCP servers">
              <div className="mcp-picker-head">
                <span>Run a server directly</span>
                <kbd>↑↓ · Enter</kbd>
              </div>
              {catalogLoading && <p className="mcp-picker-message">Loading configured servers…</p>}
              {catalogError && <p className="mcp-picker-message mcp-picker-error" role="alert">{catalogError}</p>}
              {!catalogLoading && !catalogError && matchingServers.length === 0 && (
                <p className="mcp-picker-message">No matching MCP server.</p>
              )}
              {matchingServers.map((server) => {
                const Icon = server.name === "music"
                  ? Music2
                  : server.name === "web-research"
                    ? Search
                    : server.name === "image-search"
                      ? ImageIcon
                      : Server;
                const available = server.enabled && server.direct;
                return (
                  <button
                    type="button"
                    role="option"
                    id={`mcp-option-${server.name}`}
                    key={server.name}
                    aria-selected={server.name === selectableServers[selectedServerIndex]?.name}
                    disabled={!available}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => chooseServer(server)}
                  >
                    <span className="mcp-option-icon"><Icon size={16} aria-hidden /></span>
                    <span className="mcp-option-copy">
                      <strong>{server.label}</strong>
                      <small>{server.description}</small>
                      {available && <small className="mcp-option-hint">{server.hint}</small>}
                    </span>
                    <span className="mcp-option-status">
                      {!server.enabled ? "Disabled" : available ? "Direct" : "Internal"}
                    </span>
                    {available && <ChevronRight size={15} aria-hidden />}
                  </button>
                );
              })}
            </div>
          )}
          <textarea
            ref={ta} rows={1} value={text} disabled={locked}
            role="combobox" aria-autocomplete="list" aria-expanded={showPicker}
            aria-controls={showPicker ? "mcp-server-options" : undefined}
            aria-activedescendant={showPicker && selectableServers.length ? `mcp-option-${selectableServers[selectedServerIndex].name}` : undefined}
            placeholder={locked ? "Model is working…" : "Message the model"}
            onChange={(e) => {
              setText(e.target.value);
              setCaretPosition(e.currentTarget.selectionStart);
              setDismissedMention(null);
              setActiveServerIndex(0);
              e.currentTarget.style.height = "auto";
              e.currentTarget.style.height = Math.min(e.currentTarget.scrollHeight, 200) + "px";
            }}
            onClick={(e) => setCaretPosition(e.currentTarget.selectionStart)}
            onKeyUp={(e) => setCaretPosition(e.currentTarget.selectionStart)}
            onKeyDown={handleKeyDown}
          />
          <input ref={fileInput} type="file" accept="application/pdf,.pdf" hidden onChange={(event) => { void uploadPdf(event.currentTarget.files?.[0]); event.currentTarget.value = ""; }} />
          {!locked && <button type="button" className="btn-upload" onClick={() => fileInput.current?.click()} aria-label="Upload PDF" title="Upload PDF"><FileUp size={16} /></button>}
          {locked
            ? <button type="button" className="btn-stop" onClick={onStop} aria-label="Stop"><Square size={15} fill="currentColor" /></button>
            : <button type="button" className="btn-send" onClick={submit} disabled={!text.trim()} aria-label="Send"><Send size={16} /></button>}
        </div>
        <p className="hint" data-warn={phase === "stalled"}>{fileStatus || hint}</p>
      </div>
    </div>
  );
}
