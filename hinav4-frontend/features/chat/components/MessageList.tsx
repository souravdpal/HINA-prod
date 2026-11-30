"use client";
import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Code2, Compass, FileText, Image as ImageIcon, Sparkles } from "lucide-react";
import type { Message, MusicPlayback, Phase } from "../state";
import { type ImageSize } from "../parts/ImageGallery";
import { MusicPlaybackContext } from "../music-context";
import { MessageView } from "./MessageView";

export function MessageList({
  messages,
  phase,
  musicPlayback,
  onSuggestion,
  onCopy,
  onRegenerate,
  onBranch,
  onQuestionAnswer,
}: {
  messages: Message[];
  phase: Phase;
  musicPlayback: MusicPlayback | null;
  onSuggestion: (prompt: string) => void;
  onCopy: (text: string) => void;
  onRegenerate: (index: number, prompt: string, attachments?: string[]) => void;
  onBranch: (index: number) => void;
  onQuestionAnswer: (questionId: string, answer: string) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const [imageSize, setImageSize] = useState<ImageSize>("small");
  const lastAssistantIndex = messages.reduce((last, message, index) => message.role === "assistant" ? index : last, -1);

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
              <span className="empty-kicker">YOUR AI WORKSPACE</span>
              <h2>What would you like to work on?</h2>
              <p>Bring a question, a project, or a file. Hina can help you move from first idea to finished work.</p>
              <div className="welcome-prompts" aria-label="Try a prompt">
                <button type="button" onClick={() => onSuggestion("Analyze this dataset: identify its structure, key trends, outliers, and three useful next steps.")}>
                  <span className="welcome-prompt-icon"><FileText size={17} aria-hidden /></span>
                  <span><strong>Analyze a dataset</strong><small>Find patterns and useful next steps</small></span>
                  <ArrowUpRight size={15} aria-hidden />
                </button>
                <button type="button" onClick={() => onSuggestion("Scaffold a production-ready React app for a task tracker. Include the file structure, key components, accessible interactions, and setup instructions.")}>
                  <span className="welcome-prompt-icon"><Code2 size={17} aria-hidden /></span>
                  <span><strong>Scaffold a React app</strong><small>Turn an idea into a working project</small></span>
                  <ArrowUpRight size={15} aria-hidden />
                </button>
                <button type="button" onClick={() => onSuggestion("Draft an architecture spec for a scalable event-driven notification service, including tradeoffs, data flow, and failure handling.")}>
                  <span className="welcome-prompt-icon"><Compass size={17} aria-hidden /></span>
                  <span><strong>Draft an architecture spec</strong><small>Make a complex system easier to reason about</small></span>
                  <ArrowUpRight size={15} aria-hidden />
                </button>
                <button type="button" onClick={() => onSuggestion("Create a visual concept for a calm, minimal dashboard for a personal finance app. Describe the layout, color palette, and visual details.")}>
                  <span className="welcome-prompt-icon"><ImageIcon size={17} aria-hidden /></span>
                  <span><strong>Generate a visual concept</strong><small>Explore a direction for your next design</small></span>
                  <ArrowUpRight size={15} aria-hidden />
                </button>
              </div>
            </div>
          )}
          {messages.map((m, index) => {
            let priorUser: Message | undefined;
            if (m.role === "assistant") {
              for (let cursor = index - 1; cursor >= 0; cursor -= 1) {
                if (messages[cursor].role === "user") { priorUser = messages[cursor]; break; }
              }
            }
            const promptPart = priorUser?.parts.find((part) => part.kind === "text");
            const regeneratePrompt = priorUser?.requestText ?? (promptPart?.kind === "text" ? promptPart.text : undefined);
            return <MessageView
              key={m.id}
              msg={m}
              phase={phase}
              index={index}
              imageSize={imageSize}
              onImageSizeChange={setImageSize}
              regeneratePrompt={regeneratePrompt}
              regenerateAttachments={priorUser?.attachments}
              canRegenerate={index === lastAssistantIndex && m.done}
              onCopy={onCopy}
              onRegenerate={onRegenerate}
              onBranch={onBranch}
              onQuestionAnswer={onQuestionAnswer}
            />;
          })}
        </div>
      </div>
    </MusicPlaybackContext.Provider>
  );
}
