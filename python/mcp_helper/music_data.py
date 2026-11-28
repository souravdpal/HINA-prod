"""Persistent music discovery, listening history, search cues, ranking and recommendations.

Discovery URLs are intentionally confined to ``discovery_cache``. Neither
``listening_history`` nor ``rankings`` has a URL/stream-link column.
"""

from __future__ import annotations

import difflib
import math
import re
import sqlite3
import time
from pathlib import Path
from typing import Any


DB_PATH = Path(__file__).resolve().with_name("music_data.db")
CACHE_TTL_SECONDS = 30 * 24 * 60 * 60
NOISE_PHRASES = (
    "official music video", "official video", "official audio", "music video",
    "lyrics video", "lyric video", "visualizer", "sped up", "speed up",
    "slowed reverb", "slowed + reverb", "slowed and reverb", "8d audio",
)
NOISE_WORDS = {
    "official", "video", "audio", "music", "lyrics", "lyric", "visualizer",
    "visualiser", "hd", "uhd", "4k", "hq", "remastered", "remaster",
    "slowed", "reverb", "sped", "up", "speed", "8d", "live", "version",
    "explicit", "clean", "topic", "vevo", "shorts", "full", "track",
}


def normalize_title(title: str) -> str:
    """Normalize title variants while retaining actual song-name tokens."""
    value = re.sub(
        r"(?:https?://|www\.)\S+|\b(?:youtube\.com|youtu\.be)/\S+",
        " ", str(title or ""), flags=re.IGNORECASE,
    )
    value = value.casefold().replace("&", " and ")
    value = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", value)
    for phrase in NOISE_PHRASES:
        value = re.sub(rf"\b{re.escape(phrase)}\b", " ", value)
    value = re.sub(r"\b(?:feat|ft)\.?\b.*$", " ", value)
    words = re.findall(r"[a-z0-9]+", value)
    return " ".join(word for word in words if word not in NOISE_WORDS)


def canonical_title(title: str, artist: str = "") -> str:
    """Use the track side of conventional ``Artist - Title`` labels."""
    raw = str(title or "").strip()
    parts = re.split(r"\s+[–—-]\s+", raw, maxsplit=1)
    candidate = parts[-1] if len(parts) == 2 else raw
    artist_key = normalize_title(artist)
    if len(parts) == 2 and artist_key:
        left_key, right_key = normalize_title(parts[0]), normalize_title(parts[1])
        if left_key == artist_key:
            candidate = parts[1]
        elif right_key == artist_key:
            candidate = parts[0]
    normalized = normalize_title(candidate)
    if artist_key and normalized.startswith(artist_key + " "):
        normalized = normalized[len(artist_key) + 1:]
    return normalized or normalize_title(raw) or "untitled"


def _token_similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    a, b = set(left.split()), set(right.split())
    if not a or not b:
        return 1.0 if left == right else 0.0
    jaccard = len(a & b) / len(a | b)
    coverage = len(a & b) / min(len(a), len(b))
    edit = difflib.SequenceMatcher(None, left, right).ratio()
    compact_edit = difflib.SequenceMatcher(None, "".join(sorted(a)), "".join(sorted(b))).ratio()
    return max(jaccard, coverage * 0.84, edit * 0.78, compact_edit * 0.86)


def _is_same_song_variant(current_key: str, candidate_key: str) -> bool:
    """Detect alternate uploads, live performances, or lyric videos of the same song."""
    if not current_key or not candidate_key:
        return False
    if current_key == candidate_key:
        return True
    if len(current_key) >= 5 and (current_key in candidate_key or candidate_key in current_key):
        return True
    return _token_similarity(current_key, candidate_key) >= 0.72


