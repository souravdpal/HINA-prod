"use client";
import { Check, Loader2 } from "lucide-react";
import { getIcon } from "../icons";
import type { PartProps } from "./types";

export function StatusPart({ part, live }: PartProps<"status">) {
  const Icon = part.icon ? getIcon(part.icon) : null;
  return (
    <div className="part part-node part-status" data-live={live}>
      {live ? <Loader2 size={14} className="spin" /> : Icon ? <Icon size={14} /> : <Check size={14} />}
      <span>{part.label}</span>
    </div>
  );
}
