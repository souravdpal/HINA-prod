"use client";
import { RichText } from "../rich/RichText";
import type { PartProps } from "./types";

export function TextPart({ part, live }: PartProps<"text">) {
  return (
    <div className="part part-text">
      <RichText text={part.text} scope={part.id} streaming={live} />
      {live && <span className="caret" aria-hidden />}
    </div>
  );
}
