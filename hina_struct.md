# Hina v4: architecture and file map

This guide describes the current working tree in this checkout. It follows the source code and configuration; it does not claim that every optional provider, integration, or external service is currently reachable. Secret values in `.env` were not inspected. The root `Hina_v4_practical_feature_checklist.txt` is a planning checklist, not an implementation manifest.

## 1. The short version

Hina is a local web application made of four cooperating runtime layers:

1. **Next.js UI** in `hinav4-frontend/` renders the chat, sidebar, music player, artifacts, and structured tool activity.
2. **Node gateway** in `server/gateway.mjs` relays WebSocket messages between the UI and Python bridge connections. It does not call models.
3. **Python model host** in `python/mcp_helper/core/model_host.py` owns the turn, history/context, model calls, MCP planning, tool execution, and final formatting.
4. **MCP child processes** are started over stdio from `python/mcp_helper/mcp_servers.json` when a turn needs their tools. They provide search, files, memory, music, YouTube, image search, Docker, GitHub, and Notion capabilities.

```mermaid
flowchart LR
  UI[Next.js chat UI] <-->|WebSocket /| GW[Node gateway :8787]
  GW <-->|WebSocket /agent| HOST[Python model_host.py]
  HOST -->|provider HTTP or SDK call| AI[ai_registry / core.llm_client]
  HOST -->|MCP stdio, on demand| MCP[MCP child processes]
  MCP --> SEARCH[Search / scraper / YouTube / images]
  MCP --> FILES[File tools / Docker]
  MCP --> MEMORY[SQLite history and memory]
  MCP --> MUSIC[Music tools and music_data.db]
  MCP -->|tool/status frames| GW
  HOST -->|text, links, tables, artifacts, done| GW
  GW --> UI
```

The gateway broadcasts UI messages to all connections registered as agents and relays agent frames to all connected UI tabs. The actual chat turn handler is `model_host.py`; other bridge connections from MCP tools are used to display tool activity or structured output. `/health` is HTTP and reports the counts of UI and agent WebSockets plus whether a turn is open.

## 2. Main directories and runtime processes

| Path | Purpose | Runtime role |
|---|---|---|
| `server/` | Node WebSocket gateway and local launcher | Gateway and launcher processes |
| `hinav4-frontend/` | Next.js app, routes, chat components, UI state | Next server process; browser code runs in the user's browser |
| `python/mcp_helper/` | Python model host, MCP definitions, routing, tools, skills, config | Model-host process and on-demand MCP child processes |
| `python/subhelper/` | Web scraping, image search, YouTube search, browser bridge helpers | Imported by model host and MCP tools |
| `python/mcp_helper/data/` | Durable conversation and saved memory SQLite data | Created/read by `core/history.py` |
| `python/search_data/` | Research result archives and page scrape cache | Created/read by `search_mcp.py` and `subhelper/scraper.py` |
| `python/outputs/` | Generated files and uploaded PDFs | Read/written by file tools and frontend upload/download routes |
| `python/.chrome_profile/` | Persistent Chromium/Selenium profile for Google AI Mode scraping | Used by `search_mcp.py` through the scraper helper |
| `python/hinav4/` | Python virtual environment | Supplies Python and installed packages to MCP subprocess commands |
| `hinav4-frontend/node_modules/`, `.next/` | Installed JS packages and generated Next build/development data | Build/runtime support; not Hina conversation storage |

### Entrypoints and processes

- `cd hinav4-frontend && npm run dev` runs `server/run-local.mjs dev`. For a loopback WebSocket URL, the launcher checks `/health`, starts `server/gateway.mjs` if needed, then starts the Next dev server. `npm start` uses the same wrapper with Next's production `start` mode.
- `./hina.sh start` launches the development web app, gateway, and Python model host together; it activates `python/hinav4` and records managed process IDs. Run `./hina.sh stop` to stop those processes.
- `node server/gateway.mjs` can start the gateway by itself. Defaults are `127.0.0.1:8787`, with UI WebSocket `/` and agent WebSocket `/agent`. It also serves `GET /health`.
- `python/mcp_helper/model_host.py` is the Python entrypoint. It imports `core.model_host.main()`, which requires at least one provider key and then runs `UIBridge.serve(...)` to receive turns and music messages.
- `npm run dev` does not start the model host; use `./hina.sh start` for the full local stack or start the host separately with the configured Python interpreter/environment.
- MCP processes are launched only when the planner connects to the selected servers. In `mcp_servers.json`, Python entries currently use absolute paths under `/home/sourav/hina_v4/python/...`; moving the checkout requires updating those commands or changing the config.
- `python/subhelper/agent_host.py` is a small demo bridge host, not the production model loop. `python/mcp_helper/test_*.py` are test files, not runtime entrypoints.

## 3. One chat request, end to end

