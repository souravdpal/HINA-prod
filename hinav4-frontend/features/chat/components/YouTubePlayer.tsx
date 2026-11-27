"use client";
import { useState } from "react";
import { ExternalLink, Play, X } from "lucide-react";
import { useMusicPlayback } from "../music-context";

interface Props {
  videoId: string;
  sourceUrl: string;
  variant?: "card" | "inline";
}

export function YouTubePlayer({ videoId, sourceUrl, variant = "card" }: Props) {
  const musicPlayback = useMusicPlayback();
  const [playing, setPlaying] = useState(false);
  const [thumbnailFailed, setThumbnailFailed] = useState(false);
  if (musicPlayback?.videoId === videoId && musicPlayback.yt_ui === "hidden") return null;

  const frame = (
    <span className="youtube-player-frame">
      {playing ? (
        <iframe
          src={`https://www.youtube-nocookie.com/embed/${videoId}?autoplay=1&controls=1&rel=0`}
          title="YouTube video player"
          allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
          allowFullScreen
          loading="lazy"
          referrerPolicy="strict-origin-when-cross-origin"
        />
      ) : (
        <button
          type="button"
          className="youtube-preview-button"
          onClick={() => setPlaying(true)}
          aria-label="Play YouTube video"
        >
          {!thumbnailFailed ? (
            /* eslint-disable-next-line @next/next/no-img-element */
            <img
              src={`https://i.ytimg.com/vi/${videoId}/hqdefault.jpg`}
              alt=""
              loading="lazy"
              onError={() => setThumbnailFailed(true)}
            />
          ) : (
            <span className="youtube-thumbnail-fallback">YouTube video</span>
          )}
          <span className="youtube-play"><Play size={22} fill="currentColor" aria-hidden /></span>
          <span className="youtube-badge">YOUTUBE</span>
        </button>
      )}
    </span>
  );
  const footer = (
    <>
      <span>YouTube video</span>
      {playing && (
        <button type="button" onClick={() => setPlaying(false)} aria-label="Close YouTube player">
          <X size={14} aria-hidden /> Close
        </button>
      )}
      <a href={sourceUrl} target="_blank" rel="noopener noreferrer">
        Open on YouTube <ExternalLink size={13} aria-hidden />
      </a>
    </>
  );

  if (variant === "inline") {
    return (
      <span className="youtube-player youtube-player--inline">
        {frame}
        <span className="youtube-player-footer">{footer}</span>
      </span>
    );
  }

  return (
    <figure className="youtube-player">
      {frame}
      <figcaption className="youtube-player-footer">{footer}</figcaption>
    </figure>
  );
}
