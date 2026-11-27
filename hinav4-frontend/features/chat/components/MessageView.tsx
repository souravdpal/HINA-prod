"use client";
import { Loader2 } from "lucide-react";
import type { ReactNode } from "react";
import type { Message, Part } from "../state";
import { PartView } from "../parts/registry";
import { ImageGallery, type ImageSize } from "../parts/ImageGallery";
import { ToolGroup } from "../parts/ToolPart";

export function MessageView({
  msg,
  imageSize,
  onImageSizeChange,
}: {
  msg: Message;
  imageSize: ImageSize;
  onImageSizeChange: (size: ImageSize) => void;
}) {
  if (msg.role === "user") {
    const text = msg.parts[0]?.kind === "text" ? msg.parts[0].text : "";
    return <div className="msg-user"><p>{text}</p></div>;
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
        : <PartView key={tools[0].id} part={tools[0]} live={!msg.done && index === msg.parts.length} />);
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
      <PartView key={part.id} part={part} live={!msg.done && index === msg.parts.length - 1} />,
    );
    index++;
  }

  const lastPart = msg.parts[msg.parts.length - 1];
  const activityRunning = msg.parts.some((part) => part.kind === "tool" && part.state === "running")
    || (!msg.done && lastPart?.kind === "status");

  return (
    <div className="parts" data-running={activityRunning}>
      {msg.parts.length === 0 && !msg.done && (
        <div className="part part-node part-status" data-live="true"><Loader2 size={14} className="spin" /><span>Waiting for the first event…</span></div>
      )}
      {content}
      {msg.interrupted && <div className="part part-note">Stopped before the model finished.</div>}
    </div>
  );
}
