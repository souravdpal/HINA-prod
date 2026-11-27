"use client";
import { useState } from "react";
import { Bot, Eraser, Settings2, Wifi, WifiOff } from "lucide-react";
import { CanvasProvider, useCanvas } from "../canvas-context";
import { ConfigProvider, useModelConfig } from "../config-context";
import { useChat } from "../hooks/useChat";
import { MusicNowPlaying } from "./MusicNowPlaying";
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
      <main className="main">
        <header className="top">
          <Bot size={18} aria-hidden />
          <strong>{config.name}</strong>
          <span className="conn" data-state={connection}>
            {connection === "open" ? <Wifi size={14} /> : <WifiOff size={14} />}
            {connection === "open" ? "Connected" : connection === "connecting" ? "Connecting" : "Offline, retrying"}
          </span>
          <span className="spacer" />
          <button type="button" onClick={chat.clear} aria-label="Clear chat"><Eraser size={17} /></button>
          <button type="button" onClick={() => setMaker((v) => !v)} aria-label="Model feature maker"><Settings2 size={17} /></button>
        </header>
        <MessageList messages={messages} musicPlayback={chat.state.musicPlayback} />
        {chat.state.musicPlayback && (
          <div className="music-dock">
            <MusicNowPlaying
              playback={chat.state.musicPlayback}
              disabled={phase !== "idle" || connection !== "open"}
              onCommand={chat.send}
            />
          </div>
        )}
        <Composer
          phase={phase} connection={connection} doneKey={config.protocol.doneKey} stallMs={config.protocol.stallMs}
          onSubmit={submit} onStop={chat.stop}
        />
      </main>
      <CanvasPanel />
      <FeatureMaker open={maker} onClose={() => setMaker(false)} simulate={chat.simulate} />
    </div>
  );
}
