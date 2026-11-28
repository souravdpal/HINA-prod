"use client";
import {
  Brain, Check, FileText, Globe, Image as ImageIcon, Layers, Loader2, MessageCircle,
  Music2, Search, Server, Sparkles, Wrench,
} from "lucide-react";
import type { PartProps } from "./types";

function ActivityIcon({ name }: { name?: string }) {
  switch (name) {
    case "Brain": return <Brain size={14} aria-hidden />;
    case "FileText": return <FileText size={14} aria-hidden />;
    case "Globe": return <Globe size={14} aria-hidden />;
    case "ImageIcon": return <ImageIcon size={14} aria-hidden />;
    case "Layers": return <Layers size={14} aria-hidden />;
    case "MessageCircle": return <MessageCircle size={14} aria-hidden />;
    case "Music2": return <Music2 size={14} aria-hidden />;
    case "Search": return <Search size={14} aria-hidden />;
    case "Server": return <Server size={14} aria-hidden />;
    case "Wrench": return <Wrench size={14} aria-hidden />;
    default: return <Sparkles size={14} aria-hidden />;
  }
}

export function StatusPart({ part, live }: PartProps<"status">) {
  return (
    <div className="part part-node part-status" data-live={live}>
      {live ? <Loader2 size={14} className="spin" /> : part.icon ? <ActivityIcon name={part.icon} /> : <Check size={14} />}
      <span>{part.label}</span>
    </div>
  );
}
