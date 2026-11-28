# Music skill

## Goal
Search for and play the track the user named, or control the active player session.

## Required MCP tools
- `play_music`
- `search_music`
- `get_recommendations`
- `get_top_tracks`

## Execution steps
1. Preserve the requested artist, track, and version details.
2. Use `play_music` for playback and `search_music` for discovery-only requests.
3. Use `get_recommendations` with the current track when available.
4. Confirm the action in one short sentence.

## Output format
Use a concise human-readable confirmation. Never expose internal queue payloads.

## Guards
Pause, resume, next, previous, and stop operate on the existing browser player session; do not start a new search for those controls. Use only tools in the connected Music capability manifest.
