"use client";
import { useEffect, useState, type CSSProperties, type PointerEvent, type KeyboardEvent } from "react";
import Link from "next/link";
import { Bot, Cloud, Eraser, MessageSquare, PanelLeftClose, PanelLeftOpen, Plus, Search, Settings2, Sparkles, Wifi, WifiOff, X } from "lucide-react";
import { CanvasProvider, useCanvas } from "../canvas-context";
import { ConfigProvider, useModelConfig } from "../config-context";
import { useChat } from "../hooks/useChat";
import { useChatHistory } from "../hooks/useChatHistory";
import { useMcpCatalog } from "../hooks/useMcpCatalog";
import { MusicNowPlaying } from "./MusicNowPlaying";
import { MusicRecommendations } from "./MusicRecommendations";
import "../styles/chat.css";
import { CanvasPanel } from "./CanvasPanel";
import { Composer } from "./Composer";
import { FeatureMaker } from "./FeatureMaker";
import { MessageList } from "./MessageList";

type SidebarMode = "expanded" | "compact" | "hidden";
const SIDEBAR_PREFERENCES_KEY = "hina-sidebar-preferences";
const clampSidebarWidth = (width: number) => Math.max(232, Math.min(368, width));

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
  const setAgentCount = chat.setAgentCount;
  const history = useChatHistory(chat.state.messages, chat.restore);
  const catalog = useMcpCatalog();
  const [maker, setMaker] = useState(false);
  const [sidebarMode, setSidebarMode] = useState<SidebarMode>("expanded");
  const [sidebarWidth, setSidebarWidth] = useState(264);
  const [sidebarResizing, setSidebarResizing] = useState(false);
  const [sidebarPreferencesLoaded, setSidebarPreferencesLoaded] = useState(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [historySearch, setHistorySearch] = useState("");
  const [historyLimit, setHistoryLimit] = useState(2);
  const { phase, connection, messages } = chat.state;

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

  const startNewChat = () => {
    if (phase !== "idle") chat.stop();
    chat.clear();
    history.startNew();
    setMobileSidebarOpen(false);
  };

  const submit = (text: string, thinking = false, attachments: string[] = []) => {
    if (text === "/clear") { startNewChat(); return true; }
    if (text === "/config") { setMaker(true); return true; }
    return chat.send(text, history.activeId, thinking, attachments);
  };

  const filteredHistory = history.items.filter((item) => item.title.toLowerCase().includes(historySearch.trim().toLowerCase()));
  const visibleHistory = historySearch.trim() ? filteredHistory : filteredHistory.slice(0, historyLimit);
  const hasMoreHistory = !historySearch.trim() && filteredHistory.length > visibleHistory.length;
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
  const sidebarStyle = { "--sidebar-width": sidebarMode === "compact" ? "72px" : `${sidebarWidth}px` } as CSSProperties;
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

  return (
    <div
      className="chat-root"
      data-canvas={Boolean(doc && config.features.canvas)}
      data-sidebar={sidebarMode}
      data-mobile-open={mobileSidebarOpen}
      data-resizing={sidebarResizing}
      style={sidebarStyle}
      onKeyDown={(event) => { if (event.key === "Escape" && mobileSidebarOpen) setMobileSidebarOpen(false); }}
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
          <button type="button" className="sidebar-new" onClick={startNewChat} title="New chat">
            <Plus size={17} aria-hidden />
            <span>New chat</span>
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
              {history.items.length > 2 && (
                <div className="sidebar-history-search">
                  <Search size={13} aria-hidden />
                  <input type="search" value={historySearch} onChange={(event) => setHistorySearch(event.currentTarget.value)} placeholder="Search chats" aria-label="Search recent chats" />
                  {historySearch && <button type="button" aria-label="Clear chat search" onClick={() => setHistorySearch("")}><X size={12} aria-hidden /></button>}
                </div>
              )}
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
                {visibleHistory.map((item) => (
                  <button
                    type="button"
                    key={item.id}
                    data-active={item.id === history.activeId}
                    aria-current={item.id === history.activeId ? "page" : undefined}
                    disabled={phase !== "idle"}
                    title={item.title}
                    onClick={() => { history.open(item); setMobileSidebarOpen(false); }}
                  >
                    <MessageSquare size={14} aria-hidden />
                    <span>{item.title}</span>
                  </button>
                ))}
                {visibleHistory.length === 0 && <p className="sidebar-history-empty">No chats match that search.</p>}
              </div>
              {hasMoreHistory && (
                <button
                  type="button"
                  className="sidebar-history-more"
                  onClick={() => setHistoryLimit((n) => n + 4)}
                >
                  Show {Math.min(4, filteredHistory.length - visibleHistory.length)} more ({filteredHistory.length - visibleHistory.length} older)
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
          <span><strong>{config.name}</strong><small>{modelStatusLabel}</small></span>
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
            <span>Ask, explore, and create with Hina</span>
          </div>
          <div className="conn-group" aria-live="polite" aria-atomic="true">
            <span className="conn" data-state={connection} data-ready={isReady}>
              {isReady ? <Wifi size={14} aria-hidden /> : <WifiOff size={14} aria-hidden />}
              {connection === "connecting" ? "Connecting…" : connection === "closed" ? "Offline" : chat.state.agentCount === null ? "Checking model…" : chat.state.agentCount > 0 ? "Ready" : "Model offline"}
            </span>
            {connection === "closed" && <button type="button" className="conn-retry" onClick={chat.reconnect}>Reconnect</button>}
            {connection === "open" && chat.state.agentCount === 0 && <span className="conn-note">Start the Python model host</span>}
          </div>
          <span className="spacer" />
          <Link href="/cloud" className="top-cloud-link" aria-label="Hina Cloud" title="Hina Cloud (Artifacts & Files)"><Cloud size={16} /><span>Cloud</span></Link>
          <button type="button" onClick={startNewChat} aria-label="Clear chat" title="Clear chat"><Eraser size={17} /></button>
          <button type="button" onClick={() => setMaker((v) => !v)} aria-label="Customize Hina" title="Customize Hina"><Settings2 size={17} /></button>
        </header>
        <MessageList
          messages={messages}
          musicPlayback={chat.state.musicPlayback}
          onSuggestion={(prompt) => chat.send(prompt, history.activeId)}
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
        />
      </main>
      <CanvasPanel />
      <FeatureMaker open={maker} onClose={() => setMaker(false)} simulate={chat.simulate} />
    </div>
  );
}