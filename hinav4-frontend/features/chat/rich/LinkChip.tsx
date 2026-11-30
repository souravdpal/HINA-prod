"use client";
import { createElement } from "react";
import { getIcon } from "../icons";
import { useModelConfig } from "../config-context";
import { pickLinkIcon, prettyUrl } from "../lib/detect";
import { getYouTubeVideoId } from "../lib/youtube";
import { YouTubePlayer } from "../components/YouTubePlayer";

/** Any detected link becomes an icon chip. Icon rules live in model.config.ts -> linkIcons */
export function LinkChip({ href }: { href: string }) {
  const { config } = useModelConfig();
  const videoId = getYouTubeVideoId(href);
  if (videoId) return <YouTubePlayer videoId={videoId} sourceUrl={href} variant="inline" />;

  const Icon = getIcon(pickLinkIcon(href, config), config.linkDefaultIcon);
  return (
    <a className="chip" href={href} target="_blank" rel="noopener noreferrer">
      {createElement(Icon, { size: 13, "aria-hidden": true })}
      <span>{prettyUrl(href)}</span>
    </a>
  );
}
