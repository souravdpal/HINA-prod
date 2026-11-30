"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ChevronDown, Disc3, ExternalLink, Loader2, Maximize2, Minimize2, Music2, Pause, Play, SkipBack, SkipForward, Square,
} from "lucide-react";
import type { MusicPlayerState, MusicTrack } from "../protocol";
import type { MusicPlayback } from "../state";

type MusicControl = "next" | "previous" | "play";
type PlayerState = Exclude<MusicPlayerState, "ended" | "stopped">;

interface YouTubePlayer {
  playVideo(): void;
  pauseVideo(): void;
  stopVideo(): void;
  loadVideoById(videoId: string | { videoId: string; startSeconds?: number }): void;
  cueVideoById(videoId: string | { videoId: string; startSeconds?: number }): void;
  seekTo(seconds: number, allowSeekAhead: boolean): void;
  getCurrentTime(): number;
  getDuration(): number;
  getPlayerState(): number;
  setSize(width: number, height: number): void;
}

interface YouTubeApi {
  Player: new (element: HTMLElement, options: {
    width: number;
    height: number;
    playerVars: Record<string, string | number>;
    events: {
      onReady: (event: { target: YouTubePlayer }) => void;
      onStateChange: (event: { target: YouTubePlayer; data: number }) => void;
      onError: (event: { target: YouTubePlayer; data: number }) => void;
      onAutoplayBlocked: (event: { target: YouTubePlayer }) => void;
    };
  }) => YouTubePlayer;
}

declare global {
  interface Window {
    YT?: YouTubeApi;
    onYouTubeIframeAPIReady?: () => void;
  }
}

const STORAGE_COMPACT_KEY = "hina-music-compact";
const STORAGE_MINIMIZED_KEY = "hina-music-minimized";
const STORAGE_STATE_KEY = "hina-music-state";
const STATE_TTL_MS = 24 * 60 * 60 * 1000;

interface PersistedMusicState {
  playback: MusicPlayback & { currentTime?: number };
  currentTime: number;
  state: PlayerState;
  updatedAt: number;
}

