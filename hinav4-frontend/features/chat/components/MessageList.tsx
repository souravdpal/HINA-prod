"use client";
import { useEffect, useRef, useState } from "react";
import type { Message, MusicPlayback } from "../state";
import { type ImageSize } from "../parts/ImageGallery";
import { MusicPlaybackContext } from "../music-context";
import { MessageView } from "./MessageView";

export function MessageList({ messages, musicPlayback }: { messages: Message[]; musicPlayback: MusicPlayback | null }) {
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
              <span className="empty-kicker">YOUR AI WORKSPACE</span>
              <h2>What can I help you explore?</h2>
              <p>Ask a question or start a task. Research, tool activity, images, and files will unfold here.</p>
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
