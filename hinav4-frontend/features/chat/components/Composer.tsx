"use client";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Brain, ChevronRight, FileText, FileUp, Image as ImageIcon, Music2, Search, Send, Server, Square, X } from "lucide-react";
import type { Connection, Phase } from "../state";
import type { McpServerOption } from "../hooks/useMcpCatalog";

interface Props {
  phase: Phase; connection: Connection; agentCount: number | null;
  servers: McpServerOption[]; catalogLoading: boolean; catalogError: string;
  onSubmit: (text: string, thinking?: boolean, attachments?: string[]) => boolean; onStop: () => void;
  droppedFiles?: File[] | null; onDroppedFilesHandled?: () => void; dropNotice?: string; onDismissDropNotice?: () => void;
}

interface StagedAttachment { name: string; size: number; fingerprint: string; previewUrl?: string }

function formatFileSize(bytes: number) {
  if (bytes < 1000) return `${bytes} B`;
  if (bytes < 1_000_000) return `${(bytes / 1000).toFixed(0)} KB`;
  return `${(bytes / 1_000_000).toFixed(1)} MB`;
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
export function Composer({ phase, connection, agentCount, servers, catalogLoading, catalogError, onSubmit, onStop, droppedFiles, onDroppedFilesHandled, dropNotice, onDismissDropNotice }: Props) {
  const [text, setText] = useState("");
  const [caretPosition, setCaretPosition] = useState(0);
  const [activeServerIndex, setActiveServerIndex] = useState(0);
  const [dismissedMention, setDismissedMention] = useState<string | null>(null);
  const [fileStatus, setFileStatus] = useState("");
  const [thinking, setThinking] = useState(false);
  const [attachments, setAttachments] = useState<StagedAttachment[]>([]);
  const [webSearch, setWebSearch] = useState(false);
  const [imageSearch, setImageSearch] = useState(false);
  const [previewImage, setPreviewImage] = useState<string | null>(null);
  const attachmentsRef = useRef(attachments);
  const uploadingFilesRef = useRef(new Set<string>());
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
    attachmentsRef.current = attachments;
  }, [attachments]);

  useEffect(() => () => {
    for (const attachment of attachmentsRef.current) if (attachment.previewUrl) URL.revokeObjectURL(attachment.previewUrl);
  }, []);

  useEffect(() => {
    if (!previewImage) return;
    const closePreview = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopImmediatePropagation();
      setPreviewImage(null);
    };
    window.addEventListener("keydown", closePreview, true);
    return () => window.removeEventListener("keydown", closePreview, true);
  }, [previewImage]);

  const submit = () => {
    const t = text.trim() || (attachments.length ? `Work with the attached file${attachments.length > 1 ? "s" : ""}.` : "");
    if (!t || locked) return;
    const routedText = webSearch ? `@web-research ${t}` : imageSearch ? `@image-search ${t}` : t;
    if (onSubmit(routedText, thinking, attachments.map((attachment) => attachment.name))) {
      setText("");
      setFileStatus("");
      onDismissDropNotice?.();
      for (const attachment of attachments) if (attachment.previewUrl) URL.revokeObjectURL(attachment.previewUrl);
      setAttachments([]);
      setWebSearch(false);
      setImageSearch(false);
      if (ta.current) ta.current.style.height = "auto";
    }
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

  const uploadFile = useCallback(async (file?: File) => {
    if (!file) return;
    const fingerprint = `${file.name.toLocaleLowerCase()}\u0000${file.size}\u0000${file.lastModified}`;
    if (attachmentsRef.current.some((item) => item.fingerprint === fingerprint) || uploadingFilesRef.current.has(fingerprint)) return;
    uploadingFilesRef.current.add(fingerprint);
    setFileStatus(`Uploading ${file.name}…`);
    const form = new FormData();
    form.set("file", file);
    try {
      const response = await fetch("/api/uploads", { method: "POST", body: form });
      const result = await response.json() as { filename?: string; error?: string };
      if (!response.ok || !result.filename) throw new Error(result.error || "Could not upload file.");
      const isImage = file.type.startsWith("image/") || /\.(png|jpe?g|webp)$/i.test(file.name);
      const previewUrl = isImage ? URL.createObjectURL(file) : undefined;
      setAttachments((prev) => prev.some((item) => item.fingerprint === fingerprint)
        ? prev
        : [...prev, { name: result.filename!, size: file.size, fingerprint, previewUrl }]);
      setFileStatus(`Attached: ${result.filename}`);
      requestAnimationFrame(() => { ta.current?.focus(); });
    } catch (error) {
      setFileStatus(error instanceof Error ? error.message : "Could not upload file.");
    } finally {
      uploadingFilesRef.current.delete(fingerprint);
    }
  }, []);

  useEffect(() => {
    if (!droppedFiles?.length) return;
    let cancelled = false;
    void (async () => {
      for (const file of droppedFiles) await uploadFile(file);
      if (!cancelled) onDroppedFilesHandled?.();
    })();
    return () => { cancelled = true; };
  }, [droppedFiles, onDroppedFilesHandled, uploadFile]);

  const removeAttachment = (attachment: StagedAttachment) => {
    if (attachment.previewUrl) URL.revokeObjectURL(attachment.previewUrl);
    setAttachments((prev) => prev.filter((item) => item.name !== attachment.name));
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
    : connection !== "open" ? "Hina is offline. Your draft stays here while the app reconnects."
    : agentCount === 0 ? "The Python model host is offline. Your draft stays here until it reconnects."
    : agentCount === null ? "Checking the model connection…"
    : "Enter to send · Shift+Enter for a new line · @ for direct MCP tools · /clear and /config are commands.";

  return (
    <div className="composer">
      <div className="col">
        {attachments.length > 0 && (
          <div className="composer-attachments" aria-label="Attached files">
            {attachments.map((attachment) => attachment.previewUrl ? (
              <span key={attachment.name} className="composer-image-attachment">
                <button type="button" className="composer-image-preview" onClick={() => setPreviewImage(attachment.previewUrl!)} aria-label={`Preview ${attachment.name}`}>
                  <img src={attachment.previewUrl} alt={attachment.name} />
                </button>
                <span className="composer-image-name" title={attachment.name}>{attachment.name}</span>
                <button type="button" className="composer-remove-attachment" onClick={() => removeAttachment(attachment)} aria-label={`Remove ${attachment.name}`}><X size={13} /></button>
              </span>
            ) : (
              <span key={attachment.name} className="composer-attachment-chip" title={`${attachment.name} · ${formatFileSize(attachment.size)}`}>
                <FileText size={15} aria-hidden />
                <span className="composer-file-copy"><strong>{attachment.name}</strong><small>{attachment.name.split(".").pop()?.toUpperCase()} · {formatFileSize(attachment.size)}</small></span>
                <button type="button" onClick={() => removeAttachment(attachment)} aria-label={`Remove ${attachment.name}`}><X size={13} /></button>
              </span>
            ))}
          </div>
        )}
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
          <input
            ref={fileInput}
            type="file"
            accept=".pdf,.md,.txt,.csv,.json,.py,.js,.jsx,.ts,.tsx,.html,.htm,.css,.sh,.go,.rs,.c,.cpp,.h,.java,.sql,.yaml,.yml,.xml,.docx,.xlsx,.pptx,.zip,.png,.jpg,.jpeg,.webp"
            hidden
            multiple
            onChange={(event) => { for (const file of Array.from(event.currentTarget.files ?? [])) void uploadFile(file); event.currentTarget.value = ""; }}
          />
          {!locked && (
            <button
              type="button"
              className="btn-think"
              data-active={thinking}
              aria-pressed={thinking}
              onClick={() => setThinking((v) => !v)}
              aria-label="Toggle private deep reasoning"
              title="Use deeper private reasoning. Hina shows concise progress and tool activity separately from its final answer."
            >
              <Brain size={16} />
              <span>Deep think</span>
            </button>
          )}
          {!locked && <div className="composer-toolbar" role="toolbar" aria-label="Message tools">
            <button type="button" className="btn-upload" onClick={() => fileInput.current?.click()} aria-label="Attach files" title="Attach files, images, code, documents, or data"><FileUp size={16} /></button>
            {servers.some((server) => server.name === "web-research" && server.enabled && server.direct) && <button type="button" className="composer-mode-pill" data-active={webSearch} aria-pressed={webSearch} onClick={() => { setWebSearch((value) => !value); setImageSearch(false); }} title="Route this request to web research"><Search size={14} /><span>Web</span></button>}
            {servers.some((server) => server.name === "image-search" && server.enabled && server.direct) && <button type="button" className="composer-mode-pill" data-active={imageSearch} aria-pressed={imageSearch} onClick={() => { setImageSearch((value) => !value); setWebSearch(false); }} title="Search for images"><ImageIcon size={14} /><span>Images</span></button>}
          </div>}
          {locked
            ? <button type="button" className="btn-stop" onClick={onStop} aria-label="Stop"><Square size={15} fill="currentColor" /></button>
            : <button type="button" className="btn-send" onClick={submit} disabled={(!text.trim() && attachments.length === 0) || connection !== "open" || agentCount === 0} aria-label="Send" title={connection !== "open" ? "Waiting for Hina to reconnect" : agentCount === 0 ? "Waiting for the model host" : "Send message"}><Send size={16} /></button>}
        </div>
        <p className="hint" data-warn={phase === "stalled" || Boolean(dropNotice)}>{dropNotice || fileStatus || hint}</p>
      </div>
      {previewImage && <div className="composer-image-lightbox" role="dialog" aria-modal="true" aria-label="Image preview" onKeyDown={(event) => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setPreviewImage(null); } }}>
        <button type="button" className="composer-image-backdrop" aria-label="Close image preview" onClick={() => setPreviewImage(null)} />
        <div className="composer-image-dialog"><button type="button" className="composer-image-close" onClick={() => setPreviewImage(null)} aria-label="Close image preview"><X size={18} /></button><img src={previewImage} alt="Attached image preview" /></div>
      </div>}
    </div>
  );
}
