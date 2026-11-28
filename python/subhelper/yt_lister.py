"""Fast YouTube track lister, ranker, and cache-refresh helper for Hina Music."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    import scrapetube
except ImportError:
    scrapetube = None  # type: ignore[assignment]

from mcp_helper.music_data import canonical_title, music_data, normalize_title


_IGNORED_TITLE_WORDS = {
    "official", "video", "audio", "music", "lyrics", "lyric", "visualizer",
    "provided", "vevo", "hd", "4k", "hq", "live", "remastered", "remaster",
    "version", "explicit", "clean", "topic", "shorts", "officially",
}


def _video_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        runs = value.get("runs")
        if isinstance(runs, list):
            return "".join(str(run.get("text", "")) for run in runs if isinstance(run, dict)).strip()
        simple = value.get("simpleText")
        if isinstance(simple, str):
            return simple.strip()
    return ""


def _track_title_key(title: str) -> str:
    words = re.findall(r"[a-z0-9]+", title.casefold())
    return " ".join(sorted({word for word in words if word not in _IGNORED_TITLE_WORDS}))


def _video_duration(video: dict[str, Any]) -> float | None:
    raw_seconds = video.get("lengthSeconds")
    try:
        seconds = float(raw_seconds)
        if 0 < seconds <= 24 * 60 * 60:
            return seconds
    except (TypeError, ValueError):
        pass

    length = _video_text(video.get("lengthText"))
    if not length:
        return None
    try:
        values = [int(part) for part in length.split(":")]
    except ValueError:
        return None
    if len(values) not in {2, 3} or any(value < 0 for value in values):
        return None
    seconds = sum(value * (60 ** index) for index, value in enumerate(reversed(values)))
    return float(seconds) if 0 < seconds <= 24 * 60 * 60 else None


def _parse_views(video: dict[str, Any]) -> int:
    text = _video_text(video.get("viewCountText")) or str(video.get("viewCount") or "")
    digits = re.sub(r"[^0-9]", "", text)
    if not digits:
        return 0
    try:
        return int(digits)
    except ValueError:
        return 0


def _score_candidate(
    *,
    position: int,
    title: str,
    artist: str,
    views: int,
    duration: float | None,
    query_tokens: set[str],
) -> float:
    relevance_score = max(0.0, 2.5 - position * 0.08)
    haystack_tokens = set(re.findall(r"[a-z0-9]+", f"{title} {artist}".casefold()))
    overlap = (len(query_tokens & haystack_tokens) / len(query_tokens)) if query_tokens else 0.0
    popularity = math.log10(views + 10) * 0.25 if views > 0 else 0.0
    duration_bonus = 0.25 if duration and 45 <= duration <= 900 else 0.0
    return relevance_score + overlap * 2.0 + popularity + duration_bonus


def _collect_ranked_videos(videos: Any, query: str, limit: int) -> list[dict[str, Any]]:
    query_tokens = set(re.findall(r"[a-z0-9]+", normalize_title(query) or query.casefold()))
    candidates: list[tuple[float, dict[str, Any]]] = []
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()

    for idx, video in enumerate(videos):
        if not isinstance(video, dict):
            continue
        video_id = video.get("videoId")
        if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) or video_id in seen_ids:
            continue
        title = _video_text(video.get("title")) or query
        artist = _video_text(video.get("ownerChannelName") or video.get("channel") or video.get("longBylineText"))
        title_key = _track_title_key(title)
        canon_key = canonical_title(title, artist)
        if (title_key and title_key in seen_titles) or (canon_key and canon_key in seen_titles):
            continue

        seen_ids.add(video_id)
        if title_key:
            seen_titles.add(title_key)
        if canon_key:
            seen_titles.add(canon_key)

        duration = _video_duration(video)
        views = _parse_views(video)
        score = _score_candidate(
            position=idx,
            title=title,
            artist=artist,
            views=views,
            duration=duration,
            query_tokens=query_tokens,
        )
        item: dict[str, Any] = {
            "videoId": video_id,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "title": title,
        }
        if artist:
            item["artist"] = artist
        if duration:
            item["duration"] = duration
        candidates.append((score, item))
        if len(candidates) >= max(limit + 6, 20):
            break

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in candidates[:limit]]


def _iter_video_renderers(node: Any):
    if isinstance(node, dict):
        if "videoRenderer" in node and isinstance(node["videoRenderer"], dict):
            yield node["videoRenderer"]
        for value in node.values():
            yield from _iter_video_renderers(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_video_renderers(item)


def _yt_html_lister(query: str, limit: int = 15, timeout: float = 5.0) -> list[dict[str, Any]]:
    encoded = urllib.parse.quote_plus(query)
    req = urllib.request.Request(
        f"https://www.youtube.com/results?search_query={encoded}",
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="ignore")
    match = re.search(r"var\s+ytInitialData\s*=\s*(\{.*?\});</script>", html, re.DOTALL)
    if not match:
        match = re.search(r'ytInitialData"\s*\]\s*=\s*(\{.*?\});', html, re.DOTALL)
    if not match:
        return []
    data = json.loads(match.group(1))
    return _collect_ranked_videos(_iter_video_renderers(data), query, limit)


def _scrapetube_lister(query: str, limit: int = 15) -> list[dict[str, Any]]:
    if scrapetube is None:
        return []
    fetch_cap = max(limit, min(40, limit + 4))
    videos = scrapetube.get_search(
        query=query,
        limit=fetch_cap,
        sleep=0,
        sort_by="relevance",
        results_type="video",
    )
    return _collect_ranked_videos(videos, query, limit)


def list_youtube_tracks(query: str, limit: int = 15, timeout_seconds: float = 5.0) -> list[dict[str, Any]]:
    """Return a ranked list of YouTube tracks with videoId, url, title, artist, and duration."""
    cleaned = " ".join(str(query or "").split()).strip()
    if not cleaned:
        return []
    bounded = max(1, min(40, int(limit)))

    if scrapetube is not None:
        result_box: list[list[dict[str, Any]]] = []
        done = threading.Event()

        def _worker() -> None:
            try:
                result_box.append(_scrapetube_lister(cleaned, bounded))
            except Exception:
                pass
            finally:
                done.set()

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        if done.wait(timeout=timeout_seconds) and result_box and result_box[0]:
            return result_box[0]

    try:
        return _yt_html_lister(cleaned, limit=bounded, timeout=5.0)
    except Exception:
        return []


def search_and_refresh_cache(
    query: str,
    limit: int = 15,
    offset: int = 0,
    timeout_seconds: float = 5.0,
) -> dict[str, Any]:
    """Fetch ranked YouTube tracks, rebuild discovery_cache, mix with old cache, and refresh recommendations."""
    cleaned = " ".join(str(query or "").split()).strip()
    if not cleaned:
        return {
            "query": "",
            "tracks": [],
            "recommendations": music_data.recommendations(limit=15),
            "offset": 0,
            "hasMore": False,
            "error": "Enter a song, artist, or mood to search.",
        }

    bounded = max(1, min(30, int(limit)))
    safe_offset = max(0, int(offset))

    if safe_offset == 0:
        music_data.record_search_query(cleaned)

    fetch_target = min(18, max(bounded, 12)) if safe_offset == 0 else min(40, safe_offset + bounded + 5)
    live_tracks = list_youtube_tracks(cleaned, limit=fetch_target, timeout_seconds=timeout_seconds)

    mixed_tracks, has_more = music_data.search_and_mix(
        cleaned,
        live_tracks,
        offset=safe_offset,
        limit=bounded,
    )
    recommendations = music_data.recommendations(query_hint=cleaned, limit=15)

    return {
        "query": cleaned,
        "tracks": mixed_tracks,
        "recommendations": recommendations,
        "offset": safe_offset,
        "hasMore": has_more,
    }


def _main() -> int:
    parser = argparse.ArgumentParser(description="YouTube Music lister & cache refresher")
    parser.add_argument("mode", nargs="?", default="search", choices=["search", "recommendations"])
    parser.add_argument("--query", default="")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=15)
    parser.add_argument("--current-title", default="")
    parser.add_argument("--current-artist", default="")
    args = parser.parse_args()

    try:
        if args.mode == "recommendations":
            bounded = max(1, min(30, args.limit))
            safe_offset = max(0, args.offset)
            recs = music_data.recommendations(
                current_title=args.current_title,
                current_artist=args.current_artist,
                offset=safe_offset,
                limit=bounded + 1,
            )
            has_more = len(recs) > bounded
            page = recs[:bounded]
            if page:
                music_data.mark_recommended(page)
            payload: dict[str, Any] = {
                "tracks": page,
                "offset": safe_offset,
                "hasMore": has_more,
            }
        else:
            payload = search_and_refresh_cache(
                args.query,
                limit=args.limit,
                offset=args.offset,
                timeout_seconds=5.0,
            )
    except Exception as exc:
        payload = {
            "query": args.query,
            "tracks": [],
            "offset": max(0, args.offset),
            "hasMore": False,
            "error": f"{type(exc).__name__}: {exc}",
        }

    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())