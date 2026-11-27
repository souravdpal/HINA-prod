"use client";
import { useState } from "react";
import { Check, Copy, ExternalLink, Image as ImageIcon } from "lucide-react";
import { safeUrl } from "../lib/markdown";
import type { PartProps } from "./types";

interface Props {
  part: PartProps<"image">["part"];
  onOpen?: () => void;
}

function getDomain(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "Image source";
  }
}

export function ImagePart({ part, onOpen }: Props) {
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");
  if (!safeUrl(part.url)) return null;

  const domain = getDomain(part.url);
  const copyUrl = async () => {
    try {
      await navigator.clipboard.writeText(part.url);
      setCopyState("copied");
    } catch {
      setCopyState("failed");
    }
  };

  return (
    <figure className="image-showcase">
      <button
        type="button"
        className="image-frame"
        onClick={onOpen}
        disabled={!onOpen}
        aria-label={`Open full-size image${part.alt ? `: ${part.alt}` : ""}`}
      >
        {!failed ? (
          <>
            {loading && <span className="image-skeleton" aria-hidden="true" />}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              className="rt-img"
              src={part.url}
              alt={part.alt ?? ""}
              loading="lazy"
              decoding="async"
              onLoad={() => setLoading(false)}
              onError={() => { setLoading(false); setFailed(true); }}
            />
          </>
        ) : (
          <span className="image-fallback">
            <ImageIcon size={20} aria-hidden />
            <span>Preview unavailable</span>
          </span>
        )}
      </button>
      {(part.caption ?? part.alt) && <figcaption>{part.caption ?? part.alt}</figcaption>}
      <div className="image-attribution">
        <span title={part.url}>{domain}</span>
        <div className="image-actions">
          <button type="button" onClick={copyUrl} aria-label="Copy image URL" title="Copy image URL">
            {copyState === "copied" ? <Check size={14} /> : <Copy size={14} />}
          </button>
          <a href={part.url} target="_blank" rel="noopener noreferrer" aria-label="Open original image" title="Open original image">
            <ExternalLink size={14} aria-hidden />
          </a>
        </div>
      </div>
      {copyState !== "idle" && (
        <span className="image-copy-status" role="status">
          {copyState === "copied" ? "Image URL copied" : "Could not copy image URL"}
        </span>
      )}
    </figure>
  );
}