1. `app/page.tsx` and `app/chat/page.tsx` render `features/chat/components/ChatPage.tsx`.
2. `Composer.tsx` submits the text to `useChat.ts`. The hook assigns an ID/session ID and sends `{type:"user_message", id, text, sessionId}` through `lib/socket.ts` to `ws://127.0.0.1:8787/` (override with `NEXT_PUBLIC_CHAT_WS_URL`).
3. `server/gateway.mjs` checks that at least one agent connection exists, marks the turn open, and broadcasts the request to agent sockets. With no agent it sends an error with `done:true` directly to that UI.
4. `UIBridge` in `python/subhelper/hina_ui.py` receives the frame. The production host's `bridge.serve(run_agent_turn, ...)` starts a cancellable turn task. MCP tools use the same bridge helpers to send running/success/error cards and structured UI frames.
5. `run_agent_turn` binds the session ID in context, resolves follow-ups using recent conversation rows, builds a short retrieved-memory context, and calls `_run_agent_turn`.
6. `_run_agent_turn` chooses a direct `@` mode, a plain-model response, or an MCP-planned response. For a planned turn it reads server config, selects likely servers, launches them over MCP stdio, asks each for its actual tool definitions, loads relevant skill notes, plans/validates up to four tool calls, executes them, then synthesizes an answer.
7. Model calls go through `AICaller` in `core/llm_client.py`; result frames are emitted over the WebSocket. Research can include citations and image results; files include links/artifact frames; tool progress is shown before the final response.
8. `gateway.mjs` forwards frames to the UI. `parseFrame`/`expandUnified` in `protocol.ts` and `lib/unify.ts` normalize them; `state.ts` updates the message. `parts/registry.tsx` chooses `TextPart`, `ToolPart`, `StatusPart`, `LinksPart`, `ImagePart`, `TablePart`, `ArtifactPart`, or `ErrorPart`. A `done:true` frame unlocks the composer.

The frontend reconnects the WebSocket, sends cancel frames on Stop, and marks a turn stalled after the configured idle period (default 30 seconds). The gateway also sends a terminal error if the last agent disconnects during an open turn and sends pings every 25 seconds.

## 4. Parsing and routing user input

| Input | Where it is interpreted | Result |
|---|---|---|
| Ordinary text | `ChatPage.submit` → `useChat.send` → `model_host._run_agent_turn` | If it does not look tool-related, Hina asks the human-chat model directly. Research, file, memory, website, image, music, and other recognized requests go through planning/routing. |
| `@server query` | Composer picker uses `/api/mcp-servers`; backend `direct_mcp.parse_direct_mcp_mention` requires the whole message to match a known mention | Direct handlers are implemented for `@web-research`, `@image-search`, `@youtube`, and `@music`. A known but internal server such as `@notion` or `@github` is rejected as reserved for internal use; those integrations are reached through normal planning. |
| `/clear` | Exact trimmed command in `ChatPage.tsx` | Stops an active turn, clears the visible reducer state, and assigns a new browser conversation/session ID. It does **not** delete SQLite rows or saved browser history. |
| `/config` | Exact trimmed command in `ChatPage.tsx` | Opens `FeatureMaker`, a UI protocol/rendering configuration editor. It does **not** select a backend provider/model or change API keys. |
| PDF attachment | `Composer.tsx` → `POST /api/uploads` | Saves a validated PDF under `python/outputs/` and changes the prompt to ask Hina to read/summarize that filename. The backend file reader can read `outputs/` and `uploads/`. |

The `@` picker is a convenience, not the authoritative parser: UI visibility comes from `/api/mcp-servers`, while the backend applies its own whole-message syntax and reserved-server rules. A text such as “please use @music…” embedded in a longer sentence is not necessarily a direct command.

### Skills and tool guides

`python/mcp_helper/skills/*.md` files are human-written workflow instructions. `core/skill_loader.py` resolves only configured Markdown paths inside the skills directory, truncates each guide, and includes the relevant ones in the planner's system prompt only when their server has connected tools. Skills are prompt text, not executable code and not a separate MCP server. Their listed tool names are intersected with tools actually discovered from MCP. `core/skills.py` is a backwards-compatible wrapper.

## 5. MCP tools and how results get back to the UI

`python/mcp_helper/mcp_servers.json` is the MCP source of truth. `core/config.py` reads it, expands `${ENV_NAME}` references from the process environment, and produces stdio server parameters. At runtime the host discovers each selected server's tools and JSON input schemas instead of relying only on the display names in the config.

