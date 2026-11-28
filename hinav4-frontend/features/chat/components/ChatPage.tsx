"use client";
import { useState } from "react";
import { Bot, Eraser, Globe, Image as ImageIcon, Music2, Plus, Settings2, Sparkles, Wifi, WifiOff } from "lucide-react";
import { CanvasProvider, useCanvas } from "../canvas-context";
import { ConfigProvider, useModelConfig } from "../config-context";
import { useChat } from "../hooks/useChat";
import { MusicNowPlaying } from "./MusicNowPlaying";
import { MusicRecommendations } from "./MusicRecommendations";
import "../styles/chat.css";
import { CanvasPanel } from "./CanvasPanel";
import { Composer } from "./Composer";
import { FeatureMaker } from "./FeatureMaker";
import { MessageList } from "./MessageList";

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
  const [maker, setMaker] = useState(false);
  const { phase, connection, messages } = chat.state;

  const submit = (text: string) => {
    if (text === "/clear") { chat.clear(); return true; }
    if (text === "/config") { setMaker(true); return true; }
    return chat.send(text);
  };

  return (
    <div className="chat-root" data-canvas={Boolean(doc && config.features.canvas)}>
      <aside className="sidebar" aria-label="Workspace navigation">
        <div className="sidebar-brand">
          <span className="brand-symbol"><Sparkles size={18} aria-hidden /></span>
          <span className="sidebar-brand-copy"><strong>Hina</strong><small>AI workspace</small></span>
        </div>
        <button type="button" className="sidebar-new" onClick={chat.clear}>
          <Plus size={17} aria-hidden />
          <span>New chat</span>
        </button>
        <div className="sidebar-section-label" id="sidebar-tools-label">Available tools</div>
        <section className="sidebar-tools" aria-labelledby="sidebar-tools-label">
          <div><span className="sidebar-tool-icon"><Globe size={15} aria-hidden /></span><span>Web research</span></div>
          <div><span className="sidebar-tool-icon"><ImageIcon size={15} aria-hidden /></span><span>Image search</span></div>
          <div><span className="sidebar-tool-icon"><Music2 size={15} aria-hidden /></span><span>Music</span></div>
        </section>
        <MusicRecommendations
          tracks={chat.state.musicRecommendations}
          disabled={connection !== "open"}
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
        <div className="sidebar-spacer" />
        <div className="sidebar-account">
          <span className="sidebar-avatar"><Bot size={17} aria-hidden /></span>
          <span><strong>{config.name}</strong><small>{connection === "open" ? "Connected" : "Reconnecting"}</small></span>
          <span className="sidebar-online" data-state={connection} aria-hidden />
        </div>
      </aside>
      <main className="main">
        <header className="top">
          <div className="top-title">
            <strong>{messages.length ? "Conversation" : "New conversation"}</strong>
            <span>Ask, explore, and create with Hina</span>
          </div>
          <span className="conn" data-state={connection}>
            {connection === "open" ? <Wifi size={14} /> : <WifiOff size={14} />}
            {connection === "open" ? "Connected" : connection === "connecting" ? "Connecting" : "Offline, retrying"}
          </span>
          <span className="spacer" />
          <button type="button" onClick={chat.clear} aria-label="Clear chat" title="Clear chat"><Eraser size={17} /></button>
          <button type="button" onClick={() => setMaker((v) => !v)} aria-label="Customize Hina" title="Customize Hina"><Settings2 size={17} /></button>
        </header>
        <MessageList
          messages={messages}
          musicPlayback={chat.state.musicPlayback}
          onSuggestion={(prompt) => chat.send(prompt)}
        />
        <div className="music-dock">
          <MusicNowPlaying
            playback={chat.state.musicPlayback}
            disabled={connection !== "open"}
            pending={chat.state.musicControlPending}
            controlError={chat.state.musicControlError}
            onControl={chat.controlMusic}
            reportMusicState={chat.reportMusicState}
          />
        </div>
        <Composer
          phase={phase} connection={connection}
          onSubmit={submit} onStop={chat.stop}
        />
      </main>
      <CanvasPanel />
      <FeatureMaker open={maker} onClose={() => setMaker(false)} simulate={chat.simulate} />
    </div>
  );
}