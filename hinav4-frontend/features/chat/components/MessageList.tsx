"use client";
import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Compass, Image as ImageIcon, Sparkles } from "lucide-react";
import type { Message, MusicPlayback } from "../state";
import { type ImageSize } from "../parts/ImageGallery";
import { MusicPlaybackContext } from "../music-context";
import { MessageView } from "./MessageView";

export function MessageList({
  messages,
  musicPlayback,
  onSuggestion,
}: {
  messages: Message[];
  musicPlayback: MusicPlayback | null;
  onSuggestion: (prompt: string) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const [imageSize, setImageSize] = useState<ImageSize>("small");

  useEffect(() => {
    const el = box.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [messages]);

  return (
    <MusicPlaybackContext.Provider value={musicPlayback}>
      <div className="list" ref={box} onScroll={(e) => {
        const el = e.currentTarget;
        stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; // user scrolled up => stop auto-follow
      }}>
        <div className="col">
          {messages.length === 0 && (
            <div className="empty">
              <span className="welcome-symbol"><Sparkles size={22} aria-hidden /></span>
              <span className="empty-kicker">A LITTLE ROOM TO THINK</span>
              <h2>What would you like to work on?</h2>
              <p>Ask a question, explore a new idea, or hand Hina a task to get started.</p>
              <div className="welcome-prompts" aria-label="Try a prompt">
                <button type="button" onClick={() => onSuggestion("Find the latest developments in artificial intelligence")}>
                  <span className="welcome-prompt-icon"><Compass size={17} aria-hidden /></span>
                  <span><strong>Catch me up</strong><small>Find the latest on a topic</small></span>
                  <ArrowUpRight size={15} aria-hidden />
                </button>
                <button type="button" onClick={() => onSuggestion("Show me photos of the northern lights")}>
                  <span className="welcome-prompt-icon"><ImageIcon size={17} aria-hidden /></span>
                  <span><strong>Explore images</strong><small>Search for photos and ideas</small></span>
                  <ArrowUpRight size={15} aria-hidden />
                </button>
              </div>
            </div>
          )}
          {messages.map((m) => (
            <MessageView key={m.id} msg={m} imageSize={imageSize} onImageSizeChange={setImageSize} />
          ))}
        </div>
      </div>
    </MusicPlaybackContext.Provider>
  );
}