| Config name | MCP program / main implementation | Tools or role |
|---|---|---|
| `web-research` | `search_mcp.py` → `subhelper/scraper.py` | `web_search`, `read_website`; research and page reading |
| `notion` | `npx @notionhq/notion-mcp-server` | Notion search/read/write tools; requires `NOTION_TOKEN` |
| `github` | `npx @modelcontextprotocol/server-github` | GitHub repository/file/issue/PR tools; requires a GitHub token |
| `youtube` | `youtube_mcp.py` → `subhelper/yt_finder.py` | `yt_finder`, returns a selected video and URL |
| `music` | `music_mcp.py` → `core/music.py`, `music_data.py`, `subhelper/yt_lister.py` | Search, playback, recommendations, top tracks |
| `image-search` | `image_mcp.py` → `subhelper/image_helper.py` | `search_images`, returns gallery items |
| `hina-ui` | `hina_ui_mcp.py` → `subhelper/hina_ui.py` | Internal `ui_send`; reserved for output bridge |
| `file-tools` | `tools/file_tools.py` | Create/read/inspect PDF and other files, ZIPs, HTML artifacts |
| `docker-sandbox` | `docker_mcp.py` | `docker_run_test`, runs bounded test commands in ephemeral containers |
| `memory` | `tools/memory.py` → `core/history.py` | Search past chats, search saved memories, save a memory note |

Tools are wrapped by `@track` in `subhelper/hina_ui.py` where configured. That wrapper emits a `running` activity frame, then `ok` or `error` with a bounded summary/result. `UIBridge.build_frame` normalizes status, text, table, image, link, artifact, and error fields; only `done:true` ends a turn. The model host emits the final response and safety-net `done` when the handler returns.

## 6. Model registry, invocation, and the reported failures

### Where models and keys come from

`python/mcp_helper/ai_registry.py` is a compatibility import shim. The actual registry and adapter code is `python/mcp_helper/core/llm_client.py` (`AICaller`, `ModelRegistry`, `KeyPool`). In the current source:

- Provider priority is **Groq → Gemini → SambaNova → Cerebras → Copilot**.
- The router traverses tiers by requested mode, then interleaves models by index across providers in provider order. It skips duplicate provider/model pairs and unavailable/cooldown models/keys. Copilot's `auto` candidate is appended where applicable.
- Tier order: `COMPLEX`: PRO then MID; `CODE`, `CODE_FILES`, `AGENT`: MID then PRO then LOW; `SUMMARIZER`, `HUMAN`, `COMMAND`: LOW then MID.
- Model lists are static in source. Exact eligibility depends on the requested mode/tier:

| Provider | PRO | MID | LOW |
|---|---|---|---|
| Groq | `qwen/qwen3.8-27b`, `openai/gpt-oss-120b` | `openai/gpt-oss-20b` | `qwen/qwen3.8-27b`, `openai/gpt-oss-20b` (special speech/guard entries in the source list are excluded from chat) |
| Gemini | `gemini-4-hydrogen`, `gemini-3.8-flash` | `gemini-3.6-flash`, `gemma-4-31b-it`, `gemma-4-26b-a4b-it` | `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite` |
| SambaNova | `GLM-5.3`, `MiniMax-M3.1-Flash` | `gpt-oss-120b` | `gemma-4-31B-it` |
| Cerebras | `gpt-oss-120b` | `qwen-3.8-27b` | `qwen-3.8-27b` |
| Copilot | `auto` | — | — |
- Key pools read `GROQ_API_KEY` and `api1`…`api6`; `GEMINI_API_KEY` and `gem1`…`gem6`; `SAMBANOVA_API_KEY`, `nova1`, `nova2`; `CEREBRAS_API_KEY`, `cb1`…`cb5`; and Copilot/GitHub token aliases (`COPILOT_GITHUB_TOKEN`, `tk`, `GITHUB_PAT`, `GITHUB_COPILOT_API_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN`). Duplicate key values are deduplicated. Pools rotate keys, pace calls, and cool down rate-limited/auth-failed keys.
- `core/config.py` loads environment files from its configured candidate paths and does not overwrite already-set environment values. `python/mcp_helper/.env.example` documents variable names; the actual root `.env` is local configuration and should not be committed or exposed.
- Main defaults from `core/model_host.py`: temperature `0.35`, max tokens `8192`, per-request timeout `AI_REQUEST_TIMEOUT=15` seconds (bounded 3–25), call budget `AI_CALL_BUDGET_SECONDS=45` (bounded 10–120), max model attempts `24` (bounded 1–32), and continuations `2` (bounded 0–3). These are environment-overridable.

### Prompt, tool schema, and `tool_choice`

The planner does **not** call provider-native function/tool calling. It constructs a catalog from MCP tool names, descriptions, and schemas, asks a model for a JSON plan in the system prompt, parses that text, and validates the plan and arguments locally against schemas returned by the MCP server. `core/agent_loop.py` defines the plan shape and reference resolution; `core/mcp_manager.py` validates tool arguments; `core/tool_protocol.py` normalizes legacy textual tool markup.

