"use client";
import { useState } from "react";
import { ExternalLink, Link2 } from "lucide-react";
import { safeUrl } from "../lib/markdown";
import { getYouTubeVideoId } from "../lib/youtube";
import { YouTubePlayer } from "../components/YouTubePlayer";
import type { LinkItem } from "../protocol";
import type { PartProps } from "./types";

const INITIAL_SOURCE_COUNT = 4;

function sourceDetails(item: LinkItem) {
  try {
    const url = new URL(item.url);
    const isWeb = url.protocol === "http:" || url.protocol === "https:";
    return {
      domain: url.hostname.replace(/^www\./, ""),
      favicon: isWeb ? `${url.origin}/favicon.ico` : undefined,
    };
  } catch {
    return { domain: "Source", favicon: undefined };
  }
}

function SourceCard({ item }: { item: LinkItem }) {
  const { domain, favicon } = sourceDetails(item);
  const [faviconFailed, setFaviconFailed] = useState(!favicon);
  const videoId = getYouTubeVideoId(item.url);

  if (videoId) {
    return <li className="source-video"><YouTubePlayer videoId={videoId} sourceUrl={item.url} /></li>;
  }

  return (
    <li className="source-card">
      <a href={item.url} target="_blank" rel="noopener noreferrer" aria-label={`Open ${item.title ?? domain}`}>
        <span className="source-favicon">
          {!faviconFailed && favicon ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={favicon} alt="" loading="lazy" onError={() => setFaviconFailed(true)} />
          ) : <Link2 size={16} aria-hidden />}
        </span>
        <span className="source-copy">
          {item.title && <strong>{item.title}</strong>}
          <span className="source-domain">{domain}</span>
          {item.description && <span className="source-description">{item.description}</span>}
        </span>
        <ExternalLink size={14} className="source-external" aria-hidden />
      </a>
    </li>
  );
}

export function LinksPart({ part }: PartProps<"links">) {
  const [showAll, setShowAll] = useState(false);
  const items = part.items.filter((item) => safeUrl(item.url));
  const visible = showAll ? items : items.slice(0, INITIAL_SOURCE_COUNT);

  return (
    <section className="part source-list" aria-label="Sources">
      <ul className="link-list">
        {visible.map((item) => <SourceCard key={item.url} item={item} />)}
      </ul>
      {items.length > INITIAL_SOURCE_COUNT && (
        <button type="button" className="source-expand" aria-expanded={showAll} onClick={() => setShowAll((value) => !value)}>
          {showAll ? "Show fewer sources" : `Show ${items.length - INITIAL_SOURCE_COUNT} more sources`}
        </button>
      )}
    </section>
  );
}