class MusicData:
    def __init__(self, path: Path = DB_PATH):
        self.path = Path(path)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=4.0)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=4000")
        return db

    def _initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS discovery_cache (
                    video_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    canonical_key TEXT NOT NULL,
                    artist TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL,
                    source_title TEXT NOT NULL DEFAULT '',
                    cached_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    shown_count INTEGER NOT NULL DEFAULT 0,
                    last_shown REAL
                );
                CREATE INDEX IF NOT EXISTS discovery_cache_expiry
                    ON discovery_cache(expires_at);
                CREATE INDEX IF NOT EXISTS discovery_cache_canonical
                    ON discovery_cache(canonical_key);

                CREATE TABLE IF NOT EXISTS listening_history (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    canonical_key TEXT NOT NULL,
                    canonical_title TEXT NOT NULL,
                    raw_title TEXT NOT NULL,
                    artist TEXT NOT NULL DEFAULT '',
                    played_at REAL NOT NULL,
                    listened_seconds REAL NOT NULL DEFAULT 0,
                    duration_seconds REAL,
                    completion_ratio REAL NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS listening_history_title_time
                    ON listening_history(canonical_key, played_at DESC);
                CREATE INDEX IF NOT EXISTS listening_history_time
                    ON listening_history(played_at DESC);

                CREATE TABLE IF NOT EXISTS rankings (
                    item_type TEXT NOT NULL,
                    canonical_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    artist TEXT NOT NULL DEFAULT '',
                    score REAL NOT NULL DEFAULT 0,
                    play_count INTEGER NOT NULL DEFAULT 0,
                    avg_completion REAL NOT NULL DEFAULT 0,
                    last_played REAL,
                    shown_count INTEGER NOT NULL DEFAULT 0,
                    last_shown REAL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY(item_type, canonical_key)
                );
                CREATE INDEX IF NOT EXISTS rankings_score
                    ON rankings(item_type, score DESC);

                CREATE TABLE IF NOT EXISTS search_queries (
                    query_key TEXT PRIMARY KEY,
                    raw_query TEXT NOT NULL,
                    search_count INTEGER NOT NULL DEFAULT 1,
                    last_searched REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS search_queries_recent
                    ON search_queries(last_searched DESC);
                """
            )

    @staticmethod
    def _similar_key(db: sqlite3.Connection, title: str, artist: str = "") -> str:
        candidate = canonical_title(title, artist)
        candidates = {str(row[0]) for row in db.execute(
            "SELECT canonical_key FROM listening_history ORDER BY played_at DESC LIMIT 300"
        ).fetchall()}
        candidates.update(str(row[0]) for row in db.execute(
            "SELECT canonical_key FROM discovery_cache ORDER BY cached_at DESC LIMIT 300"
        ).fetchall())
        candidate_words = candidate.split()
        best_key, best_score = candidate, 0.0
        for existing in candidates:
            existing_words = existing.split()
            if not candidate_words or not existing_words:
                continue
            size_ratio = min(len(candidate_words), len(existing_words)) / max(len(candidate_words), len(existing_words))
            similarity = _token_similarity(candidate, existing)
            if size_ratio >= 0.62 and similarity >= 0.80 and similarity > best_score:
                best_key, best_score = existing, similarity
        return best_key

    def get_track_by_id(self, video_id: str) -> dict[str, Any] | None:
        if not isinstance(video_id, str) or not video_id.strip():
            return None
        with self._connect() as db:
            row = db.execute(
                "SELECT video_id, title, artist, url FROM discovery_cache WHERE video_id=?",
                (video_id.strip(),),
            ).fetchone()
        if row is None:
            return None
        item: dict[str, Any] = {
            "videoId": str(row["video_id"]),
            "title": str(row["title"]),
            "url": str(row["url"]),
        }
        artist = str(row["artist"] or "").strip()
        if artist:
            item["artist"] = artist
        return item

    def record_search_query(self, query: str) -> None:
        raw = " ".join(str(query or "").split()).strip()
        if not raw:
            return
        key = normalize_title(raw) or raw.casefold()
        now = time.time()
        with self._connect() as db:
            db.execute(
                """INSERT INTO search_queries (query_key, raw_query, search_count, last_searched)
                   VALUES (?, ?, 1, ?)
                   ON CONFLICT(query_key) DO UPDATE SET
                     raw_query=excluded.raw_query,
                     search_count=search_queries.search_count + 1,
                     last_searched=excluded.last_searched""",
                (key, raw, now),
            )

    def recent_search_queries(self, limit: int = 10) -> list[dict[str, Any]]:
        now = time.time()
        with self._connect() as db:
            rows = db.execute(
                """SELECT query_key, raw_query, search_count, last_searched
                   FROM search_queries ORDER BY last_searched DESC LIMIT 50"""
            ).fetchall()
        scored = []
        for row in rows:
            age_days = max(0.0, (now - float(row["last_searched"] or now)) / 86400)
            weight = math.log1p(int(row["search_count"] or 1)) * math.exp(-age_days / 21)
            scored.append({
                "queryKey": str(row["query_key"]),
                "query": str(row["raw_query"]),
                "count": int(row["search_count"] or 1),
                "weight": weight,
            })
        scored.sort(key=lambda item: item["weight"], reverse=True)
        return scored[:max(1, limit)]

    def search_cached(self, query: str, limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
        """Search discovery_cache locally by title, artist, and source_title."""
        q_key = normalize_title(query) or str(query or "").strip().casefold()
        if not q_key:
            return []
        now = time.time()
        with self._connect() as db:
            rows = db.execute(
                """SELECT video_id, title, canonical_key, artist, url, source_title, cached_at
                   FROM discovery_cache WHERE expires_at >= ? ORDER BY cached_at DESC LIMIT 1000""",
                (now,),
            ).fetchall()
        scored: list[tuple[float, dict[str, Any]]] = []
        for row in rows:
            haystack = " ".join(
                part for part in (
                    str(row["canonical_key"] or ""),
                    normalize_title(str(row["artist"] or "")),
                    normalize_title(str(row["source_title"] or "")),
                ) if part
            )
            sim = _token_similarity(q_key, haystack)
            if q_key in haystack:
                sim = max(sim, 0.95)
            if sim >= 0.30:
                scored.append((sim, {
                    "videoId": str(row["video_id"]),
                    "title": str(row["title"]),
                    "artist": str(row["artist"] or "").strip(),
                    "url": str(row["url"]),
                }))
        scored.sort(key=lambda item: item[0], reverse=True)
        out: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        seen_ids: set[str] = set()
        for _, track in scored:
            vid = track["videoId"]
            t_key = canonical_title(track["title"], track.get("artist", ""))
            if vid in seen_ids or (t_key and t_key in seen_keys):
                continue
            seen_ids.add(vid)
            if t_key:
                seen_keys.add(t_key)
            out.append(track)
        return out[max(0, offset):max(0, offset) + max(1, limit)]

    def search_and_mix(
        self,
        query: str,
        live_tracks: list[dict[str, Any]],
        offset: int = 0,
        limit: int = 15,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Rebuild discovery_cache with new query tracks and mix them with older cached matches."""
        cleaned = " ".join(str(query or "").split()).strip()
        q_key = normalize_title(cleaned) or cleaned.casefold()
        now = time.time()

        old_cached: list[tuple[float, dict[str, Any]]] = []
        if q_key:
            with self._connect() as db:
                rows = db.execute(
                    """SELECT video_id, title, canonical_key, artist, url, source_title, cached_at
                       FROM discovery_cache WHERE expires_at >= ? ORDER BY cached_at DESC LIMIT 1000""",
                    (now,),
                ).fetchall()
            live_ids = {str(t.get("videoId") or "") for t in live_tracks if isinstance(t, dict)}
            for row in rows:
                vid = str(row["video_id"])
                if vid in live_ids:
                    continue
                haystack = " ".join(
                    part for part in (
                        str(row["canonical_key"] or ""),
                        normalize_title(str(row["artist"] or "")),
                        normalize_title(str(row["source_title"] or "")),
                    ) if part
                )
                sim = _token_similarity(q_key, haystack)
                if q_key in haystack:
                    sim = max(sim, 0.95)
                if sim >= 0.28:
                    age_days = max(0.0, (now - float(row["cached_at"] or now)) / 86400)
                    recency = math.exp(-age_days / 30)
                    old_cached.append((
                        sim * 1.4 + recency * 0.25,
                        {
                            "videoId": vid,
                            "title": str(row["title"]),
                            "artist": str(row["artist"] or "").strip(),
                            "url": str(row["url"]),
                        },
                    ))
            old_cached.sort(key=lambda item: item[0], reverse=True)

        if live_tracks:
            self.cache_tracks(live_tracks, source_title=cleaned)

        merged: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        seen_keys: set[str] = set()

        def try_add(track: dict[str, Any]) -> bool:
            vid = str(track.get("videoId") or "")
            title = str(track.get("title") or "").strip()
            artist = str(track.get("artist") or "").strip()
            url = str(track.get("url") or "")
            if not vid or not title or not url or vid in seen_ids:
                return False
            c_key = canonical_title(title, artist)
            if c_key and any(_is_same_song_variant(c_key, k) for k in seen_keys):
                return False
            seen_ids.add(vid)
            if c_key:
                seen_keys.add(c_key)
            item: dict[str, Any] = {"videoId": vid, "title": title, "url": url}
            if artist:
                item["artist"] = artist
            duration = track.get("duration")
            if isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration > 0:
                item["duration"] = float(duration)
            merged.append(item)
            return True

        live_idx = 0
        old_idx = 0
        while live_idx < len(live_tracks) or old_idx < len(old_cached):
            added_live = 0
            while live_idx < len(live_tracks) and added_live < 3:
                if try_add(live_tracks[live_idx]):
                    added_live += 1
                live_idx += 1
            while old_idx < len(old_cached):
                _, old_track = old_cached[old_idx]
                old_idx += 1
                if try_add(old_track):
                    break

        start = max(0, int(offset))
        bounded = max(1, min(50, int(limit)))
        page = merged[start:start + bounded]
        has_more = len(merged) > start + bounded
        return page, has_more

    def cache_tracks(self, tracks: list[dict[str, Any]], source_title: str = "") -> None:
        now = time.time()
        cleaned_source = " ".join(str(source_title or "").split()).strip()
        with self._connect() as db:
            for track in tracks:
                video_id, title, url = track.get("videoId"), track.get("title"), track.get("url")
                if not all(isinstance(value, str) and value for value in (video_id, title, url)):
                    continue
                artist = str(track.get("artist") or "").strip()
                normalized = self._similar_key(db, title, artist)
                db.execute(
                    """INSERT INTO discovery_cache
                       (video_id,title,canonical_key,artist,url,source_title,cached_at,expires_at)
                       VALUES(?,?,?,?,?,?,?,?)
                       ON CONFLICT(video_id) DO UPDATE SET
                         title=excluded.title, canonical_key=excluded.canonical_key,
                         artist=excluded.artist, url=excluded.url,
                         source_title=CASE
                           WHEN excluded.source_title != '' THEN excluded.source_title
                           ELSE discovery_cache.source_title
                         END,
                         cached_at=excluded.cached_at,
                         expires_at=excluded.expires_at""",
                    (video_id, title.strip(), normalized, artist,
                     url, cleaned_source, now, now + CACHE_TTL_SECONDS),
                )
            db.execute("DELETE FROM discovery_cache WHERE expires_at < ?", (now,))

    def begin_listen(self, title: str, artist: str = "") -> int:
        title = re.sub(
            r"(?:https?://|www\.)\S+|\b(?:youtube\.com|youtu\.be)/\S+",
            "", str(title or ""), flags=re.IGNORECASE,
        ).strip(" -|·") or "Music"
        artist = re.sub(
            r"(?:https?://|www\.)\S+|\b(?:youtube\.com|youtu\.be)/\S+",
            "", str(artist or ""), flags=re.IGNORECASE,
        ).strip()
        now = time.time()
        with self._connect() as db:
            key = self._similar_key(db, title, artist)
            cursor = db.execute(
                """INSERT INTO listening_history
                   (canonical_key,canonical_title,raw_title,artist,played_at)
                   VALUES(?,?,?,?,?)""",
                (key, key, title.strip(), artist.strip(), now),
            )
            self._refresh_rankings(db, now, key, artist)
            return int(cursor.lastrowid)

    def update_listen(
        self, event_id: int | None, listened_seconds: float, duration: float | None,
        complete: bool = False,
    ) -> None:
        if not event_id:
            return
        listened = max(0.0, float(listened_seconds or 0))
        valid_duration = float(duration) if isinstance(duration, (int, float)) and duration > 0 else None
        ratio = min(1.0, listened / valid_duration) if valid_duration else 0.0
        if complete:
            ratio = 1.0
        now = time.time()
        with self._connect() as db:
            event = db.execute(
                "SELECT canonical_key,artist FROM listening_history WHERE event_id=?",
                (int(event_id),),
            ).fetchone()
            if event is None:
                return
            db.execute(
                """UPDATE listening_history SET listened_seconds=?,duration_seconds=?,
                   completion_ratio=? WHERE event_id=?""",
                (listened, valid_duration, ratio, int(event_id)),
            )
            self._refresh_rankings(db, now, str(event["canonical_key"]), str(event["artist"] or ""))

    @staticmethod
    def _score(plays: int, completion: float, last_played: float, now: float) -> float:
        age_days = max(0.0, (now - last_played) / 86400)
        return math.log1p(plays) * (0.35 + 0.65 * completion) * math.exp(-age_days / 45)

    def _refresh_rankings(self, db: sqlite3.Connection, now: float, key: str, artist: str) -> None:
        track = db.execute(
            """SELECT canonical_key,MAX(canonical_title) AS title,MAX(artist) AS artist,
                      COUNT(*) AS plays,AVG(completion_ratio) AS completion,
                      MAX(played_at) AS last_played
               FROM listening_history WHERE canonical_key=? GROUP BY canonical_key""",
            (key,),
        ).fetchone()
        if track is not None:
            completion = float(track["completion"] or 0)
            last_played = float(track["last_played"] or now)
            db.execute(
                """INSERT INTO rankings
                   (item_type,canonical_key,title,artist,score,play_count,avg_completion,last_played,updated_at)
                   VALUES('track',?,?,?,?,?,?,?,?)
                   ON CONFLICT(item_type,canonical_key) DO UPDATE SET
                     title=excluded.title,artist=excluded.artist,score=excluded.score,
                     play_count=excluded.play_count,avg_completion=excluded.avg_completion,
                     last_played=excluded.last_played,updated_at=excluded.updated_at""",
                (key, track["title"], track["artist"] or "", self._score(
                    int(track["plays"]), completion, last_played, now),
                 track["plays"], completion, last_played, now),
            )

        artist_key = str(artist or "").strip().casefold()
        if not artist_key:
            return
        artist_row = db.execute(
            """SELECT MAX(artist) AS artist,COUNT(*) AS plays,
                      AVG(completion_ratio) AS completion,MAX(played_at) AS last_played
               FROM listening_history WHERE lower(trim(artist))=?""",
            (artist_key,),
        ).fetchone()
        if artist_row is None or not artist_row["plays"]:
            return
        completion = float(artist_row["completion"] or 0)
        last_played = float(artist_row["last_played"] or now)
        db.execute(
            """INSERT INTO rankings
               (item_type,canonical_key,title,artist,score,play_count,avg_completion,last_played,updated_at)
               VALUES('artist',?,?,?,?,?,?,?,?)
               ON CONFLICT(item_type,canonical_key) DO UPDATE SET
                 title=excluded.title,artist=excluded.artist,score=excluded.score,
                 play_count=excluded.play_count,avg_completion=excluded.avg_completion,
                 last_played=excluded.last_played,updated_at=excluded.updated_at""",
            (artist_key, artist_row["artist"], artist_row["artist"], self._score(
                int(artist_row["plays"]), completion, last_played, now),
             artist_row["plays"], completion, last_played, now),
        )

    def top_tracks(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT title,artist,score,play_count,avg_completion,last_played,updated_at FROM rankings "
                "WHERE item_type='track'", ()
            ).fetchall()
        values = [self._decayed_rank(row) for row in rows]
        return sorted(values, key=lambda row: row["score"], reverse=True)[:max(1, min(10, limit))]

    def top_artists(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT title AS artist,score,play_count,avg_completion,last_played,updated_at FROM rankings "
                "WHERE item_type='artist'", ()
            ).fetchall()
        values = [self._decayed_rank(row) for row in rows]
        return sorted(values, key=lambda row: row["score"], reverse=True)[:max(1, min(10, limit))]

    @staticmethod
    def _decayed_rank(row: sqlite3.Row) -> dict[str, Any]:
        value = dict(row)
        updated = float(value.get("updated_at") or time.time())
        value["score"] = float(value.get("score") or 0) * math.exp(-max(0.0, time.time() - updated) / (45 * 86400))
        value.pop("updated_at", None)
        value.pop("last_played", None)
        return value

    def recommendations(
        self,
        current_title: str = "",
        current_artist: str = "",
        query_hint: str = "",
        limit: int = 15,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        now = time.time()
        start = max(0, int(offset))
        target_limit = max(1, min(100, int(limit)))
        needed = start + target_limit
        current_key = canonical_title(current_title, current_artist) if current_title else ""
        current_artist_key = str(current_artist or "").strip().casefold()
        hint_key = normalize_title(query_hint) if query_hint else ""
        query_cues = self.recent_search_queries(limit=12)

        with self._connect() as db:
            recent = db.execute(
                "SELECT canonical_key FROM listening_history ORDER BY played_at DESC LIMIT 6"
            ).fetchall()
            recent_keys = {str(row[0]) for row in recent}
            artist_rows = db.execute(
                """SELECT canonical_key AS artist_key,play_count AS n FROM rankings
                   WHERE item_type='artist' ORDER BY play_count DESC,score DESC LIMIT 6"""
            ).fetchall()
            favorite_artists = {str(row["artist_key"]): int(row["n"]) for row in artist_rows}
            cache = db.execute(
                """SELECT video_id,title,canonical_key,artist,url,source_title,shown_count,last_shown
                   FROM discovery_cache WHERE expires_at >= ? ORDER BY cached_at DESC LIMIT 1000""",
                (now,),
            ).fetchall()
            rows = db.execute(
                "SELECT canonical_key,score,play_count,updated_at FROM rankings WHERE item_type='track'"
            ).fetchall()
            rankings = {str(row["canonical_key"]): row for row in rows}

        def score(row: sqlite3.Row, allow_recent: bool = False) -> float:
            key = str(row["canonical_key"])
            if _is_same_song_variant(current_key, key):
                return -1.0
            if not allow_recent and key in recent_keys:
                return -1.0

            artist_raw = str(row["artist"] or "").strip()
            artist_key = artist_raw.casefold()
            source_key = normalize_title(str(row["source_title"] or ""))
            searchable = f"{key} {normalize_title(artist_raw)} {source_key}".strip()

            rank = rankings.get(key)
            learned = (
                float(rank["score"]) * math.exp(-max(0.0, now - float(rank["updated_at"] or now)) / (45 * 86400))
                if rank else 0.0
            )
            artist_match = favorite_artists.get(artist_key, 0)
            same_current_artist = 1.45 if (current_artist_key and artist_key == current_artist_key) else 0.0

            hint_boost = 0.0
            if hint_key:
                hint_boost = max(
                    _token_similarity(hint_key, searchable),
                    _token_similarity(hint_key, source_key) * 1.15 if source_key else 0.0,
                ) * 2.2

            cue_boost = 0.0
            for cue in query_cues:
                q_key = cue["queryKey"]
                if not q_key or _is_same_song_variant(current_key, q_key):
                    continue
                q_sim = max(
                    _token_similarity(q_key, searchable),
                    _token_similarity(q_key, source_key) * 1.15 if source_key else 0.0,
                )
                if q_sim >= 0.35:
                    cue_boost = max(cue_boost, q_sim * min(1.8, 0.65 + cue["weight"] * 0.55))

            exposure = int(row["shown_count"] or 0)
            age_hours = max(0.0, (now - float(row["last_shown"] or 0)) / 3600)
            recent_exposure = 0.7 if age_hours < 24 else 0.0

            return (
                learned
                + math.log1p(artist_match) * 0.95
                + same_current_artist
                + hint_boost
                + cue_boost
                - math.log1p(exposure) * 0.35
                - recent_exposure
            )

        out: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        seen_ids: set[str] = set()
        artist_counts: dict[str, int] = {}

        ranked_primary = sorted(cache, key=lambda r: score(r, allow_recent=False), reverse=True)
        for row in ranked_primary:
            if score(row, allow_recent=False) < 0:
                continue
            vid = str(row["video_id"])
            key = str(row["canonical_key"])
            artist = str(row["artist"] or "").strip()
            a_key = artist.casefold()
            if vid in seen_ids or key in seen_keys or any(_is_same_song_variant(k, key) for k in seen_keys):
                continue
            if a_key and artist_counts.get(a_key, 0) >= 3 and len(ranked_primary) > needed:
                continue
            out.append({"videoId": vid, "title": row["title"], "artist": artist, "url": row["url"]})
            seen_ids.add(vid)
            seen_keys.add(key)
            if a_key:
                artist_counts[a_key] = artist_counts.get(a_key, 0) + 1
            if len(out) >= needed:
                return out[start:needed]

        ranked_fallback = sorted(cache, key=lambda r: score(r, allow_recent=True), reverse=True)
        for row in ranked_fallback:
            if score(row, allow_recent=True) < 0:
                continue
            vid = str(row["video_id"])
            key = str(row["canonical_key"])
            artist = str(row["artist"] or "").strip()
            if vid in seen_ids or key in seen_keys or any(_is_same_song_variant(k, key) for k in seen_keys):
                continue
            out.append({"videoId": vid, "title": row["title"], "artist": artist, "url": row["url"]})
            seen_ids.add(vid)
            seen_keys.add(key)
            if len(out) >= needed:
                break
        return out[start:needed]

    def mark_recommended(self, tracks: list[dict[str, Any]]) -> None:
        now = time.time()
        with self._connect() as db:
            for track in tracks:
                video_id = track.get("videoId")
                if isinstance(video_id, str):
                    db.execute(
                        "UPDATE discovery_cache SET shown_count=shown_count+1,last_shown=? WHERE video_id=?",
                        (now, video_id),
                    )


music_data = MusicData()