There is no `tool_choice` setting or provider `tools` payload in the current `core/llm_client.py`. A tool catalog in prompt text is not the same as a provider tool schema in the request. The caller builds the logical system/user messages once and reuses them for fallback candidates. `shape_system_prompt` adds the mode instructions, and JSON modes add JSON-format instructions. Gemini maps system-role content into `system_instruction` and sends the non-system content as `contents`; chat-completions adapters send system/user messages; Copilot flattens role labels into text.

JSON enforcement is not identical across providers: for supported OpenAI-compatible adapters the caller may add `response_format: {type:"json_object"}`; Gemini sets `response_mime_type="application/json"` but does not pass a formal JSON schema. The returned text is still parsed and checked locally. Fallbacks reuse the same intended prompt and schema hint, but provider-specific transport/format enforcement differs. Continuation or retry text may be appended on a subsequent call.

### Why the four observed failures behave this way

**Groq `openai/gpt-oss-20b`, 400 mentioning `tool_choice` and tool calls.** The current Groq request adapter sends model, messages, temperature, and token limit, and optionally JSON `response_format`; it sends neither `tools` nor `tool_choice`. Therefore a server complaint about a `tool_choice`/tool-call combination cannot be attributed to a native tool declaration in this request path. The code does not preserve a complete request/response dump, so the complaint may come from a different deployed code version, an upstream/proxy transformation, or provider-side validation. Also, if the response contains native `message.tool_calls` but no text content, this caller reads content and does not execute the calls as MCP actions. Some 400 responses trigger one lower-token retry, but the body still has no native tool fields. Groq's official docs separately describe native tool calling and support for GPT-OSS; that is distinct from how this application is currently invoking it: [Groq local tool calling](https://console.groq.com/docs/tool-use/local-tool-calling), [Groq tool-use overview](https://console.groq.com/docs/tool-use/overview).

