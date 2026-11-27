import json
import os
import random
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Literal

import scrapetube

try:
    from mcp.server.mcpserver import MCPServer as ServerClass
except ImportError:
    from mcp.server.fastmcp import FastMCP as ServerClass

mcp = ServerClass("YouTube Music Player")

IPC_SOCKET = Path("/tmp/hina_music_mpv.sock")
LOG_FILE = Path("/tmp/hina_mpv.log")
COOKIES_BROWSER = os.getenv("YTMCP_COOKIES_BROWSER", "").strip()
COOKIES_FILE = os.getenv("YTMCP_COOKIES_FILE", "").strip()

_mpv_proc: subprocess.Popen | None = None
_mpv_log_handle = None


def _sleep_backoff(attempt: int, base: float = 0.5, cap: float = 2.0) -> None:
    delay = min(cap, base * (2 ** attempt)) + random.uniform(0.2, 0.9)
    time.sleep(delay)


def get_top_video(query: str, max_retries: int = 2) -> dict | None:
    videos = get_search_videos(query, limit=1, max_retries=max_retries)
    return videos[0] if videos else None


def _video_text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        runs = value.get("runs")
        if isinstance(runs, list):
            return "".join(str(run.get("text", "")) for run in runs if isinstance(run, dict)).strip()
        simple = value.get("simpleText")
        if isinstance(simple, str):
            return simple
    return ""


def _track_title_key(title: str) -> str:
    """Normalize common YouTube version labels so alternate uploads dedupe."""
    words = re.findall(r"[a-z0-9]+", title.casefold())
    ignored = {
        "official", "video", "audio", "music", "lyrics", "lyric", "visualizer",
        "provided", "vevo", "hd", "4k", "hq", "live", "remastered", "remaster",
        "version", "explicit", "clean", "topic", "shorts", "officially",
    }
    return " ".join(sorted({word for word in words if word not in ignored}))


def _video_duration(video: dict) -> float | None:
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


def get_search_videos(query: str, limit: int = 12, max_retries: int = 2) -> list[dict]:
    cleaned = " ".join(query.split()).strip()
    if not cleaned:
        return []
    for attempt in range(max_retries):
        try:
            videos = scrapetube.get_search(
                query=cleaned,
                limit=limit,
                sleep=0,
                sort_by="relevance",
                results_type="video",
            )
            results = []
            seen = set()
            seen_titles = set()
            for video in videos:
                if not isinstance(video, dict):
                    continue
                video_id = video.get("videoId")
                if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) or video_id in seen:
                    continue
                title = _video_text(video.get("title")) or cleaned
                title_key = _track_title_key(title)
                if title_key and title_key in seen_titles:
                    continue
                seen.add(video_id)
                if title_key:
                    seen_titles.add(title_key)
                result = {
                    "videoId": video_id,
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                    "title": title,
                }
                duration = _video_duration(video)
                if duration:
                    result["duration"] = duration
                artist = _video_text(video.get("ownerChannelName") or video.get("channel"))
                if artist:
                    result["artist"] = artist
                results.append(result)
                if len(results) >= limit:
                    break
            return results
        except Exception:
            if attempt == max_retries - 1:
                raise
        _sleep_backoff(attempt)
    return []


def _send_ipc(payload: dict, timeout: float = 1.5) -> dict:
    if not IPC_SOCKET.exists():
        raise RuntimeError("No active mpv IPC socket found (nothing is currently playing).")
    raw = (json.dumps(payload) + "\n").encode("utf-8")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(timeout)
            client.connect(str(IPC_SOCKET))
            client.sendall(raw)
            chunks = []
            while True:
                chunk = client.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
                if b"\n" in chunk:
                    break
            lines = b"".join(chunks).decode("utf-8", errors="replace").strip().splitlines()
            if not lines:
                return {"error": "empty_response"}
            return json.loads(lines[-1])
    except ConnectionRefusedError as exc:
        # mpv may have exited while leaving its IPC socket behind.
        try:
            IPC_SOCKET.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError("No active music playback session was found.") from exc
    except (FileNotFoundError, ConnectionResetError, BrokenPipeError) as exc:
        raise RuntimeError("No active music playback session was found.") from exc


