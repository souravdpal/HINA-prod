"use client";
import { useState } from "react";
import { ExternalLink, Music2, Pause, Play, Square } from "lucide-react";
import type { MusicPlayback } from "../state";

interface Props {
  playback: MusicPlayback;
  disabled: boolean;
  onCommand: (command: string) => boolean;
}

export function MusicNowPlaying({ playback, disabled, onCommand }: Props) {
  const [artworkFailed, setArtworkFailed] = useState(false);
  const status = playback.state === "playing" ? "Now playing" : "Paused";

  return (
    <aside className="music-mini-player" data-state={playback.state} aria-label={`${status}: ${playback.title}`}>
      <span className="music-artwork">
        {!artworkFailed ? (
          /* eslint-disable-next-line @next/next/no-img-element */
          <img
            src={`https://i.ytimg.com/vi/${playback.videoId}/mqdefault.jpg`}
            alt=""
            loading="lazy"
            onError={() => setArtworkFailed(true)}
          />
        ) : <Music2 size={17} aria-hidden />}
      </span>
      <span className="music-mini-copy">
        <span className="music-mini-status">{status}</span>
        <strong title={playback.title}>{playback.title}</strong>
      </span>
      <div className="music-mini-controls" aria-label="Playback controls">
        <button
          type="button"
          onClick={() => onCommand(playback.state === "playing" ? "@music pause" : "@music resume")}
          disabled={disabled}
          aria-label={playback.state === "playing" ? "Pause music" : "Resume music"}
          title={playback.state === "playing" ? "Pause" : "Resume"}
        >
          {playback.state === "playing" ? <Pause size={16} fill="currentColor" /> : <Play size={16} fill="currentColor" />}
        </button>
        <button
          type="button"
          onClick={() => onCommand("@music stop")}
          disabled={disabled}
          aria-label="Stop music"
          title="Stop"
        >
          <Square size={14} fill="currentColor" />
        </button>
      </div>
      <a href={playback.url} target="_blank" rel="noopener noreferrer" aria-label="Open track source">
        <ExternalLink size={15} aria-hidden />
      </a>
    </aside>
  );
}
