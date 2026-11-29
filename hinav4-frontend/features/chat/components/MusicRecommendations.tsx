"use client";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, Headphones, Loader2, Play, Search, Sparkles, X } from "lucide-react";
import { useMusicPlayback } from "../music-context";
import type { MusicTrack } from "../protocol";

interface SearchOptions {
  offset?: number;
  limit?: number;
  append?: boolean;
}

interface Props {
  tracks: MusicTrack[];
  disabled: boolean;
  pending: boolean;
  onPlay: (videoId: string) => boolean;
  searchResults?: MusicTrack[];
  searchPending?: boolean;
  searchHasMore?: boolean;
  searchError?: string | null;
  onSearch?: (query: string, options?: SearchOptions) => boolean;
  recommendationsHasMore?: boolean;
  recommendationsPending?: boolean;
  onLoadMoreRecommendations?: (offset: number, limit?: number) => boolean;
}

interface SearchCue {
  query: string;
  count: number;
  lastSearched: number;
}

interface CachedTrack extends MusicTrack {
  sourceQuery?: string;
  cachedAt: number;
}

const EMPTY_TRACKS: MusicTrack[] = [];
const STORAGE_QUERIES_KEY = "hina-music-search-queries";
const STORAGE_TRACK_CACHE_KEY = "hina-music-track-cache";
const MAX_CUES = 20;
const MAX_CACHED_TRACKS = 200;
const PAGE_SIZE = 15;
const TITLE_NOISE = new Set([
  "official", "video", "audio", "music", "lyrics", "lyric", "visualizer",
  "visualiser", "hd", "uhd", "4k", "hq", "remastered", "remaster",
  "live", "version", "explicit", "clean", "topic", "vevo", "shorts", "full",
]);

function tokenize(value: string): string[] {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9\s]+/g, " ")
    .split(/\s+/)
    .filter((token) => token.length > 1);
}

function normalizedTitleKey(title: string): string {
  return tokenize(title).filter((t) => !TITLE_NOISE.has(t)).sort().join(" ");
}

function isSameSongVariant(leftTitle: string, rightTitle: string): boolean {
  const left = normalizedTitleKey(leftTitle);
  const right = normalizedTitleKey(rightTitle);
  if (!left || !right) return false;
  if (left === right) return true;
  if (left.length >= 5 && (left.includes(right) || right.includes(left))) return true;
  const a = new Set(left.split(" "));
  const b = new Set(right.split(" "));
  const overlap = [...a].filter((t) => b.has(t)).length;
  return overlap / Math.max(a.size, b.size) >= 0.75;
}

function tokenOverlapScore(query: string, target: string): number {
  const qTokens = tokenize(query);
  const tTokens = new Set(tokenize(target));
  if (!qTokens.length || !tTokens.size) return 0;
  let hits = 0;
  for (const token of qTokens) {
    if (tTokens.has(token)) hits += 1;
    else {
      for (const candidate of tTokens) {
        if (candidate.includes(token) || token.includes(candidate)) {
          hits += 0.6;
          break;
        }
      }
    }
  }
  return hits / qTokens.length;
}