**Gemini `gemma-4-26b-a4b-it`, “8s deadline” and `400 INVALID_ARGUMENT`.** There is no hard-coded eight-second Gemini timeout. The SDK timeout is the smaller of the configured per-request timeout and the remaining global call budget, so it can become eight seconds if eight seconds remain after earlier attempts or if the runtime setting leaves that value. Gemini's `HttpOptions(timeout=...)` sets the client request deadline; that is separate from Google's HTTP response status. A `400 INVALID_ARGUMENT` is a server-side request rejection, not evidence by itself that the eight-second timeout expired. The strongest source-level suspect is JSON-mode config: this model is **not** marked `supports_json_mode` in the registry, but `_call_gemini` unconditionally sends `response_mime_type="application/json"` for every JSON call. If Gemini rejects constrained JSON output for this model, that mismatch can produce `INVALID_ARGUMENT`; the code does not capture the full error body here, so this is a likely explanation, not a confirmed diagnosis. It does not send a formal response schema, native tools, or `tool_choice`. Current Google documentation lists Gemma on the Gemini API and documents system instructions; the adapter does intentionally provide `system_instruction`, so “Gemma cannot take a system prompt” is not established by the source: [Gemma on Gemini API](https://gemma.ai/deployment/gemini-api/), [Google Gen AI SDK HTTP options](https://googleapis.github.io/python-genai/index.html).

**SambaNova `402`.** The adapter treats an HTTP status of 400 or greater as an error. A generic 402 is not a rate-limit/key-cooldown condition in this code, so that model attempt fails and routing moves to another candidate. The model-error path breaks out of that model's key loop instead of burning through all SambaNova keys. There is no preflight check that removes a provider because its account has run out of credit, and there is no persistent provider-disable flag for 402. Other SambaNova models can still be tried later in the same fallback sequence, and the failed model can be tried again on a later turn if selected.

**Cerebras `cerebras_cloud_sdk` missing.** Cerebras imports `cerebras.cloud.sdk` lazily when the provider adapter is first called. If absent, the call returns a “not installed” error and the current `AICaller` marks Cerebras disabled in memory for the rest of that process, then continues fallback. The package appears in `python/mcp_helper/requirements-ai.txt`, but listing it there does not mean it was installed into the interpreter that ran the host. There is no startup dependency preflight, so a fresh process can reach and attempt Cerebras again.

In short: candidate selection is registry-driven, not live capability discovery. Missing provider SDKs and billing/quota states do not remove a provider at startup; ordinary failures fall through, with special cooldowns only for recognized status/error categories.

## 7. Persistence, databases, JSON, and caches

### SQLite databases

| File | Tables / keys | Readers and writers |
|---|---|---|
| `python/mcp_helper/data/conversation_history.sqlite3` | `turns(id, user_text, assistant_text, created_at, session_id)` with `(session_id,id)` index; `memories(id, content, tags, created_at)`; FTS5 virtual tables `turns_fts(user_text,assistant_text)` and `memories_fts(content,tags)`; insert/update triggers keep FTS indexes aligned | `core/history.py` creates schema and implements writes, recent turns, history search, memory search, and context assembly. `tools/memory.py` exposes it as MCP tools. `model_host.py` reads recent turns and saves the completed turn when it sends the terminal frame. WAL mode may create adjacent `-wal`/`-shm` files while open. |
| `python/mcp_helper/music_data.db` | `discovery_cache(video_id PK, title, canonical_key, artist, url, source_title, cached_at, expires_at, shown_count, last_shown)`; `listening_history(event_id PK, canonical_key, canonical_title, raw_title, artist, played_at, listened_seconds, duration_seconds, completion_ratio)`; `rankings(item_type,canonical_key PK pair,title,artist,score,play_count,avg_completion,last_played,shown_count,last_shown,updated_at)`; `search_queries(query_key PK,raw_query,search_count,last_searched)` | `music_data.py` owns the schema/cache/history/ranking operations. `core/music.py`, `music_mcp.py`, and `subhelper/yt_lister.py` use it. Discovery rows expire after about 30 days; listening history/rankings support recommendations. WAL mode may create adjacent `-wal`/`-shm` files. |
| `python/.chrome_profile/**` SQLite/LevelDB stores | Chromium-managed cookie, web data, preferences, service-worker/cache and browser-internal stores; actual profile includes `Default/Cookies`, `CriticalActions.db`, performance/optimization DBs, code/GPU cache DBs, LevelDB folders, `Local State`, and `Preferences` | Chromium/Selenium, launched by the Google AI Mode scraper, owns these formats. They are browser session/profile state, not Hina relational application tables. Some profile files can contain authentication/session data. |

Conversation-context retrieval is automatic on each turn: `model_host.py` reads up to eight recent turns for follow-up resolution, then `format_context()` adds the newest two and up to two sufficiently relevant older turns (FTS5 plus a bounded 500-row fuzzy scan; final context is capped at 1,800 characters). Explicit `search_past_chats` uses the same history search; `search_saved_memories` queries the memory FTS index. `save_memory_note` writes only when the model plans that tool, caps a note at 2,000 characters and tags at 300 characters, and is described by its skill as for durable facts the user asked Hina to remember.

### JSON and configuration files

- `python/mcp_helper/mcp_servers.json`: `mcpServers` object keyed by server name. Values include `enabled`, UI label/description/tools/direct mode, `skillPath`, process `command`/`args`, and child `env`. `${NAME}` values are resolved by `core/config.py`. This is configuration, not a user-data database.
- `python/mcp_helper/.env.example`: sample environment variable names and defaults. The actual `.env` files are loaded from candidate locations by `core/config.py`; their secret contents were not inspected.
- `python/search_data/research-<id>.json`: one research archive per run. Stores the query, extracted text, AI-mode/SearXNG/browser errors, source and image lists, selected passages, follow-up questions, elapsed time, JSON path, and creation time. `search_mcp.py` creates it atomically via a temporary JSON file and rename.
- `python/search_data/_cache/<sha1(url)>.json`: scrape cache entries with URL/final URL, status, page title, text, images, and error. `subhelper/scraper.py` reads/writes it with an approximately 24-hour TTL.
- `python/.chrome_profile/Local State`, `Default/Preferences`, `component_crx_cache/metadata.json`, and `extensions_crx_cache/metadata.json`: Chromium-owned profile settings/cache metadata, not Hina config.
- `hinav4-frontend/package.json` and `package-lock.json`: Node scripts and exact dependency tree; `tsconfig.json`, `next.config.ts`, and `eslint.config.mjs` configure frontend build/type/lint behavior. `.vscode/settings.json` configures editor behavior. These do not hold chat state.
- Runtime search archives and page caches are generated data, not source fixtures; do not treat every file in `python/search_data/` as a separately versioned schema.

### Browser localStorage

| Key | Shape/use | Owner |
|---|---|---|
| `hina.chat-history.v1` | Up to 12 `{id,title,updatedAt,messages}` records; caps serialized storage around 1.5 million characters. IDs are browser session IDs. | `hooks/useChatHistory.ts` |
| `chat.modelConfig.v1` | `ModelConfig`: WebSocket protocol/stall/reconnect behavior; enabled UI features; markdown parsers; tool labels/icons; link/callout/fence rules; canvas behavior. Not provider credentials/model selection. | `config-context.tsx`, `model.config.ts`, `FeatureMaker.tsx` |
| `hina-sidebar-preferences` | `{mode,width}` for expanded/compact/hidden sidebar and width | `ChatPage.tsx` |
| `hina-music-search-queries` | Recent search cue `{query,count,lastSearched}` entries (bounded list) | `MusicRecommendations.tsx` |
| `hina-music-track-cache` | Cached track records with source query and cache timestamp (bounded list) | `MusicRecommendations.tsx` |
| `hina-music-state` | Last playback snapshot: track/playback info, position, state, update timestamp; stale snapshots expire | `MusicNowPlaying.tsx` |
| `hina-music-compact`, `hina-music-minimized` | Boolean strings for player layout preferences | `MusicNowPlaying.tsx` |

### Other runtime-only state and caches

- `python/outputs/` contains generated `.txt`, `.md`, `.html`, `.csv`, `.pdf`, `.zip`, and uploaded PDFs. The frontend upload endpoint validates PDF type/signature and limits uploads to 2 MB. `tools/file_tools.py` resolves safe output paths, writes atomically, and applies format/read-size limits. `app/api/outputs/[filename]/route.ts` validates the filename and resolved path and serves a download response.
- `python/uploads/` is also an allowed lookup location in `tools/file_tools.py`, but the current frontend upload route stores in `python/outputs/`.
- `.next/` stores generated Next manifests/build/incremental caches; Python `__pycache__` stores compiled bytecode. Neither is a business database.
- Provider key rotation/cooldowns, active UI bridge queues, active conversation context variables, current music queue/player snapshots, and some recommendation/search caches live in process memory. Restarting the backend loses those in-memory pieces; music listening/ranking data remains in SQLite.

## 8. Search, scraping, YouTube, music, files, and Docker

### Web research, website reading, and citations

`search_mcp.py::web_search` calls `subhelper.scraper.research_web`. That helper can use SearXNG (default local URL `http://localhost:8080/search`), browser/Google AI Mode scraping through the persistent Selenium profile, and page scraping. Research data is archived in `python/search_data/`. `core/web_evidence.py` compacts results into usable source evidence and removes browser-navigation noise; `core/evidence.py` scores evidence and asks the model to keep claims grounded. `model_host._synthesize_and_emit` creates the final answer, normalizes source links/images, and runs an evidence review for web observations. The UI receives links and images as structured frame fields, then `LinksPart` and `ImageGallery` render them.

`read_website` uses `core/browser_agent.py` to validate HTTP(S) URLs and redirect targets against local/private addresses, fetch/parse the page, and use a browser fallback when needed. This is separate from ordinary web search.

### YouTube and music

- `youtube_mcp.py` exposes `yt_finder` from `subhelper/yt_finder.py` for a best-match video result. The MCP tool returns metadata/link; the standalone helper demo can use `mpv`, but the MCP path itself does not launch `mpv`.
- `subhelper/yt_lister.py` searches YouTube with `scrapetube`, falls back to parsing YouTube HTML, ranks candidates, and refreshes the SQLite discovery cache. `app/api/music/search/route.ts` invokes it as a subprocess for the UI music-search flow.
- `music_mcp.py` exposes search, play, pause/resume/stop, top-track, and recommendation tools. `core/music.py` owns the active in-memory player and queue, emits `music_playback`/recommendation frames, tracks listening progress, and persists history/rankings through `music_data.py`.
- `MusicNowPlaying.tsx` embeds/controls the YouTube player, sends `music_control` and `music_state` frames, and persists a recent browser snapshot. `/api/music/search` has a 15-second subprocess timeout. `HINA_MUSIC_AUTOPLAY` defaults to enabled.
- Direct `@youtube` and `@music` route through `direct_mcp.py`; ordinary music requests can instead be planned through MCP.

### Image search

`image_mcp.py` calls `subhelper/image_helper.py`, which searches Bing Images through Selenium and returns image URL/alt/caption/source information to the bridge. `ImageGallery.tsx` renders the result. No separate application database is defined for image search.

### Files, artifacts, output, and citations

`tools/file_tools.py` implements `create_file`, `create_pdf`, `create_zip`, `create_html_artifact`, `read_pdf`, `read_any_file`, and `inspect_file`. It confines normal file reads/writes to configured output/upload directories, sanitizes names, writes generated content atomically, and returns metadata including `download_url: /api/outputs/<filename>`. PDF work uses Python PDF libraries; file reads have explicit size bounds. `core/file_requests.py` recognizes file/research report requests; `core/artifact_handler.py` cleans/validates generated HTML or document source. For a generated file, the model host can ask a content model for the body, call the relevant MCP tool, inspect the result, and return a link or artifact frame. The download URL resolves to the Next route under `app/api/outputs/`.

Text rendering is handled in two stages: bridge `build_frame`/`core/tool_protocol.py` normalize structured or legacy text output; frontend `lib/detect.ts`, `lib/markdown.ts`, `rich/RichText.tsx`, `InlineView.tsx`, and `parts/` components turn it into rendered Markdown, source links, tables, images, tool cards, and artifact previews. Source citations are built/checked on the backend; the frontend displays the links it receives and does not independently verify factual citations.

### Docker sandbox

`docker_mcp.py::docker_run_test` checks that the Docker CLI/daemon works, stages allowed input/output files in a temporary directory, creates a short-lived container without network access, sets resource limits (for example memory/CPU/PID caps), runs the selected language command with a bounded timeout, copies allowed output back, caps returned logs, then force-removes the container. It emits tool activity through the UI bridge and returns a JSON result with exit status/output. It is an optional local dependency: Hina can run without Docker, but that tool will fail when invoked if Docker is unavailable.

## 9. File-by-file connection map

This is the application-owned source map (generated dependency files and virtual-environment package files are intentionally not enumerated individually).

### `server/`

| File | Connects to |
|---|---|
| `gateway.mjs` | `ws` from frontend dependencies; relays UI `/` and Python `/agent` sockets; exposes `/health`. |
| `run-local.mjs` | Starts/checks the gateway, then starts Next using files/dependencies under `hinav4-frontend/`. |

### Frontend routes and shell

| File | Connects to |
|---|---|
| `app/page.tsx`, `app/chat/page.tsx` | Both entry pages render `ChatPage`. |
| `app/layout.tsx` | Root HTML/layout and shared app metadata/styles. |
| `app/api/chat-status/route.ts` | Polls gateway `/health`; `ChatPage` uses it for agent/ready status. |
| `app/api/mcp-servers/route.ts` | Reads MCP config to provide the composer catalog and UI labels. |
| `app/api/uploads/route.ts` | Validates and stores uploaded PDFs in `python/outputs/`. |
| `app/api/outputs/[filename]/route.ts` | Validates and serves files from `python/outputs/`. |
| `app/api/music/search/route.ts` | Runs `subhelper/yt_lister.py` and returns track search/recommendation data. |
| `package.json` / `package-lock.json` | Start/build/lint scripts and the pinned Next/React/ws dependency graph. |
| `next.config.ts`, `tsconfig.json`, `eslint.config.mjs` | Next, TypeScript, and lint configuration. |

### Frontend chat files

| Path | Connection/role |
|---|---|
| `features/chat/components/ChatPage.tsx` | App composition; chat/history/catalog/config/music/sidebar; intercepts `/clear` and `/config`. |
| `components/Composer.tsx` | Text/PDF submission, `@` catalog picker, commands and composer states. |
| `components/FeatureMaker.tsx` | Edits the frontend `ModelConfig`; does not configure backend LLM providers. |
| `components/MessageList.tsx`, `MessageView.tsx` | Message list and per-message rendering. |
| `components/CanvasPanel.tsx` | Live HTML/code/markdown artifact preview. |
| `components/MusicNowPlaying.tsx`, `YouTubePlayer.tsx`, `MusicRecommendations.tsx` | Player iframe/controls, playback persistence, music search and recommendations. |
| `hooks/useChat.ts` | Sends requests/cancel, maintains WebSocket chat state, interprets incoming frames. |
| `hooks/useChatHistory.ts` | Loads/saves browser conversation list to localStorage. |
| `hooks/useMcpCatalog.ts` | Fetches `/api/mcp-servers` for direct mention options. |
| `lib/socket.ts` | WebSocket connect/reconnect/send/close. |
| `protocol.ts`, `lib/unify.ts` | Frame types, normalization, legacy/multiple-frame expansion. |
| `lib/detect.ts`, `lib/markdown.ts` | Text/markdown interpretation and inline structure detection. |
| `lib/youtube.ts` | YouTube/player URL and ID helpers. |
| `state.ts` | Chat reducer, message/part state, phase and connection state. |
| `config-context.tsx`, `model.config.ts` | Browser-persisted UI protocol/render/tool-label configuration. |
| `canvas-context.tsx`, `music-context.tsx` | UI state shared across preview and player components. |
| `parts/types.ts`, `parts/registry.tsx` | Structured message-part types and render dispatch. |
| `parts/TextPart.tsx`, `ToolPart.tsx`, `StatusPart.tsx`, `TablePart.tsx`, `ImagePart.tsx`, `ImageGallery.tsx`, `LinksPart.tsx`, `ArtifactPart.tsx`, `ErrorPart.tsx` | Render their respective WebSocket frame parts. |
| `rich/RichText.tsx`, `InlineView.tsx`, `CodeBlock.tsx`, `DataTable.tsx`, `LinkChip.tsx`, `ArtifactCard.tsx` | Markdown, inline code/links, code, tables, and artifact preview primitives. |
| `icons.ts`, `sample-stream.ts`, `styles/chat.css` | Icon lookup, sample data, and app styles. |

### Python host and core modules

| File | Connection/role |
|---|---|
| `python/mcp_helper/model_host.py` | Thin production entrypoint importing `core.model_host.main`. |
| `python/mcp_helper/ai_registry.py` | Compatibility exports from `core.llm_client`. |
| `core/model_host.py` | Orchestrates inbound turns, history/context, direct commands, MCP discovery/planning/execution, model synthesis, UI output, music controls. |
| `core/llm_client.py` | Model tiers, provider/key pools, request adapters, JSON parsing, retries, cooldowns, and fallback. |
| `core/config.py` | Loads environment files and `mcp_servers.json`, expands server env references. |
| `core/planning.py` | Tool-intent heuristics and fallback plan generation. |
| `core/agent_loop.py` | Plan schema, step validation, argument/reference resolution. |
| `core/mcp_manager.py` | MCP tool catalog/capability manifest and argument validation. |
| `core/skill_loader.py`, `core/skills.py` | Safe skill loading, tool binding, rendered planner prompt, compatibility API. |
| `core/context_engine.py` | Detects contextual follow-ups and resolves references to prior turns. |
| `core/history.py` | Conversation/memory SQLite schema, writes, FTS/fuzzy retrieval and prompt context. |
| `core/tool_protocol.py` | Legacy tool-markup parsing/sanitization and normalized tool observations. |
| `core/file_requests.py` | Detects file/research-to-file requests and derives queries. |
| `core/artifact_handler.py` | Cleans/validates generated artifact source and file outputs. |
| `core/evidence.py`, `core/web_evidence.py` | Scores/compacts source observations and supports final citation grounding. |
| `core/browser_agent.py` | Validates/fetches/cleans website URLs and page content. |
| `core/music.py` | Process-local playback state/queue and persisted music behavior. |
| `direct_mcp.py` | Parses and dispatches exact `@` direct commands. |
| `hina_ui_mcp.py`, `subhelper/hina_ui.py` | Internal UI MCP and shared WebSocket bridge/frame utilities. |
| `tools/file_tools.py`, `tools/memory.py` | MCP servers for files/artifacts and durable memory/history. |
| `search_mcp.py`, `youtube_mcp.py`, `music_mcp.py`, `image_mcp.py`, `docker_mcp.py` | MCP server entrypoints for their named capability. |
| `music_data.py` | Music SQLite schema, cache, canonical song keys, listening/ranking/recommendation storage. |
| `mcp_servers.json` | Server IDs, enabled flags, commands, UI catalog, skill paths, child env. |
| `skills/*.md` | Human-written per-capability plans/guards, loaded into selected model prompts. |
| `requirements-ai.txt` | Python runtime/development package requirements, including optional provider/tool dependencies. |
| `test_agent_architecture.py`, `test_direct_mcp.py` | Tests for routing/direct commands and agent architecture. |

### `python/subhelper/`

| File | Connection/role |
|---|---|
| `hina_ui.py` | Shared WebSocket bridge, message receiver, output frame builder, `@track` status wrapper. |
| `scraper.py` | Web search orchestration, scrape cache, Google/SearXNG/browser integration helpers. |
| `yt_finder.py` | Candidate search/ranking for the `youtube` MCP server. |
| `yt_lister.py` | Multi-result YouTube search/cache refresh for music. |
| `image_helper.py` | Selenium-based image search used by `image_mcp.py`. |
| `agent_host.py` | Standalone demonstration host; not used as the main model host. |

### Root, package, and project-support files

| File | Connection/role |
|---|---|
| `.env` (local, optional) | Runtime environment values read by `core/config.py` from candidate paths; contains secrets and was not opened for this inspection. |
| `.gitignore` | Excludes local environments, caches, secrets, and runtime-generated data from normal version control. |
| `.vscode/settings.json` | Editor behavior only. |
| `Hina_v4_practical_feature_checklist.txt` | Product planning notes; it explicitly distinguishes confirmed from planned features, so it should not be read as proof of implementation. |
| `hinav4-frontend/README.md`, `python/mcp_helper/README.md` | Project/runtime notes; they do not launch services. |
| `hinav4-frontend/AGENTS.md` | Instructions for coding work in the Next.js subtree; not part of the app runtime. |
| `python/mcp_helper/__init__.py`, `core/__init__.py`, `tools/__init__.py`, `python/subhelper/__init__.py` | Python package markers/import surfaces; application behavior is in the modules above. |
| `python/mcp_helper/.env.example` | Example names/defaults for model, search, and integration environment variables; safe template, not live credentials. |

## 10. Operational notes and known limits from the source

- `mcp_servers.json` currently embeds absolute checkout paths for several Python commands, so it is not location-independent.
- The composer configuration screen controls how the UI parses/displays protocol frames. Backend provider/model choice, credentials, timeouts, and fallback are controlled in the Python environment and `core/llm_client.py`.
- `@notion` and `@github` are not direct command modes even though those MCP servers exist; use a natural-language request and let the planner connect them.
- Browser chat history and SQLite conversation history are separate stores. `/clear` starts a new visible chat but leaves durable history available for retrieval.
- The bridge and tools can continue to emit progress even when model synthesis later fails; the terminal frame is the signal that the UI may unlock.
- The provider errors supplied in the original report are not reproduced here. The exact failing HTTP bodies are not stored in this tree, so the explanations above distinguish source-confirmable request construction from likely but unverified external causes.
