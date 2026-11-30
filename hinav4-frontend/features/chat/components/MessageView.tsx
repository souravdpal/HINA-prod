"use client";
import { memo, useState, type ReactNode } from "react";
import { Copy, FileText, GitBranch, Loader2, RotateCcw, Sparkles, ThumbsDown, ThumbsUp } from "lucide-react";
import type { Message, Part, Phase } from "../state";
import { PartView } from "../parts/registry";
import { ImageGallery, type ImageSize } from "../parts/ImageGallery";
import { ToolGroup } from "../parts/ToolPart";

interface Props {
  msg: Message;
  phase: Phase;
  imageSize: ImageSize;
  onImageSizeChange: (size: ImageSize) => void;
  index: number;
  regeneratePrompt?: string;
  regenerateAttachments?: string[];
  canRegenerate: boolean;
  onCopy: (text: string) => void;
  onRegenerate: (index: number, prompt: string, attachments?: string[]) => void;
  onBranch: (index: number) => void;
  onQuestionAnswer: (questionId: string, answer: string) => void;
}

function MessageViewComponent({
  msg,
  phase,
  imageSize,
  onImageSizeChange,
  index,
  regeneratePrompt,
  regenerateAttachments,
  canRegenerate,
  onCopy,
  onRegenerate,
  onBranch,
  onQuestionAnswer,
}: Props) {
  const [feedback, setFeedback] = useState<"good" | "bad" | null>(null);
  if (msg.role === "user") {
    const text = msg.parts[0]?.kind === "text" ? msg.parts[0].text : "";
    return <div className="msg-user">
      <div className="msg-user-bubble">
        {msg.attachments && msg.attachments.length > 0 && <div className="msg-attachments" aria-label="Attached files">{msg.attachments.map((name) => {
          const isImage = /\.(png|jpe?g|webp)$/i.test(name);
          return isImage
            ? <a className="msg-image-attachment" key={name} href={`/api/outputs/${encodeURIComponent(name)}?area=workspace&inline=1`} target="_blank" rel="noreferrer" aria-label={`Open ${name}`}><img src={`/api/outputs/${encodeURIComponent(name)}?area=workspace&inline=1`} alt={name} /></a>
            : <span key={name}><FileText size={13} aria-hidden /><span>{name}</span></span>;
        })}</div>}
        <p>{text}</p>
      </div>
    </div>;
  }

  const content: ReactNode[] = [];
  for (let index = 0; index < msg.parts.length;) {
    const part = msg.parts[index];
    if (part.kind === "text" && part.text.includes('"hina_music_queue"')) {
      index++;
      continue;
    }

    if (part.kind === "tool") {
      const tools: Extract<Part, { kind: "tool" }>[] = [];
      while (index < msg.parts.length && msg.parts[index].kind === "tool") {
        const tool = msg.parts[index++];
        if (tool.kind === "tool") tools.push(tool);
      }
      content.push(tools.length > 1
        ? <ToolGroup key={`tool-group-${tools[0].id}`} parts={tools} />
        : <PartView key={tools[0].id} part={tools[0]} live={!msg.done && index === msg.parts.length} onQuestionAnswer={onQuestionAnswer} />);
      continue;
    }

    if (part.kind === "image") {
      const images: Extract<Part, { kind: "image" }>[] = [];
      while (index < msg.parts.length && msg.parts[index].kind === "image") {
        const image = msg.parts[index++];
        if (image.kind === "image") images.push(image);
      }
      content.push(
        <ImageGallery
          key={`gallery-${images[0].id}`}
          images={images}
          live={!msg.done && index === msg.parts.length}
          size={imageSize}
          onSizeChange={onImageSizeChange}
        />,
      );
      continue;
    }

    content.push(
      <PartView key={part.id} part={part} live={!msg.done && index === msg.parts.length - 1} onQuestionAnswer={onQuestionAnswer} />,
    );
    index++;
  }

  const lastPart = msg.parts[msg.parts.length - 1];
  const activityRunning = msg.parts.some((part) => part.kind === "tool" && part.state === "running")
    || (!msg.done && lastPart?.kind === "status");
  const currentStatus = [...msg.parts].reverse().find((part) => part.kind === "status");
  const currentTool = [...msg.parts].reverse().find((part) => part.kind === "tool" && part.state === "running");
  const activityLabel = currentStatus?.kind === "status"
    ? currentStatus.label
    : currentTool?.kind === "tool"
      ? currentTool.name.replace(/[_-]+/g, " ")
      : "Working through your request";
  const waitingForChoice = phase === "awaiting_input";
  const assistantText = msg.parts.filter((part) => part.kind === "text").map((part) => part.kind === "text" ? part.text : "").join("\n\n").trim();

  return (
    <article className="assistant-message" data-running={activityRunning}>
      <span className="assistant-avatar" aria-label="Hina"><Sparkles size={15} aria-hidden /></span>
      <div className="assistant-message-body">
        <div className="parts" data-running={activityRunning}>
          {msg.parts.length === 0 && !msg.done && (
            <div className="part part-node part-status" data-live="true"><Loader2 size={14} className="spin" /><span>Waiting for the first event…</span></div>
          )}
          {content}
          {msg.interrupted && <div className="part part-note">Stopped before the model finished.</div>}
        </div>
        {!msg.done && <div className="agent-flow" data-stalled={phase === "stalled"} data-waiting={waitingForChoice} aria-live="polite" aria-busy={phase === "streaming"}>
          <span className="agent-flow-mark" aria-hidden="true"><Sparkles size={14} /></span>
          <span className="agent-flow-copy">
            <strong>{waitingForChoice ? "Waiting for your choice" : phase === "stalled" ? "Waiting for an update" : "Hina is working"}</strong>
            <small>{waitingForChoice ? "Choose an option or type a short answer above to continue." : phase === "stalled" ? "The last update is taking longer than expected." : activityLabel}</small>
          </span>
          {phase === "streaming" && <span className="agent-flow-track" aria-hidden="true"><span /></span>}
        </div>}
        {msg.done && assistantText && <div className="message-actions" aria-label="Response actions">
          <button type="button" onClick={() => onCopy(assistantText)} title="Copy response" aria-label="Copy response"><Copy size={14} /><span>Copy</span></button>
          <button type="button" disabled={!canRegenerate || !regeneratePrompt} onClick={() => regeneratePrompt && onRegenerate(index, regeneratePrompt, regenerateAttachments)} title="Regenerate response" aria-label="Regenerate response"><RotateCcw size={14} /><span>Regenerate</span></button>
          <button type="button" onClick={() => onBranch(index)} title="Continue from this point in a new thread" aria-label="Branch thread"><GitBranch size={14} /><span>Branch</span></button>
          <span className="message-action-spacer" />
          <button type="button" data-selected={feedback === "good"} aria-pressed={feedback === "good"} onClick={() => setFeedback((value) => value === "good" ? null : "good")} title="Mark response as helpful" aria-label="Mark response as helpful"><ThumbsUp size={14} /></button>
          <button type="button" data-selected={feedback === "bad"} aria-pressed={feedback === "bad"} onClick={() => setFeedback((value) => value === "bad" ? null : "bad")} title="Mark response as unhelpful" aria-label="Mark response as unhelpful"><ThumbsDown size={14} /></button>
        </div>}
      </div>
    </article>
  );
}

export const MessageView = memo(MessageViewComponent);
