"""Find the single best matching YouTube video for a query using scrapetube."""

from __future__ import annotations

from typing import Any


def _extract_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        simple = value.get("simpleText")
        if isinstance(simple, str) and simple.strip():
            return simple.strip()
        runs = value.get("runs")
        if isinstance(runs, list):
            text = "".join(str(item.get("text") or "") for item in runs if isinstance(item, dict)).strip()
            if text:
                return text
    return ""


def get_top_video(query: str) -> dict[str, str] | None:
    cleaned = (query or "").strip()
    if not cleaned:
        return None
    import scrapetube

    videos = scrapetube.get_search(
        query=cleaned,
        limit=1,
        sort_by="relevance",
        results_type="video",
    )
    video = next(videos, None)
    if not isinstance(video, dict) or not video.get("videoId"):
        return None

    vid_id = str(video["videoId"]).strip()
    title = _extract_text(video.get("title")) or f"YouTube video ({vid_id})"
    channel = (
        _extract_text(video.get("ownerText"))
        or _extract_text(video.get("longBylineText"))
        or _extract_text(video.get("shortBylineText"))
    )
    duration = _extract_text(video.get("lengthText"))
    return {
        "id": vid_id,
        "url": f"https://www.youtube.com/watch?v={vid_id}",
        "title": title[:180],
        "channel": channel[:120],
        "duration": duration[:32],
        "thumbnail": f"https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg",
    }


if __name__ == "__main__":
    import subprocess

    result = get_top_video("snowman slowed")
    if result:
        print(result.get("url"))
        subprocess.run(["mpv", str(result.get("url"))], check=False)
