"use client";
import { useCallback, useEffect, useRef, useState, type CSSProperties, type DragEvent, type PointerEvent, type KeyboardEvent } from "react";
import Link from "next/link";
import { Bot, ChevronDown, Cloud, Image as ImageIcon, MessageSquare, Moon, PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen, Pencil, Pin, PinOff, Plus, Search, Settings2, Sparkles, Sun, Trash2, Wifi, WifiOff, X } from "lucide-react";
import { CanvasProvider, useCanvas } from "../canvas-context";
import { ConfigProvider, useModelConfig } from "../config-context";
import { useChat } from "../hooks/useChat";
import { useChatHistory, type SavedChat } from "../hooks/useChatHistory";
import { useMcpCatalog } from "../hooks/useMcpCatalog";
import { useTheme } from "../theme-context";
import { MusicNowPlaying } from "./MusicNowPlaying";
import { MusicRecommendations } from "./MusicRecommendations";
import "../styles/chat.css";
import "../styles/workspace.css";
import { CanvasPanel } from "./CanvasPanel";
import { Composer } from "./Composer";
import { FeatureMaker } from "./FeatureMaker";
import { MessageList } from "./MessageList";

type SidebarMode = "expanded" | "compact" | "hidden";
const SIDEBAR_PREFERENCES_KEY = "hina-sidebar-preferences";
const PINNED_CHATS_KEY = "hina-pinned-chats";
const clampSidebarWidth = (width: number) => Math.max(232, Math.min(368, width));
const fileExtensions = new Set(["pdf", "md", "txt", "csv", "json", "py", "js", "jsx", "ts", "tsx", "html", "htm", "css", "sh", "go", "rs", "c", "cpp", "h", "java", "sql", "yaml", "yml", "xml", "docx", "xlsx", "pptx", "zip", "png", "jpg", "jpeg", "webp"]);

function historyPeriod(item: SavedChat, now: Date) {
  const updated = new Date(item.updatedAt);
  if (updated.toDateString() === now.toDateString()) return "Today";
  const yesterday = new Date(now);
  yesterday.setDate(yesterday.getDate() - 1);
  if (updated.toDateString() === yesterday.toDateString()) return "Yesterday";
  if (now.getTime() - item.updatedAt <= 30 * 24 * 60 * 60 * 1000) return "Previous 30 days";
  return "Older";
}

export default function ChatPage() {
  return (
    <ConfigProvider>
      <CanvasProvider>
        <Shell />
      </CanvasProvider>
    </ConfigProvider>
  );
}

