"use client";
import { useEffect, useState } from "react";
import {
  ExternalLink, Loader2, Music2, Pause, Play, SkipBack, SkipForward, Square,
} from "lucide-react";
import type { MusicPlayback } from "../state";

type MusicControl = "pause" | "resume" | "stop" | "next" | "previous" | "seek" | "play";

interface Props {
  playback: MusicPlayback | null;
  disabled: boolean;
  pending: boolean;
  controlError: string | null;
  onControl: (action: MusicControl, position?: number, videoId?: string) => boolean;
}

function formatTime(seconds: number) {
  const whole = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(whole / 60);
  const remainder = whole % 60;
  return `${minutes}:${String(remainder).padStart(2, "0")}`;
}

function MusicProgress({
  playback,
  disabled,
  onSeek,
}: {
  playback: MusicPlayback | null;
  disabled: boolean;
  onSeek: (position: number) => boolean;
}) {
  const [position, setPosition] = useState(playback?.currentTime ?? 0);
  const [scrubPosition, setScrubPosition] = useState<number | null>(null);
  const duration = playback?.duration ?? null;
  const visiblePosition = scrubPosition ?? position;

  const commitSeek = () => {
    if (scrubPosition === null) return;
    const accepted = onSeek(scrubPosition);
    if (accepted) setPosition(scrubPosition);
    else setPosition(playback?.currentTime ?? 0);
    setScrubPosition(null);
  };

  return (
    <div className="music-player-progress">
      <span>{formatTime(visiblePosition)}</span>
      <input
        type="range"
        min={0}
        max={duration ?? 1}
        step={1}
        value={Math.min(visiblePosition, duration ?? 0)}
        disabled={!playback || disabled || duration === null}
        aria-label="Seek music playback"
        aria-valuetext={duration === null ? "Duration unavailable" : `${formatTime(visiblePosition)} of ${formatTime(duration)}`}
        onChange={(event) => setScrubPosition(Number(event.currentTarget.value))}
        onPointerUp={commitSeek}
        onPointerCancel={commitSeek}
        onKeyUp={commitSeek}
        onBlur={commitSeek}
      />
      <span>{duration === null ? "--:--" : `-${formatTime(Math.max(0, duration - visiblePosition))}`}</span>
    </div>
  );
}

export function MusicNowPlaying({ playback, disabled, pending, controlError, onControl }: Props) {
  const [failedArtwork, setFailedArtwork] = useState<string | null>(null);
  const isPlaying = playback?.state === "playing";
  const cachedCount = playback?.tracks.length ?? 0;
  const queueIndex = playback?.queueIndex ?? 0;
  const queuePosition = cachedCount ? Math.min(queueIndex + 1, cachedCount) : 1;
  const artworkFailed = failedArtwork === playback?.videoId;
  const controlsDisabled = disabled || pending;
  const hasTrack = playback !== null;

  return (
    <aside
      className="music-player-card"
      data-state={playback?.state ?? "idle"}
      aria-label={hasTrack ? `${isPlaying ? "Now playing" : "Paused"}: ${playback.title}` : "Music player"}
    >
      <span className="music-player-artwork">
        {playback?.videoId && !artworkFailed ? (
          /* eslint-disable-next-line @next/next/no-img-element */
          <img
            src={`https://i.ytimg.com/vi/${playback.videoId}/mqdefault.jpg`}
            alt=""
            loading="lazy"
            onError={() => setFailedArtwork(playback.videoId)}
          />
        ) : <Music2 size={20} aria-hidden />}
        {isPlaying && <span className="music-artwork-playing" aria-hidden="true"><i /><i /><i /></span>}
      </span>
      <span className="music-player-copy">
        <span className="music-player-eyebrow">
          <span className="music-player-dot" />
          {pending ? "UPDATING PLAYER" : !hasTrack ? "MUSIC PLAYER" : isPlaying ? "NOW PLAYING" : "PAUSED"}
          {pending && <Loader2 className="music-player-spinner" size={11} aria-hidden />}
          {cachedCount > 1 && <span className="music-queue-count">{queuePosition} / {cachedCount} · Similar mix</span>}
        </span>
        <strong title={playback?.title}>{playback?.title ?? "Nothing playing"}</strong>
        <span className="music-player-artist">{playback?.artist ?? (hasTrack ? " " : "Play a song to start listening")}</span>
      </span>
      <div className="music-player-controls" aria-label="Playback controls">
        <button
          type="button"
          onClick={() => onControl("previous")}
          disabled={!hasTrack || controlsDisabled || cachedCount < 2 || queueIndex <= 0}
          aria-label="Previous similar track"
          title="Previous track"
        >
          <SkipBack size={17} fill="currentColor" aria-hidden />
        </button>
        <button
          type="button"
          className="music-play-button"
          onClick={() => onControl(isPlaying ? "pause" : "resume")}
          disabled={!hasTrack || controlsDisabled}
          aria-label={isPlaying ? "Pause music" : "Resume music"}
          title={isPlaying ? "Pause" : "Resume"}
        >
          {isPlaying ? <Pause size={17} fill="currentColor" aria-hidden /> : <Play size={17} fill="currentColor" aria-hidden />}
        </button>
        <button
          type="button"
          onClick={() => onControl("next")}
          disabled={!hasTrack || controlsDisabled || cachedCount < 2 || queueIndex >= cachedCount - 1}
          aria-label="Next similar track"
          title="Next track"
        >
          <SkipForward size={17} fill="currentColor" aria-hidden />
        </button>
      </div>
      {playback?.url && (
        <a className="music-player-source" href={playback.url} target="_blank" rel="noopener noreferrer" aria-label="Open track on YouTube" title="Open on YouTube">
          <ExternalLink size={16} aria-hidden />
        </a>
      )}
      <button
        type="button"
        className="music-stop-button"
        onClick={() => onControl("stop")}
        disabled={!hasTrack || controlsDisabled}
        aria-label="Stop music"
        title="Stop"
      >
        <Square size={14} fill="currentColor" aria-hidden />
      </button>
      <MusicProgress
        key={`${playback?.videoId ?? "idle"}:${Math.floor(playback?.currentTime ?? 0)}:${playback?.state ?? "idle"}`}
        playback={playback}
        disabled={!hasTrack || controlsDisabled}
        onSeek={(position) => onControl("seek", position)}
      />
      {controlError && <span className="music-player-error" role="alert">{controlError}</span>}
    </aside>
  );
}
