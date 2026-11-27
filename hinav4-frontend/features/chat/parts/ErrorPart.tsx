"use client";
import { ShieldAlert } from "lucide-react";
import type { PartProps } from "./types";

export function ErrorPart({ part }: PartProps<"error">) {
  return <div className="part part-error" role="alert"><ShieldAlert size={16} /><span>{part.message}</span></div>;
}
