"""Music playback, queue, recommendation, and listening-history logic."""

import asyncio
import logging
import math
import os
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
import json
from music_data import music_data
from subhelper.yt_lister import search_and_refresh_cache
from subhelper.hina_ui import get_bridge

logger = logging.getLogger("hina.model_host.music")
bridge = get_bridge()


def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        parsed = default
    return max(minimum, min(parsed, maximum))


_MUSIC_PLAYBACK: Dict[str, Any] | None = None
_MUSIC_QUEUE: List[Dict[str, Any]] = []
_MUSIC_QUEUE_INDEX = 0
_MUSIC_COMMAND_ID = 0
_MUSIC_RECENT_IDS: List[str] = []
_MUSIC_RECENT_KEYS: List[str] = []
_MUSIC_HISTORY_ID: int | None = None
_MUSIC_LISTENED_SECONDS = 0.0
_MUSIC_LAST_SNAPSHOT_AT: float | None = None
_MUSIC_LAST_POSITION = 0.0
_MUSIC_LAST_FLUSH_AT = 0.0
_MUSIC_RECOMMENDATION_CACHE: List[Dict[str, Any]] = []
_MUSIC_SEARCH_CACHE: List[Dict[str, Any]] = []
_MUSIC_CONTROL_LOCK = asyncio.Lock()
_MUSIC_AUTOPLAY = os.getenv("HINA_MUSIC_AUTOPLAY", "true").strip().lower() not in {"0", "false", "no", "off"}
try:
    _MUSIC_RECOMMENDATION_CACHE = music_data.recommendations(limit=15)
except Exception as error:
    logger.warning("Music recommendations could not be loaded: %s", error)


def _music_title_key(title: str) -> str:
    ignored = {
        "official", "video", "audio", "music", "lyrics", "lyric", "visualizer",
        "provided", "vevo", "hd", "4k", "hq", "live", "remastered", "remaster",
        "version", "explicit", "clean", "topic", "shorts", "officially",
    }
    words = re.findall(r"[a-z0-9]+", title.casefold())
    return " ".join(sorted({word for word in words if word not in ignored}))


def _remember_music_track(track: Dict[str, Any]) -> None:
    video_id = track.get("videoId", "")
    title_key = _music_title_key(track.get("title", ""))
    if video_id:
        if video_id in _MUSIC_RECENT_IDS:
            _MUSIC_RECENT_IDS.remove(video_id)
        _MUSIC_RECENT_IDS.append(video_id)
        del _MUSIC_RECENT_IDS[:-60]
    if title_key:
        if title_key in _MUSIC_RECENT_KEYS:
            _MUSIC_RECENT_KEYS.remove(title_key)
        _MUSIC_RECENT_KEYS.append(title_key)
        del _MUSIC_RECENT_KEYS[:-60]


