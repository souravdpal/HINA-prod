# Image search skill

## Goal
Return a useful gallery of images that match the user's request.

## Required MCP tools
- `search_images`
- `scrape_images_from_url`

## Execution steps
1. Extract the requested subject and any style, place, or time period.
2. Call `search_images` once with the exact requested count. It searches Bing Images only, paginates through results, and deduplicates image URLs. Do not silently replace an explicit count with a smaller default.
3. For a request that also asks for research or verification, use relevant `source_page_url` links from the image results as leads and open those pages with `read_website`. Image-search metadata alone is not evidence for factual claims.
4. Return the gallery with short, accurate alt text.

For a user-provided webpage URL, call `scrape_images_from_url` with the requested count to collect that page's embedded image URLs, then show the results. The scraper only fetches public HTTP(S) pages, follows only public redirects, and rejects local/private-network destinations. Use `@image-search <URL>` for a direct call. A number before `images` sets the requested count, for example `@image-search 1000 images https://example.com/gallery` or `@image-search 1000 images of red foxes`. Return as many unique results as Bing or the page actually provides, and say plainly if fewer are available.

## Output format
Show the image gallery without source-link cards or a long explanation.

## Guards
Use image search only when images are requested. Do not claim that every requested image was found if fewer results were returned. Do not invent image details absent from results.
