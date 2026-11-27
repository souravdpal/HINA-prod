import scrapetube
import subprocess

def get_top_video(query: str) -> dict | None:
    videos = scrapetube.get_search(
        query=query,
        limit=1,
        sort_by="relevance",
        results_type="video",
    )
    video = next(videos, None)
    if not video or "videoId" not in video:
        return None

    vid_id = video["videoId"]
    return {
        "id": vid_id,
        "url": f"https://www.youtube.com/watch?v={vid_id}",
    }



result = get_top_video("snowman slowed")
print(result.get("url"))
subprocess.run(["mpv",str(result.get("url"))])