def _curate_music_queue(tracks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not tracks:
        return []
    current = tracks[0]
    curated = [current]
    seen_ids = {current["videoId"]}
    seen_titles = {_music_title_key(current.get("title", ""))}
    for track in tracks[1:]:
        video_id = track["videoId"]
        title_key = _music_title_key(track.get("title", ""))
        if video_id in seen_ids or video_id in _MUSIC_RECENT_IDS:
            continue
        if title_key and (title_key in seen_titles or title_key in _MUSIC_RECENT_KEYS):
            continue
        curated.append(track)
        seen_ids.add(video_id)
        if title_key:
            seen_titles.add(title_key)
        if len(curated) >= 10:
            break
    return curated


def _music_recommendations() -> List[Dict[str, Any]]:
    return list(_MUSIC_RECOMMENDATION_CACHE)


def _music_wire_event(event: Dict[str, Any]) -> Dict[str, Any]:
    """Attach the authoritative, reconnect-safe player snapshot fields."""
    if event.get("type") != "music_playback":
        return event
    state = event.get("state")
    event = dict(event)
    event["isPlaying"] = state == "playing"
    event["positionSec"] = 0.0 if state == "stopped" else float(event.get("currentTime", 0) or 0)
    event["durationSec"] = event.get("duration")
    event["updatedAt"] = int(time.time() * 1000)
    return event


def _refresh_music_recommendations(query_hint: str = "", limit: int = 15) -> List[Dict[str, Any]]:
    global _MUSIC_RECOMMENDATION_CACHE
    current_title = _MUSIC_PLAYBACK.get("title", "") if _MUSIC_PLAYBACK else ""
    current_artist = _MUSIC_PLAYBACK.get("artist", "") if _MUSIC_PLAYBACK else ""
    recommendations = list(
        music_data.recommendations(
            current_title=current_title,
            current_artist=current_artist,
            query_hint=query_hint,
            limit=limit,
        ) or []
    )
    if len(recommendations) < limit:
        current_id = _MUSIC_PLAYBACK.get("videoId") if _MUSIC_PLAYBACK else None
        seen: set[str] = {str(item.get("videoId") or "") for item in recommendations if item.get("videoId")}
        seen_titles: set[str] = {
            _music_title_key(str(item.get("title") or ""))
            for item in recommendations
            if item.get("title")
        }
        if current_id:
            seen.add(str(current_id))
        if current_title:
            seen_titles.add(_music_title_key(current_title))
        for track in (*_MUSIC_QUEUE, *_MUSIC_SEARCH_CACHE):
            video_id = track.get("videoId", "")
            title_key = _music_title_key(track.get("title", ""))
            if not video_id or video_id in _MUSIC_RECENT_IDS or video_id in seen:
                continue
            if title_key and (title_key in _MUSIC_RECENT_KEYS or title_key in seen_titles):
                continue
            recommendations.append(track)
            seen.add(video_id)
            if title_key:
                seen_titles.add(title_key)
            if len(recommendations) >= limit:
                break
    _MUSIC_RECOMMENDATION_CACHE = recommendations[:limit]
    music_data.mark_recommended(_MUSIC_RECOMMENDATION_CACHE)
    return list(_MUSIC_RECOMMENDATION_CACHE)


def _start_music_history(track: Dict[str, Any]) -> None:
    global _MUSIC_HISTORY_ID, _MUSIC_LISTENED_SECONDS, _MUSIC_LAST_SNAPSHOT_AT
    global _MUSIC_LAST_POSITION, _MUSIC_LAST_FLUSH_AT
    _MUSIC_HISTORY_ID = music_data.begin_listen(str(track.get("title") or "Music"), str(track.get("artist") or ""))
    _MUSIC_LISTENED_SECONDS = 0.0
    _MUSIC_LAST_SNAPSHOT_AT = time.monotonic()
    _MUSIC_LAST_POSITION = 0.0
    _MUSIC_LAST_FLUSH_AT = time.monotonic()


def _account_music_listen(
    position: float, state: str, duration: Any, *, flush: bool = False,
    complete: bool = False, defer_write: bool = False,
) -> None:
    global _MUSIC_LISTENED_SECONDS, _MUSIC_LAST_SNAPSHOT_AT, _MUSIC_LAST_POSITION, _MUSIC_LAST_FLUSH_AT
    now = time.monotonic()
    if _MUSIC_LAST_SNAPSHOT_AT is not None and state == "playing":
        delta_time = max(0.0, min(8.0, now - _MUSIC_LAST_SNAPSHOT_AT))
        delta_position = position - _MUSIC_LAST_POSITION
        if 0 <= delta_position <= 15:
            _MUSIC_LISTENED_SECONDS += min(delta_time, delta_position)
    _MUSIC_LAST_SNAPSHOT_AT = now
    _MUSIC_LAST_POSITION = max(0.0, position)
    should_flush = flush or complete or now - _MUSIC_LAST_FLUSH_AT >= 15
    if should_flush and _MUSIC_HISTORY_ID is not None:
        event_id = _MUSIC_HISTORY_ID
        listened = _MUSIC_LISTENED_SECONDS
        if defer_write:
            try:
                task = asyncio.get_running_loop().create_task(asyncio.to_thread(
                    music_data.update_listen, event_id, listened, duration, complete
                ))
                task.add_done_callback(_log_music_history_write)
            except RuntimeError:
                music_data.update_listen(event_id, listened, duration, complete=complete)
        else:
            music_data.update_listen(event_id, listened, duration, complete=complete)
        _MUSIC_LAST_FLUSH_AT = now


def _log_music_history_write(task: asyncio.Task) -> None:
    try:
        task.result()
    except Exception as error:
        logger.warning("Music listening history could not be saved: %s", error)


def _finish_music_history(duration: Any, *, complete: bool = False) -> None:
    if _MUSIC_HISTORY_ID is not None:
        music_data.update_listen(
            _MUSIC_HISTORY_ID, _MUSIC_LISTENED_SECONDS, duration, complete=complete
        )


def _music_tracks(tool_output: str) -> List[Dict[str, Any]]:
    try:
        payload = json.loads(tool_output)
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(payload, dict) or payload.get("hina_music_queue") is not True:
        return []
    tracks = payload.get("tracks")
    if not isinstance(tracks, list):
        return []
    valid = []
    for track in tracks:
        if not isinstance(track, dict):
            continue
        video_id = track.get("videoId")
        title = track.get("title")
        url = track.get("url")
        if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            continue
        if not isinstance(title, str) or not title.strip():
            continue
        if not isinstance(url, str) or not url.startswith("https://www.youtube.com/watch?v="):
            continue
        item = {"videoId": video_id, "title": title.strip(), "url": url}
        artist = track.get("artist")
        if isinstance(artist, str) and artist.strip():
            item["artist"] = artist.strip()
        duration = track.get("duration")
        if isinstance(duration, (int, float)) and not isinstance(duration, bool) and 0 < duration <= 24 * 60 * 60:
            item["duration"] = float(duration)
        valid.append(item)
    return valid


def _music_snapshot_event() -> Optional[Dict[str, Any]]:
    if _MUSIC_PLAYBACK is None:
        return None
    return {
        "type": "music_playback",
        **_MUSIC_PLAYBACK,
        "tracks": _MUSIC_QUEUE,
        "queueIndex": _MUSIC_QUEUE_INDEX,
        "recommendations": _music_recommendations(),
    }


def _music_playback_event(
    tool_name: str,
    fn_args: Dict[str, Any],
    tool_output: str,
) -> Optional[Dict[str, Any]]:
    global _MUSIC_PLAYBACK, _MUSIC_QUEUE, _MUSIC_QUEUE_INDEX, _MUSIC_COMMAND_ID
    global _MUSIC_HISTORY_ID

    if tool_name != "play_music":
        return None

    tracks = _curate_music_queue(_music_tracks(tool_output))
    if not tracks:
        match = re.search(r"https?://(?:www\.)?youtube\.com/watch\?v=([A-Za-z0-9_-]{11})", tool_output)
        if not match:
            return None
        title = str(fn_args.get("query") or "").strip()
        if re.match(r"https?://", title, re.I):
            title = ""
        if not title:
            song = str(fn_args.get("song") or "").strip()
            artist = str(fn_args.get("artist") or "").strip()
            title = " by ".join(value for value in (song, artist) if value) or "Music"
        video_id = match.group(1)
        tracks = [{"videoId": video_id, "title": title, "url": f"https://www.youtube.com/watch?v={video_id}"}]

    if _MUSIC_PLAYBACK:
        _account_music_listen(
            float(_MUSIC_PLAYBACK.get("currentTime", 0) or 0),
            str(_MUSIC_PLAYBACK.get("state", "paused")),
            _MUSIC_PLAYBACK.get("duration"), flush=True,
        )
    _finish_music_history(_MUSIC_PLAYBACK.get("duration") if _MUSIC_PLAYBACK else None)
    _MUSIC_HISTORY_ID = None
    raw_query = str(fn_args.get("query") or "").strip()
    if raw_query and not re.match(r"^https?://", raw_query, re.IGNORECASE) and hasattr(music_data, "record_search_query"):
        try:
            music_data.record_search_query(raw_query)
        except Exception as error:
            logger.warning("Music search cue could not be recorded: %s", error)
    music_data.cache_tracks(tracks, source_title=tracks[0].get("title", ""))
    _MUSIC_QUEUE = tracks
    _MUSIC_QUEUE_INDEX = 0
    current = tracks[0]
    _MUSIC_COMMAND_ID += 1
    _remember_music_track(current)
    _MUSIC_PLAYBACK = {
        "state": "loading",
        "commandId": _MUSIC_COMMAND_ID,
        "videoId": current["videoId"],
        "title": current["title"],
        "url": current["url"],
        "artist": current.get("artist", ""),
        "yt_ui": "show",
        "currentTime": 0.0,
        "duration": current.get("duration"),
    }
    recommendations = _refresh_music_recommendations(query_hint=raw_query)
    return {
        "type": "music_playback",
        **_MUSIC_PLAYBACK,
        "tracks": _MUSIC_QUEUE,
        "queueIndex": _MUSIC_QUEUE_INDEX,
        "recommendations": recommendations,
    }


async def _handle_music_search(
    raw_query: Any,
    offset: int = 0,
    limit: int = 15,
    append: bool = False,
) -> None:
    global _MUSIC_SEARCH_CACHE
    clean_query = str(raw_query or "").strip()
    safe_offset = max(0, int(offset))
    bounded_limit = max(1, min(30, int(limit)))
    if not clean_query:
        await bridge.send({
            "type": "music_search_result",
            "query": "",
            "tracks": [],
            "offset": 0,
            "hasMore": False,
            "append": False,
            "recommendations": _music_recommendations(),
            "error": "Enter a song, artist, or mood to search.",
        })
        return

    try:
        payload = await asyncio.wait_for(
            asyncio.to_thread(
                search_and_refresh_cache,
                clean_query,
                limit=bounded_limit,
                offset=safe_offset,
                timeout_seconds=8.0,
            ),
            timeout=12.0,
        )
        tracks = payload.get("tracks") or []
        has_more = bool(payload.get("hasMore"))
        err_msg = payload.get("error")
        if not tracks:
            tracks = music_data.search_cached(clean_query, limit=bounded_limit, offset=safe_offset)
        if not tracks:
            await bridge.send({
                "type": "music_search_result",
                "query": clean_query,
                "tracks": [],
                "offset": safe_offset,
                "hasMore": False,
                "append": append,
                "recommendations": _music_recommendations(),
                "error": None if append else (err_msg or f"No tracks found for '{clean_query}'."),
            })
            return

        async with _MUSIC_CONTROL_LOCK:
            if append and safe_offset > 0:
                existing_ids = {t.get("videoId") for t in _MUSIC_SEARCH_CACHE}
                _MUSIC_SEARCH_CACHE = [
                    *_MUSIC_SEARCH_CACHE,
                    *(t for t in tracks if t.get("videoId") not in existing_ids),
                ]
            else:
                _MUSIC_SEARCH_CACHE = list(tracks)
            recommendations = _refresh_music_recommendations(query_hint=clean_query)

        await bridge.send({
            "type": "music_search_result",
            "query": clean_query,
            "tracks": tracks,
            "offset": safe_offset,
            "hasMore": has_more,
            "append": append,
            "recommendations": recommendations,
        })
    except Exception as error:
        logger.warning("Music search failed for %r: %s", clean_query, error)
        cached = music_data.search_cached(clean_query, limit=bounded_limit, offset=safe_offset)
        detail = (str(error) or type(error).__name__).splitlines()[0][:180]
        await bridge.send({
            "type": "music_search_result",
            "query": clean_query,
            "tracks": cached,
            "offset": safe_offset,
            "hasMore": False,
            "append": append,
            "recommendations": _music_recommendations(),
            "error": None if cached else detail,
        })


async def _handle_music_recommendations(
    offset: int = 0,
    limit: int = 15,
    append: bool = True,
) -> None:
    global _MUSIC_RECOMMENDATION_CACHE
    safe_offset = max(0, int(offset))
    bounded_limit = max(1, min(30, int(limit)))
    async with _MUSIC_CONTROL_LOCK:
        current_title = _MUSIC_PLAYBACK.get("title", "") if _MUSIC_PLAYBACK else ""
        current_artist = _MUSIC_PLAYBACK.get("artist", "") if _MUSIC_PLAYBACK else ""
        recs = list(
            music_data.recommendations(
                current_title=current_title,
                current_artist=current_artist,
                offset=safe_offset,
                limit=bounded_limit + 1,
            ) or []
        )
        has_more = len(recs) > bounded_limit
        page = recs[:bounded_limit]
        if page:
            music_data.mark_recommended(page)
            if append and safe_offset > 0:
                existing_ids = {t.get("videoId") for t in _MUSIC_RECOMMENDATION_CACHE}
                _MUSIC_RECOMMENDATION_CACHE = [
                    *_MUSIC_RECOMMENDATION_CACHE,
                    *(t for t in page if t.get("videoId") not in existing_ids),
                ]
            else:
                _MUSIC_RECOMMENDATION_CACHE = list(page)

    await bridge.send({
        "type": "music_recommendations_result",
        "tracks": page,
        "offset": safe_offset,
        "hasMore": has_more,
        "append": append,
    })


async def handle_music_control(
    action: str,
    position: Any = None,
    video_id: Any = None,
    query: Any = None,
    offset: Any = None,
    limit: Any = None,
    append: Any = None,
    **extra: Any,
) -> None:
    if action == "search":
        search_query = query if isinstance(query, str) else extra.get("query")
        raw_offset = offset if offset is not None else extra.get("offset", 0)
        raw_limit = limit if limit is not None else extra.get("limit", 15)
        raw_append = append if append is not None else extra.get("append", False)
        asyncio.create_task(
            _handle_music_search(
                search_query,
                offset=_bounded_int(raw_offset, 0, 0, 200),
                limit=_bounded_int(raw_limit, 15, 1, 30),
                append=bool(raw_append),
            )
        )
        return
    if action == "recommendations":
        raw_offset = offset if offset is not None else extra.get("offset", 0)
        raw_limit = limit if limit is not None else extra.get("limit", 15)
        raw_append = append if append is not None else extra.get("append", True)
        asyncio.create_task(
            _handle_music_recommendations(
                offset=_bounded_int(raw_offset, 0, 0, 200),
                limit=_bounded_int(raw_limit, 15, 1, 30),
                append=bool(raw_append),
            )
        )
        return
    async with _MUSIC_CONTROL_LOCK:
        await _handle_music_control_locked(action, position, video_id)


async def _handle_music_control_locked(action: str, position: Any = None, video_id: Any = None) -> None:
    global _MUSIC_PLAYBACK, _MUSIC_QUEUE, _MUSIC_QUEUE_INDEX, _MUSIC_COMMAND_ID
    global _MUSIC_HISTORY_ID

    if action == "sync":
        event = _music_snapshot_event()
        if event:
            await bridge.send(_music_wire_event(event))
        await bridge.send({"type": "music_control_result", "ok": True})
        return

    if action in {"pause", "resume", "stop"}:
        if _MUSIC_PLAYBACK:
            new_state = "paused" if action == "pause" else ("playing" if action == "resume" else "stopped")
            _MUSIC_PLAYBACK = {**_MUSIC_PLAYBACK, "state": new_state}
            if action == "stop":
                _MUSIC_PLAYBACK["currentTime"] = 0.0
            await bridge.send(_music_wire_event(_music_snapshot_event() or {}))
        await bridge.send({"type": "music_control_result", "ok": True})
        return

    if action not in {"next", "previous", "play"}:
        await bridge.send({
            "type": "music_control_result",
            "ok": False,
            "error": "Playback controls are handled by the browser player.",
        })
        return
    if not _MUSIC_PLAYBACK and action != "play":
        await bridge.send({
            "type": "music_control_result",
            "ok": False,
            "error": "There is no active track to control.",
        })
        return

    if action in {"next", "previous"} and len(_MUSIC_QUEUE) < 2:
        await bridge.send({
            "type": "music_control_result", "ok": False,
            "error": "No cached similar tracks are available.",
        })
        return
    if action == "play":
        if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            await bridge.send({"type": "music_control_result", "ok": False, "error": "That recommendation could not be played."})
            return
        next_index = next((i for i, item in enumerate(_MUSIC_QUEUE) if item["videoId"] == video_id), -1)
        if next_index < 0:
            selected = next(
                (item for item in (*_MUSIC_RECOMMENDATION_CACHE, *_MUSIC_SEARCH_CACHE) if item.get("videoId") == video_id),
                None,
            )
            if selected is None:
                await bridge.send({"type": "music_control_result", "ok": False, "error": "That recommendation is no longer available."})
                return
            _MUSIC_QUEUE.append(selected)
            next_index = len(_MUSIC_QUEUE) - 1
    else:
        next_index = _MUSIC_QUEUE_INDEX + (1 if action == "next" else -1)
        if next_index < 0 or next_index >= len(_MUSIC_QUEUE):
            await bridge.send({"type": "music_control_result", "ok": False, "error": "There are no more tracks in this mix."})
            return

    track = _MUSIC_QUEUE[next_index]
    if _MUSIC_PLAYBACK:
        _account_music_listen(
            float(_MUSIC_PLAYBACK.get("currentTime", 0) or 0),
            str(_MUSIC_PLAYBACK.get("state", "paused")),
            _MUSIC_PLAYBACK.get("duration"), flush=True,
        )
    _finish_music_history(_MUSIC_PLAYBACK.get("duration") if _MUSIC_PLAYBACK else None)
    _MUSIC_HISTORY_ID = None
    _MUSIC_QUEUE_INDEX = next_index
    _MUSIC_COMMAND_ID += 1
    _remember_music_track(track)
    music_data.cache_tracks([track], source_title=track.get("title", ""))
    _MUSIC_PLAYBACK = {
        "state": "loading",
        "commandId": _MUSIC_COMMAND_ID,
        "videoId": track["videoId"],
        "title": track["title"],
        "url": track["url"],
        "artist": track.get("artist", ""),
        "yt_ui": "show",
        "currentTime": 0.0,
        "duration": track.get("duration"),
    }
    recommendations = _refresh_music_recommendations()
    await bridge.send(_music_wire_event({
        "type": "music_playback",
        **_MUSIC_PLAYBACK,
        "tracks": _MUSIC_QUEUE,
        "queueIndex": _MUSIC_QUEUE_INDEX,
        "recommendations": recommendations,
    }))
    await bridge.send({"type": "music_control_result", "ok": True})


async def handle_music_state(snapshot: Dict[str, Any]) -> None:
    """Record the browser player's confirmed state and actual listening position."""
    global _MUSIC_PLAYBACK, _MUSIC_HISTORY_ID, _MUSIC_QUEUE_INDEX, _MUSIC_COMMAND_ID
    async with _MUSIC_CONTROL_LOCK:
        current = _MUSIC_PLAYBACK
        if current is None or not isinstance(snapshot, dict):
            return
        if snapshot.get("videoId") != current.get("videoId"):
            return
        command_id = snapshot.get("commandId")
        if isinstance(command_id, int) and command_id != current.get("commandId"):
            return

        state = snapshot.get("state")
        allowed = {"loading", "playing", "paused", "buffering", "blocked", "error", "ended", "stopped"}
        if state not in allowed:
            return
        position = snapshot.get("currentTime", current.get("currentTime", 0))
        duration = snapshot.get("duration", current.get("duration"))
        position = float(position) if isinstance(position, (int, float)) and math.isfinite(position) else 0.0
        position = max(0.0, position)
        duration = float(duration) if isinstance(duration, (int, float)) and math.isfinite(duration) and duration > 0 else current.get("duration")
        if isinstance(duration, (int, float)):
            position = min(position, float(duration))

        previous_state = str(current.get("state", "loading"))
        if state == "playing" and _MUSIC_HISTORY_ID is None:
            track = _MUSIC_QUEUE[_MUSIC_QUEUE_INDEX] if _MUSIC_QUEUE and _MUSIC_QUEUE_INDEX < len(_MUSIC_QUEUE) else current
            _start_music_history(track)
        elif _MUSIC_HISTORY_ID is not None:
            _account_music_listen(
                position,
                "playing" if previous_state == "playing" else previous_state,
                duration,
                flush=state in {"paused", "blocked", "error", "stopped"},
                defer_write=True,
            )

        if state == "ended":
            if _MUSIC_HISTORY_ID is not None:
                _account_music_listen(position, "playing", duration, flush=True, complete=True, defer_write=True)
                _MUSIC_HISTORY_ID = None
            if _MUSIC_AUTOPLAY and _MUSIC_QUEUE_INDEX + 1 < len(_MUSIC_QUEUE):
                _MUSIC_QUEUE_INDEX += 1
                next_track = _MUSIC_QUEUE[_MUSIC_QUEUE_INDEX]
                _MUSIC_COMMAND_ID += 1
                _remember_music_track(next_track)
                music_data.cache_tracks([next_track], source_title=next_track.get("title", ""))
                _MUSIC_PLAYBACK = {
                    "state": "loading", "commandId": _MUSIC_COMMAND_ID,
                    "videoId": next_track["videoId"], "title": next_track["title"],
                    "url": next_track["url"], "artist": next_track.get("artist", ""),
                    "yt_ui": "show", "currentTime": 0.0,
                    "duration": next_track.get("duration"),
                }
                recommendations = _refresh_music_recommendations()
                event = {
                    "type": "music_playback", **_MUSIC_PLAYBACK,
                    "tracks": _MUSIC_QUEUE, "queueIndex": _MUSIC_QUEUE_INDEX,
                    "recommendations": recommendations,
                }
            else:
                event = {
                    "type": "music_playback", **current, "state": "stopped",
                    "currentTime": 0.0, "tracks": _MUSIC_QUEUE,
                    "queueIndex": _MUSIC_QUEUE_INDEX,
                    "recommendations": _music_recommendations(),
                }
                _MUSIC_PLAYBACK = None
            await bridge.send(_music_wire_event(event))
            return

        if state == "stopped":
            event = {
                "type": "music_playback", **current, "state": "stopped",
                "currentTime": 0.0, "tracks": _MUSIC_QUEUE,
                "queueIndex": _MUSIC_QUEUE_INDEX,
                "recommendations": _music_recommendations(),
            }
            _finish_music_history(duration)
            _MUSIC_HISTORY_ID = None
            _MUSIC_PLAYBACK = None
            await bridge.send(_music_wire_event(event))
            return

        _MUSIC_PLAYBACK = {
            **current,
            "state": state,
            "currentTime": position,
            "duration": duration,
            "errorMessage": str(snapshot.get("errorMessage", ""))[:240],
            "ytErrorCode": snapshot.get("ytErrorCode"),
        }
        state_changed = state != previous_state
        duration_changed = duration != current.get("duration")
        if state_changed or duration_changed:
            await bridge.send(_music_wire_event({
                "type": "music_playback", **_MUSIC_PLAYBACK,
                "tracks": _MUSIC_QUEUE, "queueIndex": _MUSIC_QUEUE_INDEX,
                "recommendations": _music_recommendations(),
            }))