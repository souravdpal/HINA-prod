# Image search skill

## Goal
Return a useful gallery of images that match the user's request.

## Required MCP tools
- `search_images`

## Execution steps
1. Extract the requested subject and any style, place, or time period.
2. Call `search_images` once with up to 20 results for a broad request.
3. Return the gallery with short, accurate alt text.

## Output format
Show the image gallery without source-link cards or a long explanation.

## Guards
Use image search only when images are requested. Do not claim that every requested image was found if fewer results were returned. Do not invent image details absent from results.
