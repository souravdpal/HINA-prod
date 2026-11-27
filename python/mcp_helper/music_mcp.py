import json
import os
import random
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


def _sleep_backoff(attempt: int, base: float = 1.5, cap: float = 30.0) -> None:
    delay = min(cap, base * (2 ** attempt)) + random.uniform(0.2, 0.9)
    time.sleep(delay)


def get_top_video(query: str, max_retries: int = 4) -> dict | None:
    cleaned = " ".join(query.split()).strip()
    if not cleaned:
        return None
    for attempt in range(max_retries):
        try:
            videos = scrapetube.get_search(
                query=cleaned,
                limit=1,
                sleep=2,
                sort_by="relevance",
                results_type="video",
            )
            video = next(videos, None)
            if isinstance(video, dict) and video.get("videoId"):
                vid_id = video["videoId"]
                return {
                    "id": vid_id,
                    "url": f"https://www.youtube.com/watch?v={vid_id}",
                }
        except Exception:
            if attempt == max_retries - 1:
                raise
        _sleep_backoff(attempt)
    return None


def _send_ipc(payload: dict, timeout: float = 1.5) -> dict:
    if not IPC_SOCKET.exists():
        raise RuntimeError("No active mpv IPC socket found (nothing is currently playing).")
    raw = (json.dumps(payload) + "\n").encode("utf-8")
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
def play_music(query: str = "", artist: str = "", song: str = "") -> str:
    """Search YouTube for a music query (or artist + song) and play the top result in mpv."""
    global _mpv_proc, _mpv_log_handle
    combined = query.strip() or f"{artist} {song}".strip()
    if not combined:
        return "Provide a search query, artist, or song name."

    time.sleep(random.uniform(0.6, 1.5))
    video = get_top_video(combined)
    if not video:
        return f"No video found for query: {combined!r}"

    _stop_existing_mpv()
    cmd = _build_mpv_command(video["url"])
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

    return f"Playing {video['url']} (id={video['id']}) for query: {combined!r}"


@mcp.tool()
def pause_music(action: Literal["pause", "resume", "toggle"] = "toggle") -> str:
    """Pause, resume, or toggle playback on the currently running mpv session."""
    if action == "pause":
        resp = _send_ipc({"command": ["set_property", "pause", True]})
    elif action == "resume":
        resp = _send_ipc({"command": ["set_property", "pause", False]})
    else:
        resp = _send_ipc({"command": ["cycle", "pause"]})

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
