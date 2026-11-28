# YouTube Finder skill

## Goal
Find and return the single best matching YouTube video for the user's query using `yt_finder`.

## Required MCP tools
- `yt_finder`

## Execution steps
1. Extract the clean topic or video title from the user's request.
2. Call `yt_finder(query=...)` once to retrieve the single best matching video.
3. Share the video title, channel/duration if available, and its `youtube.com/watch?v=...` link so the UI embeds the interactive player.

## Output format
Return a short summary naming the single best matching video and include its YouTube URL in `links` and Markdown.

## Guards
Return only one best video per query unless the user explicitly asks for multiple. Never invent a YouTube URL or video ID.