function readPersistedState(): PersistedMusicState | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_STATE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as PersistedMusicState;
    if (!parsed?.playback?.videoId) return null;
    if (Date.now() - (parsed.updatedAt || 0) > STATE_TTL_MS) {
      window.localStorage.removeItem(STORAGE_STATE_KEY);
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function writePersistedState(
  playback: MusicPlayback,
  currentTime: number,
  state: PlayerState,
) {
  try {
    const payload: PersistedMusicState = {
      playback: { ...playback, currentTime },
      currentTime: Math.max(0, currentTime),
      state,
      updatedAt: Date.now(),
    };
    window.localStorage.setItem(STORAGE_STATE_KEY, JSON.stringify(payload));
  } catch {
    /* optional persistence */
  }
}

function clearPersistedState() {
  try {
    window.localStorage.removeItem(STORAGE_STATE_KEY);
  } catch {
    /* optional persistence */
  }
}

let youtubeApi: Promise<YouTubeApi> | null = null;

function loadYouTubeApi(): Promise<YouTubeApi> {
  if (window.YT?.Player) return Promise.resolve(window.YT);
  if (youtubeApi) return youtubeApi;
  youtubeApi = new Promise((resolve, reject) => {
    const previousReady = window.onYouTubeIframeAPIReady;
    window.onYouTubeIframeAPIReady = () => {
      previousReady?.();
      if (window.YT?.Player) resolve(window.YT);
      else reject(new Error("The YouTube player could not be initialized."));
    };
    let script = document.querySelector<HTMLScriptElement>('script[src="https://www.youtube.com/iframe_api"]');
    if (!script) {
      script = document.createElement("script");
      script.src = "https://www.youtube.com/iframe_api";
      script.async = true;
      script.onerror = () => reject(new Error("The YouTube player could not be loaded."));
      document.head.appendChild(script);
    }
  });
  return youtubeApi;
}

interface Props {
  playback: (MusicPlayback & { currentTime?: number }) | null;
  disabled: boolean;
  pending: boolean;
  controlError: string | null;
  onControl: (action: MusicControl, videoId?: string) => boolean;
  reportMusicState: (snapshot: {
    state: MusicPlayerState;
    videoId: string;
    commandId: number;
    currentTime: number;
    duration: number | null;
    errorMessage?: string;
    ytErrorCode?: number;
  }) => boolean;
}

function formatTime(seconds: number) {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

function playerStateName(code: number, fallback: PlayerState): PlayerState {
  if (code === 1) return "playing";
  if (code === 2) return "paused";
  if (code === 3) return "buffering";
  return fallback;
}

function MusicProgress({
  position,
  duration,
  disabled,
  onSeek,
}: {
  position: number;
  duration: number | null;
  disabled: boolean;
  onSeek: (position: number) => void;
}) {
  const [preview, setPreview] = useState<number | null>(null);
  const visiblePosition = preview ?? position;
  const commit = () => {
    if (preview === null) return;
    onSeek(preview);
    setPreview(null);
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
        disabled={disabled || duration === null}
        aria-label="Seek music playback"
        aria-valuetext={duration === null ? "Duration unavailable" : `${formatTime(visiblePosition)} of ${formatTime(duration)}`}
        onChange={(event) => setPreview(Number(event.currentTarget.value))}
        onPointerUp={commit}
        onPointerCancel={commit}
        onKeyUp={commit}
        onBlur={commit}
      />
      <span>{duration === null ? "--:--" : `-${formatTime(Math.max(0, duration - visiblePosition))}`}</span>
    </div>
  );
}

export function MusicNowPlaying({ playback, disabled, pending, controlError, onControl, reportMusicState }: Props) {
  const mountRef = useRef<HTMLDivElement>(null);
  const playerRef = useRef<YouTubePlayer | null>(null);
  const reportRef = useRef(reportMusicState);

  const [restoredState, setRestoredState] = useState<PersistedMusicState | null>(null);
  const [localOverride, setLocalOverride] = useState<(MusicPlayback & { currentTime?: number }) | null>(null);
  const effectivePlayback = localOverride ?? playback ?? restoredState?.playback ?? null;

  const playbackRef = useRef(effectivePlayback);
  const latestState = useRef<PlayerState>(effectivePlayback?.state ?? "loading");
  const lastCommand = useRef<string | null>(null);
  const lastVideoId = useRef<string | null>(null);
  const stopIntent = useRef(false);
  const hasHydratedTrack = useRef(false);
  const positionRef = useRef(0);

  const [playerReady, setPlayerReady] = useState(false);
  const [playerError, setPlayerError] = useState<string | null>(null);
  const [playerState, setPlayerState] = useState<PlayerState>(effectivePlayback?.state ?? "loading");
  const [position, setPosition] = useState(0);
  const [duration, setDuration] = useState<number | null>(effectivePlayback?.duration ?? null);
  const [compact, setCompact] = useState(true);
  const [minimized, setMinimized] = useState(false);
  const [coverFailedFor, setCoverFailedFor] = useState<string | null>(null);

  useEffect(() => {
    playbackRef.current = effectivePlayback;
    reportRef.current = reportMusicState;
  }, [effectivePlayback, reportMusicState]);

  const publishState = useCallback((
    state: MusicPlayerState,
    player = playerRef.current,
    extra?: { errorMessage?: string; ytErrorCode?: number; forceTime?: number },
  ) => {
    const active = playbackRef.current;
    if (!active || !player) return;
    const rawTime = extra?.forceTime ?? Number(player.getCurrentTime());
    const currentTime = Math.max(0, Number.isFinite(rawTime) ? rawTime : positionRef.current);
    const reportedDuration = Number(player.getDuration()) || active.duration || 0;
    reportRef.current({
      state,
      videoId: active.videoId,
      commandId: active.commandId,
      currentTime,
      duration: reportedDuration > 0 ? reportedDuration : null,
      ...extra,
    });
    if (state !== "stopped" && state !== "ended" && state !== "error") {
      writePersistedState(active, currentTime, state);
    }
  }, []);

  // Load persisted UI preferences and last playing track on mount
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      try {
        setCompact(window.localStorage.getItem(STORAGE_COMPACT_KEY) !== "false");
        setMinimized(window.localStorage.getItem(STORAGE_MINIMIZED_KEY) === "true");
      } catch {
        setCompact(true);
        setMinimized(false);
      }
      const saved = readPersistedState();
      if (saved) {
        setRestoredState(saved);
        positionRef.current = saved.currentTime;
        setPosition(saved.currentTime);
        setDuration(saved.playback.duration ?? null);
      }
    });
    return () => window.cancelAnimationFrame(frame);
  }, []);

  // If live playback arrives from backend, clear fallback restoredState / matching localOverride
  useEffect(() => {
    if (playback) {
      const frame = window.requestAnimationFrame(() => {
        setRestoredState(null);
        setLocalOverride(null);
        writePersistedState(
          playback,
          typeof playback.currentTime === "number" ? playback.currentTime : positionRef.current,
          playback.state === "loading" ? latestState.current : playback.state,
        );
      });
      return () => window.cancelAnimationFrame(frame);
    }
    return undefined;
  }, [playback]);

  // Listen for recommendation card clicks so track switches even if parent/backend pending stalls
  useEffect(() => {
    let fallbackTimer: number | null = null;
    const handleSelect = (event: Event) => {
      const detail = (event as CustomEvent<{ track: MusicTrack; accepted: boolean }>).detail;
      if (!detail?.track?.videoId) return;
      const { track, accepted } = detail;

      const applyFallback = () => {
        const base = playbackRef.current;
        const tracks = base?.tracks?.length ? base.tracks : [track];
        const existingIndex = tracks.findIndex((t) => t.videoId === track.videoId);
        const nextTracks = existingIndex >= 0 ? tracks : [track, ...tracks];
        const nextIndex = existingIndex >= 0 ? existingIndex : 0;
        const nextPlayback: MusicPlayback & { currentTime?: number } = {
          ...(base ?? {
            commandId: Date.now(),
            queueIndex: 0,
            tracks: nextTracks,
            state: "loading",
            videoId: track.videoId,
            title: track.title,
            artist: track.artist,
            url: track.url,
            duration: track.duration ?? null,
            yt_ui: "show",
          }),
          videoId: track.videoId,
          title: track.title,
          artist: track.artist,
          url: track.url,
          duration: track.duration ?? null,
          tracks: nextTracks,
          queueIndex: nextIndex,
          commandId: (base?.commandId ?? 0) + 1,
          state: "loading",
          currentTime: 0,
          yt_ui: base?.yt_ui ?? "show",
        };
        setLocalOverride(nextPlayback);
        writePersistedState(nextPlayback, 0, "loading");
      };

      if (fallbackTimer !== null) {
        window.clearTimeout(fallbackTimer);
        fallbackTimer = null;
      }

      if (!accepted) {
        applyFallback();
      } else {
        fallbackTimer = window.setTimeout(() => {
          if (playbackRef.current?.videoId !== track.videoId) {
            applyFallback();
          }
        }, 800);
      }
    };

    window.addEventListener("hina-music-select", handleSelect);
    return () => {
      window.removeEventListener("hina-music-select", handleSelect);
      if (fallbackTimer !== null) window.clearTimeout(fallbackTimer);
    };
  }, []);

  // Initialize hidden YouTube iframe once (with all YouTube controls disabled)
  useEffect(() => {
    let active = true;
    void loadYouTubeApi().then((api) => {
      if (!active || !mountRef.current) return;
      const player = new api.Player(mountRef.current, {
        width: 240,
        height: 240,
        playerVars: {
          autoplay: 0,
          controls: 0,
          disablekb: 1,
          fs: 0,
          iv_load_policy: 3,
          modestbranding: 1,
          enablejsapi: 1,
          origin: window.location.origin,
          playsinline: 1,
          rel: 0,
        },
        events: {
          onReady: (event) => {
            playerRef.current = event.target;
            setPlayerReady(true);
            setPlayerError(null);
          },
          onStateChange: (event) => {
            if (stopIntent.current && (event.data === -1 || event.data === 2)) return;
            if (event.data === 1 || event.data === 2 || event.data === 3) {
              hasHydratedTrack.current = true;
            }
            const next = event.data === 0 ? "ended" : playerStateName(event.data, latestState.current);
            if (next !== "ended") latestState.current = next;
            setPlayerState(next === "ended" ? "paused" : next);
            if (event.data === 0) {
              clearPersistedState();
              publishState("ended", event.target);
            } else if (event.data === 1 || event.data === 2 || event.data === 3) {
              publishState(next, event.target);
            }
          },
          onError: (event) => {
            const message = event.data === 101 || event.data === 150
              ? "This video is unavailable for embedded playback. Choose another result."
              : event.data === 5
                ? "YouTube could not play this video in the browser."
                : `YouTube player error (${event.data}).`;
            latestState.current = "error";
            setPlayerState("error");
            setPlayerError(message);
            publishState("error", event.target, { errorMessage: message, ytErrorCode: event.data });
          },
          onAutoplayBlocked: (event) => {
            latestState.current = "blocked";
            setPlayerState("blocked");
            publishState("blocked", event.target, { errorMessage: "Press Play to start this video." });
          },
        },
      });
      playerRef.current = player;
    }).catch((error: unknown) => {
      if (active) setPlayerError(error instanceof Error ? error.message : "The YouTube player could not be loaded.");
    });
    return () => {
      active = false;
      playerRef.current = null;
    };
  }, [publishState]);

  // Load or resume track when playback or playerReady changes
  useEffect(() => {
    const active = effectivePlayback;
    const player = playerRef.current;
    if (!playerReady || !player) return;
    if (!active) {
      if (lastCommand.current !== null || lastVideoId.current !== null) {
        if (typeof player.stopVideo === "function") player.stopVideo();
      }
      lastCommand.current = null;
      lastVideoId.current = null;
      hasHydratedTrack.current = false;
      return;
    }

    const command = `${active.videoId}:${active.commandId}`;
    const isSameCommand = lastCommand.current === command && lastVideoId.current === active.videoId;
    if (isSameCommand) {
      if (active.state !== "loading" && active.state !== "buffering" && hasHydratedTrack.current) {
        const ytCode = player.getPlayerState();
        // Avoid flipping local UI state if YouTube is actively playing/paused
        if (ytCode !== 1 && ytCode !== 2) {
          latestState.current = active.state;
          setPlayerState(active.state);
        }
      }
      return;
    }

    const isInitialMountRestore = lastCommand.current === null && lastVideoId.current === null;
    lastCommand.current = command;
    lastVideoId.current = active.videoId;
    stopIntent.current = false;
    hasHydratedTrack.current = false;
    setCoverFailedFor(null);
    setPlayerError(null);
    setDuration(active.duration ?? null);

    // Determine resume time from backend or localStorage if restoring on refresh
    const saved = readPersistedState();
    const savedTimeForTrack = saved && saved.playback.videoId === active.videoId ? saved.currentTime : 0;
    const backendTime = typeof active.currentTime === "number" && active.currentTime > 0 ? active.currentTime : 0;
    const startSeconds = isInitialMountRestore
      ? Math.max(backendTime, savedTimeForTrack)
      : backendTime;

    positionRef.current = startSeconds;
    setPosition(startSeconds);

    const wasPausedOnRefresh = isInitialMountRestore && (active.state === "paused" || saved?.state === "paused");
    if (wasPausedOnRefresh) {
      latestState.current = "paused";
      setPlayerState("paused");
      if (typeof player.cueVideoById === "function") player.cueVideoById({ videoId: active.videoId, startSeconds: Math.floor(startSeconds) });
      hasHydratedTrack.current = true;
      publishState("paused", player, { forceTime: startSeconds });
    } else {
      latestState.current = "loading";
      setPlayerState("loading");
      if (typeof player.loadVideoById === "function") player.loadVideoById({ videoId: active.videoId, startSeconds: Math.floor(startSeconds) });
    }

    // YouTube sometimes leaves hidden players in CUED/UNSTARTED without firing
    // an error or state event. Never leave the UI spinning forever: surface an
    // actionable blocked state so the user can start playback from a gesture.
    const requestedCommand = command;
    const loadTimeout = window.setTimeout(() => {
      const current = playbackRef.current;
      const currentPlayer = playerRef.current;
      if (!current || !currentPlayer || `${current.videoId}:${current.commandId}` !== requestedCommand) return;
      const state = currentPlayer.getPlayerState?.();
      if ((state === -1 || state === 5) && !hasHydratedTrack.current) {
        const message = "Playback did not start automatically. Press Play to start this track.";
        latestState.current = "blocked";
        setPlayerState("blocked");
        setPlayerError(message);
        publishState("blocked", currentPlayer, { errorMessage: message });
      }
    }, 12_000);
    return () => window.clearTimeout(loadTimeout);
  }, [effectivePlayback, playerReady, publishState]);

  // Poll playback time & sync state with backend + localStorage
  useEffect(() => {
    if (!playerReady) return;
    let lastReportAt = 0;

    const syncNow = (force = false) => {
      const player = playerRef.current;
      const active = playbackRef.current;
      if (!player || !active || stopIntent.current) return;
      if (typeof player.getPlayerState !== "function") return;

      const ytCode = player.getPlayerState();
      const isSettled = ytCode === 1 || ytCode === 2 || ytCode === 3;
      if (!isSettled && !hasHydratedTrack.current) return;

      const current = typeof player.getCurrentTime === "function" ? Number(player.getCurrentTime()) : positionRef.current;
      const total = typeof player.getDuration === "function" ? (Number(player.getDuration()) || 0) : 0;
      if (total > 0) {
        setDuration((value) => (value === null || Math.abs(value - total) > 0.5 ? total : value));
      }
      if (Number.isFinite(current) && current >= 0 && isSettled) {
        positionRef.current = current;
        setPosition(current);
      }

      const now = Date.now();
      if (force || now - lastReportAt >= 2000) {
        const actual = playerStateName(ytCode, latestState.current);
        latestState.current = actual;
        if (isSettled) {
          publishState(actual, player);
        } else {
          writePersistedState(active, positionRef.current, latestState.current);
        }
        lastReportAt = now;
      }
    };

    const timer = window.setInterval(() => syncNow(false), 400);
    const handleFlush = () => syncNow(true);
    const handleVisibility = () => {
      if (document.visibilityState === "hidden") syncNow(true);
    };

    window.addEventListener("pagehide", handleFlush);
    window.addEventListener("beforeunload", handleFlush);
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      window.clearInterval(timer);
      window.removeEventListener("pagehide", handleFlush);
      window.removeEventListener("beforeunload", handleFlush);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [playerReady, publishState]);

  const seek = (target: number) => {
    const player = playerRef.current;
    if (!player || typeof player.seekTo !== "function") return;
    player.seekTo(target, true);
    positionRef.current = target;
    setPosition(target);
    const ytCode = typeof player.getPlayerState === "function" ? player.getPlayerState() : -1;
    publishState(playerStateName(ytCode, latestState.current), player, { forceTime: target });
  };

  const togglePlayback = () => {
    const player = playerRef.current;
    if (!player) return;
    if (playerState === "playing") {
      if (typeof player.pauseVideo === "function") player.pauseVideo();
      latestState.current = "paused";
      setPlayerState("paused");
      publishState("paused", player);
    } else {
      stopIntent.current = false;
      if (typeof player.playVideo === "function") player.playVideo();
    }
  };

  const stopPlayback = () => {
    const player = playerRef.current;
    if (!player || !effectivePlayback) return;
    stopIntent.current = true;
    hasHydratedTrack.current = false;
    player.stopVideo();
    latestState.current = "paused";
    setPlayerState("paused");
    positionRef.current = 0;
    setPosition(0);
    clearPersistedState();
    setRestoredState(null);
    setLocalOverride(null);
    publishState("stopped", player, { forceTime: 0 });
  };

  const toggleCompact = () => {
    setCompact((value) => {
      const next = !value;
      try { window.localStorage.setItem(STORAGE_COMPACT_KEY, String(next)); } catch { /* optional preference */ }
      return next;
    });
  };

  const toggleMinimized = () => {
    setMinimized((value) => {
      const next = !value;
      try { window.localStorage.setItem(STORAGE_MINIMIZED_KEY, String(next)); } catch { /* optional preference */ }
      return next;
    });
  };

  const isPlaying = playerState === "playing";
  const isLoading = playerState === "loading" || playerState === "buffering";
  const hasTrack = effectivePlayback !== null;
  const cachedCount = effectivePlayback?.tracks.length ?? 0;
  const queueIndex = effectivePlayback?.queueIndex ?? 0;
  const queuePosition = cachedCount ? Math.min(queueIndex + 1, cachedCount) : 1;
  const statusLabel = !hasTrack ? "READY FOR MUSIC"
    : playerState === "blocked" ? "PRESS PLAY TO START"
      : playerState === "error" ? "PLAYBACK ISSUE"
        : isLoading ? "LOADING"
          : isPlaying ? "NOW PLAYING" : "PAUSED";
  const coverUrl = effectivePlayback?.videoId && coverFailedFor !== effectivePlayback.videoId
    ? `https://i.ytimg.com/vi/${effectivePlayback.videoId}/hqdefault.jpg`
    : null;

  return (
    <>
      {/* Keep YouTube iframe permanently mounted & hidden with controls disabled so audio never interrupts */}
      <div className="music-hidden-iframe" aria-hidden="true">
        <div ref={mountRef} />
      </div>

      {minimized ? (
        <button
          type="button"
          className="music-mini-fab"
          data-state={hasTrack ? playerState : "idle"}
          onClick={toggleMinimized}
          aria-label={hasTrack ? `Expand music player (${effectivePlayback.title})` : "Expand music player"}
          title={hasTrack ? `${effectivePlayback.title} — Click to expand` : "Expand music player"}
        >
          {coverUrl ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={coverUrl} alt="" onError={() => setCoverFailedFor(effectivePlayback?.videoId ?? null)} />
          ) : (
            <Disc3 size={22} className={isPlaying ? "music-mini-spin" : undefined} aria-hidden />
          )}
          <span className="music-mini-badge" aria-hidden>
            {isLoading ? <Loader2 size={11} className="spin" /> : isPlaying ? <Music2 size={11} /> : <Play size={10} fill="currentColor" />}
          </span>
        </button>
      ) : (
        <aside
          className="music-player-card"
          data-state={hasTrack ? playerState : "idle"}
          data-compact={compact}
          aria-label={hasTrack ? `${isPlaying ? "Now playing" : "Music player"}: ${effectivePlayback.title}` : "Music player"}
        >
          <div className="music-iframe-shell" aria-label="Track cover art">
            {coverUrl ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                className="music-cover-img"
                src={coverUrl}
                alt={effectivePlayback?.title ?? "Album cover"}
                onError={() => setCoverFailedFor(effectivePlayback?.videoId ?? null)}
              />
            ) : (
              <div className="music-cover-fallback" aria-hidden>
                <Music2 size={24} />
              </div>
            )}
            {hasTrack && (!playerReady || isLoading) && (
              <div className="music-iframe-preview" aria-label={`Loading ${effectivePlayback.title}`}>
                <span><Loader2 size={13} aria-hidden /></span>
              </div>
            )}
          </div>

          <div className="music-player-copy">
            <span className="music-player-eyebrow">
              <span className="music-player-dot" />
              {statusLabel}
              {isLoading && <Loader2 className="music-player-spinner" size={11} aria-hidden />}
              {cachedCount > 1 && <span className="music-queue-count">{queuePosition} / {cachedCount} · Mix</span>}
            </span>
            <strong title={effectivePlayback?.title}>{effectivePlayback?.title ?? "Hina Music"}</strong>
            <span className="music-player-artist">{effectivePlayback?.artist ?? (hasTrack ? " " : "Search a song or choose a recommendation")}</span>
          </div>

          <div className="music-player-controls" aria-label="Playback controls">
            <button
              type="button"
              onClick={() => onControl("previous")}
              disabled={!hasTrack || disabled || cachedCount < 2 || queueIndex <= 0}
              aria-label="Previous track"
              title="Previous track"
            >
              <SkipBack size={16} fill="currentColor" aria-hidden />
            </button>
            <button
              type="button"
              className="music-play-button"
              onClick={togglePlayback}
              disabled={!playerReady || !hasTrack}
              aria-label={isPlaying ? "Pause music" : "Play music"}
              title={isPlaying ? "Pause" : "Play"}
            >
              {isLoading ? <Loader2 className="music-player-spinner" size={16} aria-hidden /> : isPlaying ? <Pause size={16} fill="currentColor" aria-hidden /> : <Play size={16} fill="currentColor" aria-hidden />}
            </button>
            <button
              type="button"
              onClick={() => onControl("next")}
              disabled={!hasTrack || disabled || cachedCount < 2 || queueIndex >= cachedCount - 1}
              aria-label="Next track"
              title="Next track"
            >
              <SkipForward size={16} fill="currentColor" aria-hidden />
            </button>
          </div>

          <button
            type="button"
            className="music-compact-button"
            onClick={toggleCompact}
            aria-pressed={compact}
            aria-label={compact ? "Expand music player" : "Make music player compact"}
            title={compact ? "Expand player" : "Compact player"}
          >
            {compact ? <Maximize2 size={14} aria-hidden /> : <Minimize2 size={14} aria-hidden />}
          </button>

          <button
            type="button"
            className="music-minimize-button"
            onClick={toggleMinimized}
            aria-label="Minimize player to floating icon"
            title="Minimize to icon"
          >
            <ChevronDown size={15} aria-hidden />
          </button>

          {effectivePlayback?.url && (
            <a
              className="music-player-source"
              href={effectivePlayback.url}
              target="_blank"
              rel="noopener noreferrer"
              aria-label="Open track on YouTube"
              title="Open on YouTube"
            >
              <ExternalLink size={14} aria-hidden />
            </a>
          )}

          <button
            type="button"
            className="music-stop-button"
            onClick={stopPlayback}
            disabled={!playerReady || !hasTrack}
            aria-label="Stop music"
            title="Stop"
          >
            <Square size={13} fill="currentColor" aria-hidden />
          </button>

          <MusicProgress position={position} duration={duration} disabled={!playerReady || !hasTrack} onSeek={seek} />

          {(controlError || playerError || effectivePlayback?.errorMessage || (playerState === "blocked" ? "Press Play to start YouTube playback." : null)) && (
            <span className="music-player-error" role="status">
              {playerError ?? effectivePlayback?.errorMessage ?? controlError ?? "Press Play to start YouTube playback."}
            </span>
          )}
          {!playerReady && !playerError && (
            <span className="music-player-init"><Music2 size={11} aria-hidden /> Connecting to YouTube…</span>
          )}
          {pending && hasTrack && (
            <span className="music-player-syncing" aria-hidden />
          )}
        </aside>
      )}
    </>
  );
}