function Shell() {
  const { config } = useModelConfig();
  const { doc } = useCanvas();
  const chat = useChat(config);
  const { clear, restore, send, stop } = chat;
  const { theme, toggleTheme } = useTheme();
  const setAgentCount = chat.setAgentCount;
  const history = useChatHistory(chat.state.messages, chat.restore);
  const catalog = useMcpCatalog();
  const [maker, setMaker] = useState(false);
  const [sidebarMode, setSidebarMode] = useState<SidebarMode>("expanded");
  const [sidebarWidth, setSidebarWidth] = useState(260);
  const [sidebarResizing, setSidebarResizing] = useState(false);
  const [canvasWidth, setCanvasWidth] = useState("45%");
  const [canvasResizing, setCanvasResizing] = useState(false);
  const [hiddenCanvasDocId, setHiddenCanvasDocId] = useState<string | null>(null);
  const canvasVisible = Boolean(doc && hiddenCanvasDocId !== doc.id);
  const setCanvasVisible = useCallback((visible: boolean) => {
    if (doc) setHiddenCanvasDocId(visible ? null : doc.id);
  }, [doc]);
  const [sidebarPreferencesLoaded, setSidebarPreferencesLoaded] = useState(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [historySearch, setHistorySearch] = useState("");
  const [historyLimit, setHistoryLimit] = useState(2);
  const [historyNow, setHistoryNow] = useState<Date | null>(null);
  const [pinnedChatIds, setPinnedChatIds] = useState<string[]>([]);
  const [droppedFiles, setDroppedFiles] = useState<File[] | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [dropNotice, setDropNotice] = useState("");
  const dragDepth = useRef(0);
  const { phase, connection, messages } = chat.state;
  const activeChatId = history.activeId;
  const startNewHistory = history.startNew;

  const handleDroppedFiles = useCallback(() => setDroppedFiles(null), []);
  const dismissDropNotice = useCallback(() => setDropNotice(""), []);
  const copyAssistantText = useCallback((text: string) => {
    void navigator.clipboard.writeText(text).catch(() => undefined);
  }, []);
  const regenerateAssistant = useCallback((index: number, prompt: string, attachments?: string[]) => {
    if (phase !== "idle" || !prompt) return;
    restore(messages.slice(0, index));
    send(prompt, activeChatId, false, attachments ?? []);
  }, [phase, restore, send, messages, activeChatId]);
  const branchConversation = useCallback((index: number) => {
    startNewHistory();
    restore(messages.slice(0, index + 1));
  }, [startNewHistory, restore, messages]);

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      try {
        const raw = window.localStorage.getItem(SIDEBAR_PREFERENCES_KEY);
        if (raw) {
          const saved = JSON.parse(raw) as { mode?: SidebarMode; width?: number };
          if (saved.mode === "expanded" || saved.mode === "compact" || saved.mode === "hidden") setSidebarMode(saved.mode);
          if (typeof saved.width === "number" && Number.isFinite(saved.width)) setSidebarWidth(clampSidebarWidth(saved.width));
        }
      } catch {
        // Sidebar preferences are optional; use the comfortable defaults.
      }
      setSidebarPreferencesLoaded(true);
    });
    return () => window.cancelAnimationFrame(frame);
  }, []);

  useEffect(() => {
    if (!sidebarPreferencesLoaded) return;
    try {
      window.localStorage.setItem(SIDEBAR_PREFERENCES_KEY, JSON.stringify({ mode: sidebarMode, width: sidebarWidth }));
    } catch {
      // The sidebar remains fully usable when browser storage is unavailable.
    }
  }, [sidebarMode, sidebarWidth, sidebarPreferencesLoaded]);

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      try {
        const savedPins: unknown = JSON.parse(window.localStorage.getItem(PINNED_CHATS_KEY) ?? "[]");
        if (Array.isArray(savedPins)) setPinnedChatIds(savedPins.filter((item): item is string => typeof item === "string"));
      } catch {
        // Theme and pin preferences are optional.
      }
    });
    return () => window.cancelAnimationFrame(frame);
  }, []);

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => setHistoryNow(new Date()));
    return () => window.cancelAnimationFrame(frame);
  }, []);

  useEffect(() => {
    if (connection !== "open") return;

    let active = true;
    const refreshAgentStatus = async () => {
      try {
        const response = await fetch("/api/chat-status", { cache: "no-store", signal: AbortSignal.timeout(1800) });
        const health = await response.json() as { agentCount?: unknown };
        if (active) setAgentCount(typeof health.agentCount === "number" ? health.agentCount : null);
      } catch {
        if (active) setAgentCount(null);
      }
    };

    void refreshAgentStatus();
    const timer = window.setInterval(() => { void refreshAgentStatus(); }, 3500);
    return () => { active = false; window.clearInterval(timer); };
  }, [connection, setAgentCount]);

  const startNewChat = useCallback(() => {
    if (phase !== "idle") stop();
    clear();
    startNewHistory();
    setMobileSidebarOpen(false);
  }, [phase, stop, clear, startNewHistory]);

  const submit = (text: string, thinking = false, attachments: string[] = []) => {
    if (text === "/clear") { startNewChat(); return true; }
    if (text === "/config") { setMaker(true); return true; }
    return chat.send(text, history.activeId, thinking, attachments);
  };

  const filteredHistory = history.items.filter((item) => item.title.toLowerCase().includes(historySearch.trim().toLowerCase()));
  const pinnedHistory = filteredHistory.filter((item) => pinnedChatIds.includes(item.id));
  const recentHistory = filteredHistory.filter((item) => !pinnedChatIds.includes(item.id));
  const visibleHistory = historySearch.trim() ? filteredHistory : [...pinnedHistory, ...recentHistory.slice(0, historyLimit)];
  const hasMoreHistory = !historySearch.trim() && recentHistory.length > historyLimit;
  const historyGroups = historyNow ? ["Pinned", "Today", "Yesterday", "Previous 30 days", "Older"].map((label) => ({
    label,
    items: visibleHistory.filter((item) => label === "Pinned" ? pinnedChatIds.includes(item.id) : !pinnedChatIds.includes(item.id) && historyPeriod(item, historyNow) === label),
  })).filter((group) => group.items.length > 0) : [];
  const isReady = connection === "open" && chat.state.agentCount !== null && chat.state.agentCount > 0;
  const modelStatusLabel = connection === "connecting"
    ? "Connecting…"
    : connection === "closed"
      ? "Gateway offline"
      : chat.state.agentCount === null
        ? "Checking model…"
        : chat.state.agentCount > 0
          ? "Ready to chat"
          : "Model offline";
  const sidebarStyle = { "--sidebar-width": sidebarMode === "compact" ? "64px" : `${sidebarWidth}px`, "--canvas-width": canvasWidth } as CSSProperties;
  const canvasWidthValue = canvasWidth.endsWith("%")
    ? Math.round((typeof window === "undefined" ? 1200 : window.innerWidth) * 0.45)
    : Number.parseInt(canvasWidth, 10) || 520;
  const resizeSidebar = (event: PointerEvent<HTMLDivElement>) => {
    if (event.buttons !== 1) return;
    setSidebarWidth(clampSidebarWidth(event.clientX));
  };
  const resizeSidebarByKeyboard = (event: KeyboardEvent<HTMLDivElement>) => {
    const delta = event.key === "ArrowRight" ? 16 : event.key === "ArrowLeft" ? -16 : 0;
    if (!delta) return;
    event.preventDefault();
    setSidebarWidth((width) => clampSidebarWidth(width + delta));
  };
  const resizeCanvas = (event: PointerEvent<HTMLDivElement>) => {
    if (event.buttons !== 1) return;
    const leftRail = sidebarMode === "expanded" ? sidebarWidth + 6 : sidebarMode === "compact" ? 64 : 0;
    const max = Math.max(360, Math.min(760, window.innerWidth - leftRail - 420 - 12));
    setCanvasWidth(`${Math.round(Math.max(360, Math.min(max, window.innerWidth - event.clientX)))}px`);
  };
  const resizeCanvasByKeyboard = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const leftRail = sidebarMode === "expanded" ? sidebarWidth + 6 : sidebarMode === "compact" ? 64 : 0;
    const max = Math.max(360, Math.min(760, window.innerWidth - leftRail - 420 - 12));
    const current = canvasWidth.endsWith("%") ? window.innerWidth * 0.45 : Number.parseInt(canvasWidth, 10) || 520;
    const delta = event.key === "ArrowLeft" ? 16 : -16;
    setCanvasWidth(`${Math.round(Math.max(360, Math.min(max, current + delta)))}px`);
  };
  const handleDragEnter = (event: DragEvent<HTMLDivElement>) => {
    if (!Array.from(event.dataTransfer.types).includes("Files")) return;
    event.preventDefault();
    dragDepth.current += 1;
    setDragActive(true);
  };
  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    if (!Array.from(event.dataTransfer.types).includes("Files")) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  };
  const handleDragLeave = (event: DragEvent<HTMLDivElement>) => {
    if (!Array.from(event.dataTransfer.types).includes("Files")) return;
    event.preventDefault();
    dragDepth.current = Math.max(0, dragDepth.current - 1);
    if (dragDepth.current === 0) setDragActive(false);
  };
  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    if (!Array.from(event.dataTransfer.types).includes("Files")) return;
    event.preventDefault();
    dragDepth.current = 0;
    setDragActive(false);
    const files = Array.from(event.dataTransfer.files);
    const accepted = files.filter((file) => fileExtensions.has(file.name.split(".").pop()?.toLowerCase() ?? ""));
    setDropNotice(files.length > accepted.length ? `${files.length - accepted.length} unsupported file${files.length - accepted.length === 1 ? " was" : "s were"} skipped.` : "");
    if (accepted.length) setDroppedFiles(accepted);
  };

  useEffect(() => {
    const onShortcut = (event: globalThis.KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey)) return;
      const key = event.key.toLowerCase();
      if (key === "k") { event.preventDefault(); startNewChat(); }
      else if (key === "b") {
        event.preventDefault();
        setSidebarMode((mode) => mode === "expanded" ? "compact" : "expanded");
        setMobileSidebarOpen(false);
      } else if (event.key === "\\") {
        event.preventDefault();
        if (doc && config.features.canvas) setCanvasVisible(!canvasVisible);
      }
    };
    const onEscape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (phase !== "idle") { event.preventDefault(); stop(); }
      else if (maker) { event.preventDefault(); setMaker(false); }
      else if (mobileSidebarOpen) { event.preventDefault(); setMobileSidebarOpen(false); }
      else if (doc && canvasVisible) { event.preventDefault(); setCanvasVisible(false); }
    };
    window.addEventListener("keydown", onShortcut);
    window.addEventListener("keydown", onEscape);
    return () => {
      window.removeEventListener("keydown", onShortcut);
      window.removeEventListener("keydown", onEscape);
    };
  }, [startNewChat, doc, config.features.canvas, phase, stop, maker, mobileSidebarOpen, canvasVisible, setCanvasVisible]);

  const togglePin = (id: string) => {
    const next = pinnedChatIds.includes(id) ? pinnedChatIds.filter((item) => item !== id) : [id, ...pinnedChatIds];
    setPinnedChatIds(next);
    try { window.localStorage.setItem(PINNED_CHATS_KEY, JSON.stringify(next)); } catch { /* Pinning remains available in this session. */ }
  };
  const renameChat = (item: SavedChat) => {
    const nextTitle = window.prompt("Rename conversation", item.title);
    if (nextTitle !== null) history.rename(item.id, nextTitle);
  };
  const deleteChat = (item: SavedChat) => {
    if (!window.confirm(`Delete “${item.title}” from recent chats?`)) return;
    history.remove(item.id);
    if (item.id === history.activeId) {
      chat.clear();
      history.startNew();
    }
    const nextPins = pinnedChatIds.filter((id) => id !== item.id);
    setPinnedChatIds(nextPins);
    try { window.localStorage.setItem(PINNED_CHATS_KEY, JSON.stringify(nextPins)); } catch { /* The saved conversation has still been removed in memory. */ }
  };
  return (
    <div
      className="chat-root"
      data-canvas={Boolean(doc && config.features.canvas && canvasVisible)}
      data-sidebar={sidebarMode}
      data-mobile-open={mobileSidebarOpen}
      data-resizing={sidebarResizing}
      data-canvas-resizing={canvasResizing}
      data-theme={theme}
      style={sidebarStyle}
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      {mobileSidebarOpen && <button type="button" className="sidebar-scrim" aria-label="Close navigation" onClick={() => setMobileSidebarOpen(false)} />}
      <aside className="sidebar" data-mode={sidebarMode} aria-label="Workspace navigation">
        <div className="sidebar-brand">
          <span className="brand-symbol"><Sparkles size={18} aria-hidden /></span>
          <span className="sidebar-brand-copy"><strong>Hina</strong><small>AI workspace</small></span>
          <span className="sidebar-brand-actions">
            <button
              type="button"
              className="sidebar-icon-button sidebar-compact-toggle"
              onClick={() => setSidebarMode(sidebarMode === "compact" ? "expanded" : "compact")}
              aria-label={sidebarMode === "compact" ? "Expand navigation" : "Make navigation compact"}
              title={sidebarMode === "compact" ? "Expand navigation" : "Make navigation compact"}
            >
              {sidebarMode === "compact" ? <PanelLeftOpen size={16} aria-hidden /> : <PanelLeftClose size={16} aria-hidden />}
            </button>
            <button type="button" className="sidebar-icon-button sidebar-hide-toggle" onClick={() => { setSidebarMode("hidden"); setMobileSidebarOpen(false); }} aria-label="Hide navigation" title="Hide navigation">
              <X size={16} aria-hidden />
            </button>
          </span>
        </div>
        <div className="sidebar-primary-actions">
          <button type="button" className="sidebar-new" onClick={startNewChat} title="New chat (Ctrl/⌘ K)">
            <Plus size={17} aria-hidden />
            <span><strong>New thread</strong><kbd>Ctrl/⌘ K</kbd></span>
          </button>
          <Link href="/cloud" className="sidebar-cloud" title="Open Hina Cloud (Artifacts & Files)">
            <Cloud size={17} aria-hidden />
            <span>Cloud</span>
          </Link>
        </div>
        <div
          className="sidebar-scroll-area"
          onScroll={(event) => {
            if (!hasMoreHistory) return;
            const el = event.currentTarget;
            if (el.scrollTop + el.clientHeight >= el.scrollHeight - 24) {
              setHistoryLimit((n) => n + 4);
            }
          }}
        >
          {history.items.length > 0 && (
            <section className="chat-history" aria-label="Recent chats">
              <div className="sidebar-section-heading">
                <div className="sidebar-section-label">Recent chats</div>
                <span>{history.items.length}</span>
              </div>
              <div className="sidebar-history-search">
                <Search size={14} aria-hidden />
                <input type="search" value={historySearch} onChange={(event) => setHistorySearch(event.currentTarget.value)} placeholder="Search threads" aria-label="Search recent chats" />
                {historySearch && <button type="button" aria-label="Clear chat search" onClick={() => setHistorySearch("")}><X size={12} aria-hidden /></button>}
              </div>
              <div
                className="chat-history-list"
                data-expanded={historyLimit > 2 || Boolean(historySearch.trim())}
                onScroll={(event) => {
                  if (!hasMoreHistory) return;
                  const el = event.currentTarget;
                  if (el.scrollTop + el.clientHeight >= el.scrollHeight - 12) {
                    setHistoryLimit((n) => n + 4);
                  }
                }}
              >
                {historyGroups.map((group) => <section className="history-group" key={group.label} aria-label={group.label}>
                  <div className="history-group-title">{group.label}</div>
                  {group.items.map((item) => <div className="history-entry" key={item.id} data-active={item.id === history.activeId}>
                    <button
                      type="button"
                      className="history-open-button"
                      aria-current={item.id === history.activeId ? "page" : undefined}
                      disabled={phase !== "idle"}
                      title={item.title}
                      onClick={() => { history.open(item); setMobileSidebarOpen(false); }}
                    >
                      {pinnedChatIds.includes(item.id) ? <Pin size={14} aria-hidden /> : <MessageSquare size={14} aria-hidden />}
                      <span>{item.title}</span>
                    </button>
                    <span className="history-entry-actions">
                      <button type="button" disabled={phase !== "idle"} aria-label={pinnedChatIds.includes(item.id) ? "Unpin conversation" : "Pin conversation"} title={pinnedChatIds.includes(item.id) ? "Unpin" : "Pin"} onClick={() => togglePin(item.id)}>{pinnedChatIds.includes(item.id) ? <PinOff size={13} /> : <Pin size={13} />}</button>
                      <button type="button" disabled={phase !== "idle"} aria-label={`Rename ${item.title}`} title="Rename" onClick={() => renameChat(item)}><Pencil size={13} /></button>
                      <button type="button" disabled={phase !== "idle"} aria-label={`Delete ${item.title}`} title="Delete" onClick={() => deleteChat(item)}><Trash2 size={13} /></button>
                    </span>
                  </div>)}
                </section>)}
                {visibleHistory.length === 0 && <p className="sidebar-history-empty">No chats match that search.</p>}
              </div>
              {hasMoreHistory && (
                <button
                  type="button"
                  className="sidebar-history-more"
                  onClick={() => setHistoryLimit((n) => n + 4)}
                >
                  Show {Math.min(4, recentHistory.length - historyLimit)} more ({recentHistory.length - historyLimit} older)
                </button>
              )}
            </section>
          )}
          <MusicRecommendations
            tracks={chat.state.musicRecommendations}
            disabled={connection !== "open" || chat.state.agentCount === 0}
            pending={chat.state.musicControlPending}
            onPlay={(videoId) => chat.controlMusic("play", videoId)}
            searchResults={chat.state.musicSearchResults}
            searchPending={chat.state.musicSearchPending}
            searchHasMore={chat.state.musicSearchHasMore}
            searchError={chat.state.musicSearchError}
            onSearch={chat.searchMusic}
            recommendationsHasMore={chat.state.musicRecommendationsHasMore}
            recommendationsPending={chat.state.musicRecommendationsPending}
            onLoadMoreRecommendations={chat.loadMoreRecommendations}
          />
        </div>
        <div className="sidebar-spacer" />
        <div className="sidebar-account" title={config.name}>
          <span className="sidebar-avatar"><Bot size={17} aria-hidden /></span>
          <span><strong>Personal workspace</strong><small>{config.name} · {modelStatusLabel}</small></span>
          <span className="sidebar-online" data-state={isReady ? "open" : connection} aria-hidden />
        </div>
      </aside>
      {sidebarMode === "expanded" && <div className="sidebar-resize-handle" role="separator" aria-label="Resize navigation sidebar" aria-orientation="vertical" aria-valuemin={232} aria-valuemax={368} aria-valuenow={sidebarWidth} aria-valuetext={`${sidebarWidth} pixels`} tabIndex={0} onPointerDown={(event) => { setSidebarResizing(true); event.currentTarget.setPointerCapture(event.pointerId); resizeSidebar(event); }} onPointerMove={resizeSidebar} onPointerUp={() => setSidebarResizing(false)} onPointerCancel={() => setSidebarResizing(false)} onKeyDown={resizeSidebarByKeyboard} />}
      <main className="main">
        <header className="top">
          <button type="button" className="top-sidebar-mobile" onClick={() => { setSidebarMode("expanded"); setMobileSidebarOpen(true); }} aria-label="Open navigation" title="Open navigation"><PanelLeftOpen size={18} aria-hidden /></button>
          {sidebarMode === "hidden" && <button type="button" className="top-sidebar-reopen" onClick={() => setSidebarMode("expanded")} aria-label="Show navigation" title="Show navigation"><PanelLeftOpen size={18} aria-hidden /></button>}
          <div className="top-title">
            <strong>{messages.length ? "Conversation" : "New conversation"}</strong>
            <span>Workspace</span>
          </div>
          <button type="button" className="top-model-select" onClick={() => setMaker(true)} aria-label={`Open Hina profile settings. Current profile: ${config.name}`} title="Hina profile settings">
            <span className="top-model-mark"><Bot size={15} aria-hidden /></span><span>{config.name}</span><ChevronDown size={14} aria-hidden />
          </button>
          <div className="conn-group" aria-live="polite" aria-atomic="true">
            <span className="conn" data-state={connection} data-ready={isReady}>
              {isReady ? <Wifi size={14} aria-hidden /> : <WifiOff size={14} aria-hidden />}
              {connection === "connecting" ? "Connecting…" : connection === "closed" ? "Offline" : chat.state.agentCount === null ? "Checking model…" : chat.state.agentCount > 0 ? "Ready" : "Model offline"}
            </span>
            {chat.state.agentCount !== null && chat.state.agentCount > 0 && <span className="agent-count">{chat.state.agentCount} agent{chat.state.agentCount === 1 ? "" : "s"}</span>}
            {connection === "closed" && <button type="button" className="conn-retry" onClick={chat.reconnect}>Reconnect</button>}
            {connection === "open" && chat.state.agentCount === 0 && <span className="conn-note">Start the Python model host</span>}
          </div>
          <span className="spacer" />
          <Link href="/cloud" className="top-cloud-link" aria-label="Hina Cloud" title="Hina Cloud (Artifacts & Files)"><Cloud size={16} /><span>Cloud</span></Link>
          {doc && config.features.canvas && <button type="button" className="canvas-toggle" onClick={() => setCanvasVisible(!canvasVisible)} aria-label={canvasVisible ? "Hide artifact workspace" : "Show artifact workspace"} aria-pressed={canvasVisible} title="Toggle artifact workspace">{canvasVisible ? <PanelRightClose size={17} /> : <PanelRightOpen size={17} />}</button>}
          <button type="button" onClick={toggleTheme} aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`} title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}>{theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}</button>
          <button type="button" onClick={() => setMaker((v) => !v)} aria-label="Workspace settings" title="Workspace settings"><Settings2 size={17} /></button>
        </header>
        <MessageList
          messages={messages}
          phase={phase}
          musicPlayback={chat.state.musicPlayback}
          onSuggestion={(prompt) => chat.send(prompt, history.activeId)}
          onCopy={copyAssistantText}
          onRegenerate={regenerateAssistant}
          onBranch={branchConversation}
          onQuestionAnswer={chat.answerQuestion}
        />
        <div className="music-dock">
          <MusicNowPlaying
            playback={chat.state.musicPlayback}
            disabled={connection !== "open" || chat.state.agentCount === 0}
            pending={chat.state.musicControlPending}
            controlError={chat.state.musicControlError}
            onControl={chat.controlMusic}
            reportMusicState={chat.reportMusicState}
          />
        </div>
        <Composer
          phase={phase} connection={connection} agentCount={chat.state.agentCount}
          servers={catalog.servers} catalogLoading={catalog.loading} catalogError={catalog.error}
          onSubmit={submit} onStop={chat.stop}
          droppedFiles={droppedFiles} onDroppedFilesHandled={handleDroppedFiles} dropNotice={dropNotice} onDismissDropNotice={dismissDropNotice}
        />
      </main>
      {doc && config.features.canvas && canvasVisible && <>
        <div className="canvas-resize-handle" role="separator" aria-label="Resize artifact workspace" aria-orientation="vertical" aria-valuemin={360} aria-valuemax={760} aria-valuenow={Math.min(760, Math.max(360, canvasWidthValue))} aria-valuetext={`Artifact workspace width ${canvasWidthValue} pixels`} tabIndex={0} onPointerDown={(event) => { setCanvasResizing(true); event.currentTarget.setPointerCapture(event.pointerId); resizeCanvas(event); }} onPointerMove={resizeCanvas} onPointerUp={() => setCanvasResizing(false)} onPointerCancel={() => setCanvasResizing(false)} onKeyDown={resizeCanvasByKeyboard} />
        <CanvasPanel onClose={() => setCanvasVisible(false)} />
      </>}
      <FeatureMaker open={maker} onClose={() => setMaker(false)} simulate={chat.simulate} />
      {dragActive && <div className="drop-overlay" aria-live="polite">
        <div className="drop-overlay-card"><span><ImageIcon size={22} aria-hidden /></span><strong>Drop files to attach</strong><p>PDF, CSV, JSON, PNG, WEBP, TS, PY, MD, and other supported files · up to 10 MB each</p></div>
      </div>}
    </div>
  );
}
