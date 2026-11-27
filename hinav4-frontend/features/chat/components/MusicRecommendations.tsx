"use client";
import { useState } from "react";
import { Headphones, Play, Sparkles } from "lucide-react";
import type { MusicTrack } from "../protocol";

interface Props {
  tracks: MusicTrack[];
  disabled: boolean;
  pending: boolean;
  onPlay: (videoId: string) => boolean;
}

export function MusicRecommendations({ tracks, disabled, pending, onPlay }: Props) {
  const [failedArtwork, setFailedArtwork] = useState<string[]>([]);

  return (
    <section className="sidebar-music" aria-labelledby="sidebar-music-title">
      <div className="sidebar-section-label sidebar-music-heading" id="sidebar-music-title">
        <Sparkles size={12} aria-hidden />
        <span>For you</span>
      </div>
      {tracks.length ? (
        <div className="sidebar-music-list">
          {tracks.slice(0, 4).map((track) => {
            const failed = failedArtwork.includes(track.videoId);
            return (
              <button
                className="sidebar-music-track"
                key={track.videoId}
                type="button"
                disabled={disabled || pending}
                onClick={() => onPlay(track.videoId)}
                aria-label={`Play recommendation: ${track.title}${track.artist ? ` by ${track.artist}` : ""}`}
                title={`${track.title}${track.artist ? ` · ${track.artist}` : ""}`}
              >
                <span className="sidebar-music-artwork">
                  {!failed ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={`https://i.ytimg.com/vi/${track.videoId}/default.jpg`}
                      alt=""
                      loading="lazy"
                      onError={() => setFailedArtwork((items) => items.includes(track.videoId) ? items : [...items, track.videoId])}
                    />
                  ) : <Headphones size={14} aria-hidden />}
                  <span className="sidebar-music-play"><Play size={12} fill="currentColor" aria-hidden /></span>
                </span>
                <span className="sidebar-music-copy">
                  <strong>{track.title}</strong>
                  <small>{track.artist || "Related to your mix"}</small>
                </span>
              </button>
            );
          })}
        </div>
      ) : (
        <p className="sidebar-music-empty">Play a song to get a few related picks here.</p>
      )}
    </section>
  );
}