def _stop_existing_mpv() -> None:
    global _mpv_proc, _mpv_log_handle
    try:
        if IPC_SOCKET.exists():
            _send_ipc({"command": ["quit"]}, timeout=0.8)
            time.sleep(0.2)
    except Exception:
        pass

    if _mpv_proc and _mpv_proc.poll() is None:
        _mpv_proc.terminate()
        try:
            _mpv_proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            _mpv_proc.kill()
    _mpv_proc = None

    if _mpv_log_handle:
        try:
            _mpv_log_handle.close()
        except OSError:
            pass
        _mpv_log_handle = None

    if IPC_SOCKET.exists():
        try:
            IPC_SOCKET.unlink()
        except OSError:
            pass


def _build_mpv_command(url: str) -> list[str]:
    if not shutil.which("mpv"):
        raise RuntimeError("mpv binary not found in PATH.")

    ytdl_raw = ["remote-components=ejs:github"]
    if COOKIES_FILE:
        ytdl_raw.append(f"cookies={COOKIES_FILE}")
    elif COOKIES_BROWSER:
        ytdl_raw.append(f"cookies-from-browser={COOKIES_BROWSER}")

    return [
        "mpv",
        "--no-video",
        "--really-quiet",
        f"--input-ipc-server={IPC_SOCKET}",
        "--ytdl=yes",
        f"--ytdl-raw-options={','.join(ytdl_raw)}",
        url,
    ]


@mcp.tool()
def play_music(query: str = "", artist: str = "", song: str = "", url: str = "") -> str:
    """Play a YouTube URL directly, or search a music query and cache relevant tracks."""
    global _mpv_proc, _mpv_log_handle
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
        current_title = song.strip() or query.strip() or "Music"
        videos = [{
            "videoId": match.group(1),
            "url": direct_url,
            "title": current_title,
            **({"artist": artist.strip()} if artist.strip() else {}),
        }]
        combined = current_title
    else:
        videos = get_search_videos(combined, limit=12)
    if not videos:
        return f"No video found for query: {combined!r}"

    current = videos[0]
    # Preserve YouTube's relevance order; shuffled results made the mix feel random.
    queue = videos[:10]

    _stop_existing_mpv()
    cmd = _build_mpv_command(current["url"])
    _mpv_log_handle = open(LOG_FILE, "w", encoding="utf-8")
    _mpv_proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=_mpv_log_handle,
        start_new_session=True,
    )

    for _ in range(20):
        if IPC_SOCKET.exists():
            break
        time.sleep(0.1)
    if not IPC_SOCKET.exists():
        _stop_existing_mpv()
        return "The music player did not become ready. Check that mpv and YouTube playback are available."

    return json.dumps(
        {"hina_music_queue": True, "query": combined, "tracks": queue},
        ensure_ascii=False,
    )


@mcp.tool()
def pause_music(action: Literal["pause", "resume", "toggle"] = "toggle") -> str:
    """Pause, resume, or toggle playback on the currently running mpv session."""
    try:
        if action == "pause":
            resp = _send_ipc({"command": ["set_property", "pause", True]})
        elif action == "resume":
            resp = _send_ipc({"command": ["set_property", "pause", False]})
        else:
            resp = _send_ipc({"command": ["cycle", "pause"]})
    except RuntimeError as exc:
        return str(exc)
    except OSError as exc:
        return f"Music playback could not be reached: {exc.strerror or type(exc).__name__}."

    if resp.get("error") not in (None, "success"):
        return f"mpv pause command returned: {resp}"
    return f"Playback action '{action}' applied."


@mcp.tool()
def stop_music() -> str:
    """Stop playback and close the active mpv session."""
    _stop_existing_mpv()
    return "Music stopped."


if __name__ == "__main__":
    mcp.run(transport="stdio")