function readCues(): SearchCue[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_QUERIES_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function saveCue(query: string): SearchCue[] {
  const cleaned = query.trim().replace(/\s+/g, " ");
  if (!cleaned) return readCues();
  const normalized = cleaned.toLowerCase();
  const existing = readCues();
  const now = Date.now();
  const index = existing.findIndex((item) => item.query.toLowerCase() === normalized);
  let next: SearchCue[];
  if (index >= 0) {
    next = existing.map((item, i) => (
      i === index ? { query: cleaned, count: item.count + 1, lastSearched: now } : item
    ));
  } else {
    next = [{ query: cleaned, count: 1, lastSearched: now }, ...existing];
  }
  next = next.sort((a, b) => b.lastSearched - a.lastSearched).slice(0, MAX_CUES);
  try {
    window.localStorage.setItem(STORAGE_QUERIES_KEY, JSON.stringify(next));
  } catch {
    /* optional persistence */
  }
  return next;
}

function readTrackCache(): CachedTrack[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_TRACK_CACHE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function mergeIntoTrackCache(incoming: MusicTrack[], sourceQuery?: string): CachedTrack[] {
  if (!incoming.length) return readTrackCache();
  const now = Date.now();
  const map = new Map<string, CachedTrack>();
  for (const item of readTrackCache()) {
    if (item?.videoId) map.set(item.videoId, item);
  }
  for (const track of incoming) {
    if (!track?.videoId) continue;
    const prev = map.get(track.videoId);
    map.set(track.videoId, {
      ...prev,
      ...track,
      sourceQuery: sourceQuery || prev?.sourceQuery,
      cachedAt: now,
    });
  }
  const merged = Array.from(map.values())
    .sort((a, b) => b.cachedAt - a.cachedAt)
    .slice(0, MAX_CACHED_TRACKS);
  try {
    window.localStorage.setItem(STORAGE_TRACK_CACHE_KEY, JSON.stringify(merged));
  } catch {
    /* optional persistence */
  }
  return merged;
}

export function MusicRecommendations({
  tracks,
  disabled,
  pending,
  onPlay,
  searchResults = EMPTY_TRACKS,
  searchPending = false,
  searchHasMore = false,
  searchError = null,
  onSearch,
  recommendationsHasMore = false,
  recommendationsPending = false,
  onLoadMoreRecommendations,
}: Props) {
  const playback = useMusicPlayback();
  const [failedArtwork, setFailedArtwork] = useState<string[]>([]);
  const [switchingId, setSwitchingId] = useState<string | null>(null);
  const [queryInput, setQueryInput] = useState("");
  const [activeSearch, setActiveSearch] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const [cues, setCues] = useState<SearchCue[]>([]);
  const [cachedTracks, setCachedTracks] = useState<CachedTrack[]>([]);
  const [nowMs, setNowMs] = useState(0);
  const [visibleLimit, setVisibleLimit] = useState(PAGE_SIZE);
  const [collapsed, setCollapsed] = useState(false);
  const listRef = useRef<HTMLDivElement | null>(null);
  const sentinelRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      setNowMs(Date.now());
      setCues(readCues());
      setCachedTracks(readTrackCache());
    });
    return () => window.cancelAnimationFrame(frame);
  }, []);

  useEffect(() => {
    if (!tracks.length) return;
    const frame = window.requestAnimationFrame(() => {
      setNowMs(Date.now());
      setCachedTracks(mergeIntoTrackCache(tracks));
    });
    return () => window.cancelAnimationFrame(frame);
  }, [tracks]);

  useEffect(() => {
    if (!playback?.tracks?.length) return;
    const frame = window.requestAnimationFrame(() => setCachedTracks(mergeIntoTrackCache(playback.tracks, playback.title)));
    return () => window.cancelAnimationFrame(frame);
  }, [playback?.tracks, playback?.title]);

  useEffect(() => {
    if (!searchResults.length) return;
    const frame = window.requestAnimationFrame(() => {
      setNowMs(Date.now());
      setCachedTracks(mergeIntoTrackCache(searchResults, activeSearch || undefined));
    });
    return () => window.cancelAnimationFrame(frame);
  }, [searchResults, activeSearch]);

  useEffect(() => {
    if (pending) return;
    const frame = window.requestAnimationFrame(() => setSwitchingId(null));
    return () => window.cancelAnimationFrame(frame);
  }, [pending, tracks]);

  useEffect(() => {
    if (!switchingId) return;
    const timer = window.setTimeout(() => setSwitchingId(null), 900);
    return () => window.clearTimeout(timer);
  }, [switchingId]);

  const { allDedupedTracks, displayedTracks } = useMemo(() => {
    const currentVideoId = playback?.videoId;
    const currentTitle = playback?.title ?? "";
    const currentArtist = playback?.artist ?? "";
    const searchKey = activeSearch.trim();

    if (searchKey) {
      // Search mode: show live searchResults + matching cachedTracks only (never leak unrelated "For you" tracks)
      const searchPool = new Map<string, { track: MusicTrack; score: number }>();
      searchResults.forEach((track, idx) => {
        if (!track?.videoId) return;
        searchPool.set(track.videoId, { track, score: 1000 - idx });
      });

      for (const cached of cachedTracks) {
        if (!cached?.videoId || searchPool.has(cached.videoId)) continue;
        const haystack = `${cached.title} ${cached.artist ?? ""} ${cached.sourceQuery ?? ""}`;
        const overlap = tokenOverlapScore(searchKey, haystack);
        if (overlap >= 0.35) {
          searchPool.set(cached.videoId, { track: cached, score: overlap * 10 });
        }
      }

      const sortedSearch = Array.from(searchPool.values()).sort((a, b) => b.score - a.score);
      const dedupedSearch: MusicTrack[] = [];
      for (const item of sortedSearch) {
        if (dedupedSearch.some((kept) => isSameSongVariant(kept.title, item.track.title))) continue;
        dedupedSearch.push(item.track);
      }

      return {
        allDedupedTracks: dedupedSearch,
        displayedTracks: dedupedSearch.slice(0, visibleLimit),
      };
    }

    // "For you" mode: mix backend recommendations + cached tracks using artist & search-cue affinity
    const pool = new Map<string, CachedTrack>();
    tracks.forEach((t, idx) => {
      if (t?.videoId) {
        pool.set(t.videoId, { ...t, cachedAt: nowMs + 500 - idx });
      }
    });
    cachedTracks.forEach((t) => {
      if (t?.videoId && !pool.has(t.videoId)) {
        pool.set(t.videoId, t);
      }
    });

    const recIds = new Set(tracks.map((r) => r.videoId));
    const scored = Array.from(pool.values())
      .filter((t) => t.videoId !== currentVideoId)
      .filter((t) => !currentTitle || !isSameSongVariant(currentTitle, t.title))
      .map((track) => {
        const haystack = `${track.title} ${track.artist ?? ""} ${track.sourceQuery ?? ""}`;
        let score = 0;

        if (currentArtist) {
          if (track.artist && currentArtist.toLowerCase() === track.artist.toLowerCase()) {
            score += 1.6;
          } else {
            score += tokenOverlapScore(currentArtist, haystack) * 1.4;
          }
        }

        for (const cue of cues) {
          if (currentTitle && isSameSongVariant(currentTitle, cue.query)) continue;
          const ageDays = nowMs > 0 ? Math.max(0, (nowMs - cue.lastSearched) / 86400000) : 0;
          const cueWeight = Math.log1p(cue.count) * Math.exp(-ageDays / 21);
          const overlap = tokenOverlapScore(cue.query, haystack);
          if (overlap > 0.25) {
            score += overlap * Math.min(2.2, 0.7 + cueWeight * 0.6);
          }
        }

        if (recIds.has(track.videoId)) {
          score += 1.2;
        }

        return { track, score };
      });

    scored.sort((a, b) => b.score - a.score);

    const deduped: MusicTrack[] = [];
    for (const item of scored) {
      if (deduped.some((kept) => isSameSongVariant(kept.title, item.track.title))) continue;
      deduped.push(item.track);
    }

    return {
      allDedupedTracks: deduped,
      displayedTracks: deduped.slice(0, visibleLimit),
    };
  }, [activeSearch, cachedTracks, cues, nowMs, playback?.artist, playback?.title, playback?.videoId, searchResults, tracks, visibleLimit]);

  const canRevealMoreLocal = displayedTracks.length < allDedupedTracks.length;
  const canFetchMoreRemote = activeSearch
    ? Boolean(onSearch && searchHasMore && !searchPending)
    : Boolean(onLoadMoreRecommendations && recommendationsHasMore && !recommendationsPending);

  const handleLoadMore = useCallback(() => {
    if (canRevealMoreLocal) {
      setVisibleLimit((prev) => prev + PAGE_SIZE);
    }
    if (activeSearch) {
      if (onSearch && searchHasMore && !searchPending) {
        onSearch(activeSearch, {
          offset: searchResults.length,
          limit: PAGE_SIZE,
          append: true,
        });
      }
    } else if (onLoadMoreRecommendations && recommendationsHasMore && !recommendationsPending) {
      onLoadMoreRecommendations(tracks.length, PAGE_SIZE);
    }
  }, [
    activeSearch,
    canRevealMoreLocal,
    onLoadMoreRecommendations,
    onSearch,
    recommendationsHasMore,
    recommendationsPending,
    searchHasMore,
    searchPending,
    searchResults.length,
    tracks.length,
  ]);

  useEffect(() => {
    const sentinel = sentinelRef.current;
    if (!sentinel) return;
    if (!canRevealMoreLocal && !canFetchMoreRemote) return;

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          handleLoadMore();
        }
      },
      {
        root: listRef.current,
        rootMargin: "120px",
        threshold: 0.05,
      },
    );

    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [canFetchMoreRemote, canRevealMoreLocal, handleLoadMore]);

  const handleSearchSubmit = (event: FormEvent) => {
    event.preventDefault();
    const trimmed = queryInput.trim().replace(/\s+/g, " ");
    if (!trimmed) {
      setActiveSearch("");
      setLocalError(null);
      setVisibleLimit(PAGE_SIZE);
      return;
    }
    const updatedCues = saveCue(trimmed);
    setCues(updatedCues);
    setActiveSearch(trimmed);
    setVisibleLimit(PAGE_SIZE);
    if (!onSearch) {
      setLocalError("Live search is not connected in the parent component (missing onSearch prop).");
      return;
    }
    setLocalError(null);
    const sent = onSearch(trimmed, { offset: 0, limit: PAGE_SIZE, append: false });
    if (!sent) {
      setLocalError("Could not send search request. Check WebSocket connection.");
    }
  };

  const clearSearch = () => {
    setQueryInput("");
    setActiveSearch("");
    setLocalError(null);
    setVisibleLimit(PAGE_SIZE);
  };

  const handleSelect = (track: MusicTrack) => {
    if (disabled) return;
    setSwitchingId(track.videoId);
    setCachedTracks(mergeIntoTrackCache([track], activeSearch || track.title));
    const accepted = onPlay(track.videoId);
    window.dispatchEvent(
      new CustomEvent("hina-music-select", {
        detail: { track, accepted },
      }),
    );
    if (!accepted) {
      setSwitchingId(null);
    }
  };

  const visibleError = localError || searchError;
  const isLoadingMore = (activeSearch && searchPending && displayedTracks.length > 0)
    || (!activeSearch && recommendationsPending);

  return (
    <section className="sidebar-music" aria-labelledby="sidebar-music-title">
      <div className="sidebar-music-heading" id="sidebar-music-title">
        <button type="button" className="sidebar-music-heading-toggle" aria-expanded={!collapsed} onClick={() => setCollapsed((value) => !value)}>
          <span><Sparkles size={13} aria-hidden /><strong>{activeSearch ? "Search results" : "For you"}</strong></span>
          {allDedupedTracks.length > 0 && <small>{allDedupedTracks.length}</small>}
          <ChevronDown size={14} aria-hidden />
        </button>
      </div>

      {!collapsed && <div className="sidebar-music-content">
      <form className="sidebar-music-search" onSubmit={handleSearchSubmit} role="search" aria-label="Search music recommendations">
        <Search size={12} className="sidebar-music-search-icon" aria-hidden />
        <input
          type="text"
          value={queryInput}
          onChange={(e) => {
            const val = e.currentTarget.value;
            setQueryInput(val);
            if (!val.trim()) {
              setActiveSearch("");
              setLocalError(null);
              setVisibleLimit(PAGE_SIZE);
            }
          }}
          placeholder="Search songs, artists…"
          aria-label="Search music"
          disabled={disabled}
        />
        {(queryInput || activeSearch) && (
          <button
            type="button"
            className="sidebar-music-search-clear"
            onClick={clearSearch}
            aria-label="Clear music search"
            title="Clear search"
          >
            <X size={11} aria-hidden />
          </button>
        )}
      </form>

      {searchPending && displayedTracks.length === 0 && (
        <p className="sidebar-music-status">
          <Loader2 size={11} className="spin" aria-hidden /> Searching YouTube for &ldquo;{activeSearch}&rdquo;…
        </p>
      )}
      {visibleError && <p className="sidebar-music-status sidebar-music-status--error">{visibleError}</p>}

      {displayedTracks.length ? (
        <div className="sidebar-music-list" ref={listRef}>
          {displayedTracks.map((track) => {
            const failed = failedArtwork.includes(track.videoId);
            const isSwitching = switchingId === track.videoId;
            return (
              <button
                className="sidebar-music-track"
                key={track.videoId}
                type="button"
                disabled={disabled}
                data-switching={isSwitching || undefined}
                onClick={() => handleSelect(track)}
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
                  <span className="sidebar-music-play">
                    {isSwitching ? <Loader2 size={12} className="spin" aria-hidden /> : <Play size={12} fill="currentColor" aria-hidden />}
                  </span>
                </span>
                <span className="sidebar-music-copy">
                  <strong>{track.title}</strong>
                  <small>{track.artist || "Related to your mix"}</small>
                </span>
              </button>
            );
          })}

          {(canRevealMoreLocal || canFetchMoreRemote || isLoadingMore) && (
            <div ref={sentinelRef} className="sidebar-music-sentinel" aria-hidden={!isLoadingMore}>
              {isLoadingMore && (
                <p className="sidebar-music-status">
 clea                 <Loader2 size={11} className="spin" aria-hidden /> Loading more tracks…
                </p>
              )}
            </div>
          )}
        </div>
      ) : (
        <p className="sidebar-music-empty">
          {activeSearch && !searchPending
            ? `No tracks found for "${activeSearch}".`
            : !activeSearch
              ? "Play or search a song to get related picks here."
              : null}
        </p>
      )}
      </div>}
    </section>
  );
}
