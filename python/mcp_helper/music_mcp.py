import json
import re
import sys
from pathlib import Path

PYTHON_DIR = Path(__file__).resolve().parent.parent
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from mcp_helper.music_data import music_data
from subhelper.yt_lister import list_youtube_tracks, search_and_refresh_cache

try:
    from mcp.server.mcpserver import MCPServer as ServerClass
except ImportError:
    from mcp.server.fastmcp import FastMCP as ServerClass

mcp = ServerClass("YouTube Music Player")


def get_top_video(query: str, max_retries: int = 2) -> dict | None:
    videos = get_search_videos(query, limit=1, max_retries=max_retries)
    return videos[0] if videos else None


def get_search_videos(query: str, limit: int = 15, max_retries: int = 2) -> list[dict]:
    return list_youtube_tracks(query, limit=limit, timeout_seconds=8.0)


@mcp.tool()
def play_music(query: str = "", artist: str = "", song: str = "", url: str = "") -> str:
    """Find YouTube video IDs, store search cue, and cache a relevant browser-playable queue for Hina."""
    combined = query.strip() or f"{artist} {song}".strip()
    direct_url = url.strip()
    if not direct_url and re.fullmatch(r"https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}", combined):
        direct_url = combined
    match = re.fullmatch(r"https://www\.youtube\.com/watch\?v=([A-Za-z0-9_-]{11})", direct_url)
    if direct_url and not match:
        return "Provide a valid YouTube video URL."
    if not combined and not direct_url:
        return "Provide a search query, artist, or song name."

    if match:
        current_title = song.strip() or (query.strip() if not re.match(r"https?://", query.strip(), re.I) else "") or "Music"
        videos = [{
            "videoId": match.group(1),
            "url": direct_url,
            "title": current_title,
            **({"artist": artist.strip()} if artist.strip() else {}),
        }]
        combined = current_title
    else:
        music_data.record_search_query(combined)
        videos = list_youtube_tracks(combined, limit=15, timeout_seconds=8.0)
    if not videos:
        return f"No video found for query: {combined!r}"

    queue = videos[:10]
    music_data.cache_tracks(queue, source_title=combined)

    lead_artist = str(queue[0].get("artist") or artist or "").strip()
    if lead_artist:
        try:
            artist_tracks = list_youtube_tracks(f"{lead_artist} top songs", limit=10, timeout_seconds=5.0)
            if artist_tracks:
                music_data.cache_tracks(artist_tracks, source_title=lead_artist)
        except Exception:
            pass

    recommendations = music_data.recommendations(
        current_title=queue[0].get("title", ""),
        current_artist=lead_artist,
        query_hint=combined,
        limit=15,
    )
    return json.dumps(
        {
            "hina_music_queue": True,
            "query": combined,
            "tracks": queue,
            "recommendations": recommendations,
        },
        ensure_ascii=False,
    )


@mcp.tool()
def search_music(query: str, limit: int = 15, offset: int = 0) -> str:
    """Search YouTube music via yt_lister, rebuild discovery_cache, and mix with older cached results."""
    payload = search_and_refresh_cache(query, limit=limit, offset=offset, timeout_seconds=8.0)
    return json.dumps(payload, ensure_ascii=False)


@mcp.tool()
def get_recommendations(current_title: str = "", current_artist: str = "", limit: int = 15, offset: int = 0) -> str:
    """Return personalized recommendations using listening history, cache, and stored search cues."""
    bounded = max(1, min(50, int(limit)))
    safe_offset = max(0, int(offset))
    recs = music_data.recommendations(
        current_title=current_title,
        current_artist=current_artist,
        limit=bounded + 1,
        offset=safe_offset,
    )
    has_more = len(recs) > bounded
    return json.dumps(
        {
            "recommendations": recs[:bounded],
            "offset": safe_offset,
            "hasMore": has_more,
        },
        ensure_ascii=False,
    )


@mcp.tool()
def get_top_tracks(limit: int = 10) -> str:
    """Return the current Top 10 track and artist rankings from listening history."""
    bounded = max(1, min(10, int(limit)))
    return json.dumps({
        "top_tracks": music_data.top_tracks(bounded),
        "top_artists": music_data.top_artists(bounded),
    }, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run(transport="stdio")
