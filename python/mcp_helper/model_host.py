import asyncio
import json
import logging
import os
import re
import sys
import uuid
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("hina.model_host")

BASE_DIR = Path(__file__).resolve().parent.parent  # /home/sourav/hina_v4/python
HERE = Path(__file__).resolve().parent

for p in (str(BASE_DIR), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

from direct_mcp import DIRECT_MCP_MODES, infer_image_query, parse_direct_mcp_mention, resolve_direct_mcp_call  # noqa: E402


def _load_env_files() -> None:
    """Load KEY=VALUE entries from .env files and normalize groq_api -> GROQ_API_KEY / api1."""
    candidates = [
        HERE / ".env",
        Path.cwd() / ".env",
        BASE_DIR / ".env",
        BASE_DIR.parent / ".env",
        Path.home() / ".env",
    ]
    seen: set[Path] = set()
    for env_path in candidates:
        resolved = env_path.resolve()
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        for raw_line in resolved.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export ") :].strip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if not key:
                continue
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            os.environ.setdefault(key, val)

    groq_val = os.getenv("GROQ_API_KEY")
    if not groq_val:
        for k, v in os.environ.items():
            if k.lower() in ("groq_api_key", "groq_api", "groq_key", "api1") and v:
                groq_val = v
                os.environ["GROQ_API_KEY"] = v
                break
    if groq_val and not os.getenv("api1"):
        os.environ["api1"] = groq_val


_load_env_files()

from ai_registry import AICaller, Format, JSONSanitizer, Mode  # noqa: E402
from subhelper.hina_ui import get_bridge, UI_SYSTEM_PROMPT  # noqa: E402

bridge = get_bridge()
ai_caller = AICaller(
    temperature=float(os.getenv("AI_TEMPERATURE", "0.35")),
    max_tokens=int(os.getenv("AI_MAX_TOKENS", "4096")),
    request_timeout=int(os.getenv("AI_REQUEST_TIMEOUT", "22")),
)

MCP_CONFIG_PATH = HERE / "mcp_servers.json"
_ENV_PLACEHOLDER_RE = re.compile(r"^\$\{([A-Z0-9_]+)\}$")

MAX_LOOP_STEPS = 12

UI_UX_PROTOCOL = """
## How to Format Responses & UI Payloads (`ui_send`)
1. **Language & tone:** Always reply in English unless the user explicitly writes in another language. Never lecture, scold, or refuse benign public-figure photo, style, or entertainment queries just because words like "hot" or "sexy" are used; fulfill safely and helpfully without preachiness.
2. **Never put JSON or `<tool_call>` markup inside `text`:** `text` must be pure, human-readable Markdown (`## Headings`, `- bullets`, `**bold**`). Never write `{"text": ...}`, literal `\\n` escapes, or `<tool_call>` tags inside `text`.
3. **Send `links` and `images` as structured arrays, not raw dumps:**
  - `links`: list of `{"url": "https://...", "title": "Short Source Name"}` (omit `/goto` or broken URLs).
  - `images`: list of `{"url": "https://...", "alt": "Short caption"}` (use clean results from `web_search` or `search_images`; keep to at most 4–5).
4. **Do not dump raw tool JSON or internal file paths:** Summarize facts clearly in your own words; do not paste raw JSON blocks or `search_data/*.json` paths into `text`.
5. **Single final emission:** Call `ui_send(..., done=True)` once your answer is ready. Avoid sending redundant duplicate status/text updates.
""".strip()

_XML_TOOL_CALL_RE = re.compile(
    r"<tool_call>\s*<function=([^>\s]+)>(.*?)</function>\s*</tool_call>",
    re.DOTALL | re.IGNORECASE,
)

_TOOL_CALL_JSON_RE = re.compile(
    r'\{\s*"tool_call"\s*:\s*\{.*?\}\s*\}',
    re.DOTALL,
)


# ---------------------------------------------------------------------------
# 1. Load MCP servers from mcp_servers.json
# ---------------------------------------------------------------------------
def _resolve_env_map(raw_env: dict | None) -> Dict[str, str]:
    merged: Dict[str, str] = dict(os.environ)
    if not raw_env:
        return merged

    for key, val in raw_env.items():
        if isinstance(val, str):
            m = _ENV_PLACEHOLDER_RE.match(val.strip())
            if m:
                env_key = m.group(1)
                if env_key in os.environ:
                    merged[key] = os.environ[env_key]
                continue
        if val is not None:
            merged[key] = str(val)
    return merged


def _read_mcp_server_entries(config_path: Path = MCP_CONFIG_PATH) -> Dict[str, Any]:
    if not config_path.exists():
        return {}

    data = json.loads(config_path.read_text(encoding="utf-8"))
    raw_servers = data.get("mcpServers", data)
    return raw_servers if isinstance(raw_servers, dict) else {}


def load_mcp_servers(config_path: Path = MCP_CONFIG_PATH) -> Dict[str, StdioServerParameters]:
    raw_servers = _read_mcp_server_entries(config_path)
    servers: Dict[str, StdioServerParameters] = {}

    for name, cfg in raw_servers.items():
        if not isinstance(cfg, dict):
            continue
        if cfg.get("enabled", True) is False:
            continue

        command = cfg.get("command")
        args = cfg.get("args", [])
        if not command or not isinstance(args, list):
            continue

        servers[name] = StdioServerParameters(
            command=str(command),
            args=[str(a) for a in args],
            env=_resolve_env_map(cfg.get("env")),
        )

    return servers


# ---------------------------------------------------------------------------
# 2. Local Python tools (optional, no separate MCP server needed)
# ---------------------------------------------------------------------------
LOCAL_TOOL_HANDLERS: Dict[str, Callable[..., Any]] = {}
LOCAL_TOOL_SCHEMAS: List[Dict[str, Any]] = []


# ---------------------------------------------------------------------------
# 3. Payload, sanitizer & tool-call helpers
# ---------------------------------------------------------------------------
def _sanitize_tool_name(raw_name: Any) -> str:
    if not isinstance(raw_name, str):
        return ""
    return raw_name.split("<|", 1)[0].strip()


def _strip_tool_markup(text: str) -> str:
    cleaned = _XML_TOOL_CALL_RE.sub("", text)
    cleaned = re.sub(r"<tool_call>.*?</tool_call>", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    cleaned = _TOOL_CALL_JSON_RE.sub("", cleaned)
    return cleaned.strip()


def _extract_mcp_text(call_result) -> str:
    if not getattr(call_result, "content", None):
        return ""
    parts = [getattr(block, "text", str(block)) for block in call_result.content]
    return "\n".join(parts)


_MUSIC_PLAYBACK: Dict[str, str] | None = None


def _music_playback_event(
    tool_name: str,
    fn_args: Dict[str, Any],
    tool_output: str,
) -> Optional[Dict[str, str]]:
    global _MUSIC_PLAYBACK

    if tool_name == "play_music" and tool_output.startswith("Playing "):
        match = re.search(
            r"https?://(?:www\.)?youtube\.com/watch\?v=([A-Za-z0-9_-]{11})",
            tool_output,
        )
        if not match:
            return None

        title = str(fn_args.get("query") or "").strip()
        if not title:
            song = str(fn_args.get("song") or "").strip()
            artist = str(fn_args.get("artist") or "").strip()
            title = " by ".join(value for value in (song, artist) if value) or "Music"
        _MUSIC_PLAYBACK = {
            "state": "playing",
            "videoId": match.group(1),
            "title": title,
            "url": match.group(0),
            "yt_ui": "hidden",
        }
        return {"type": "music_playback", **_MUSIC_PLAYBACK}

    if tool_name == "pause_music" and tool_output.startswith("Playback action '") and _MUSIC_PLAYBACK:
        action = str(fn_args.get("action") or "toggle")
        if action == "pause":
            state = "paused"
        elif action == "resume":
            state = "playing"
        else:
            state = "paused" if _MUSIC_PLAYBACK["state"] == "playing" else "playing"
        _MUSIC_PLAYBACK = {**_MUSIC_PLAYBACK, "state": state}
        return {"type": "music_playback", **_MUSIC_PLAYBACK}

    if tool_name == "stop_music" and tool_output == "Music stopped." and _MUSIC_PLAYBACK:
        event = {"type": "music_playback", **_MUSIC_PLAYBACK, "state": "stopped", "yt_ui": "show"}
        _MUSIC_PLAYBACK = None
        return event

    return None


async def _run_direct_mcp_turn(
    server_name: str,
    query: str,
    server_entries: Dict[str, Any],
) -> None:
    config = server_entries.get(server_name)
    raw_ui_config = config.get("ui", {}) if isinstance(config, dict) else {}
    ui_config = raw_ui_config if isinstance(raw_ui_config, dict) else {}
    display_name = ui_config.get("label", server_name)

    if not isinstance(config, dict) or config.get("enabled", True) is False:
        await bridge.emit(error=f"{display_name} is disabled in mcp_servers.json.", done=True)
        return
    direct_mode = DIRECT_MCP_MODES.get(server_name)
    if direct_mode is None or ui_config.get("directMode") != direct_mode:
        await bridge.emit(error=f"{display_name} is reserved for internal use and cannot run directly.", done=True)
        return
    if not query:
        hint = ui_config.get("hint", f"Add a query after @{server_name}.")
        await bridge.emit(text=str(hint), done=True)
        return

    direct_call = resolve_direct_mcp_call(server_name, query)
    if direct_call is None:
        await bridge.emit(
            error=f"Could not map that request to a direct {display_name} action. Try: {ui_config.get('hint', '')}",
            done=True,
        )
        return

    tool_name, fn_args = direct_call
    params = load_mcp_servers().get(server_name)
    if params is None:
        await bridge.emit(error=f"{display_name} is not enabled or configured.", done=True)
        return

    await bridge.emit(status=f"Running {tool_name} directly via {display_name}…", icon="Server")
    call_id = uuid.uuid4().hex[:8]
    track_in_host = server_name in {"music", "image-search"}
    if track_in_host:
        await bridge.send({"tool": {"id": call_id, "name": tool_name, "state": "running", "args": fn_args}})

    try:
        async with AsyncExitStack() as stack:
            read, write = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            listed = await session.list_tools()
            if not any(tool.name == tool_name for tool in listed.tools):
                raise RuntimeError(f"Tool '{tool_name}' is not available on {display_name}.")
            result = await session.call_tool(tool_name, fn_args)
            tool_output = _extract_mcp_text(result)

        if track_in_host:
            state = "error" if getattr(result, "isError", False) else "ok"
            await bridge.send({
                "tool": {
                    "id": call_id,
                    "name": tool_name,
                    "state": state,
                    "summary": tool_output.splitlines()[0][:120] if tool_output else state,
                    "output": tool_output,
                }
            })

        if getattr(result, "isError", False):
            await bridge.emit(error=tool_output or f"{display_name} returned an error.", done=True)
            return

        if server_name == "music":
            playback_event = _music_playback_event(tool_name, fn_args, tool_output)
            if playback_event:
                await bridge.send(playback_event)
            await bridge.emit(text=tool_output or "Music command completed.", done=True)
            return

        parsed_output: Any = None
        try:
            parsed_output = json.loads(tool_output)
        except json.JSONDecodeError:
            pass
        if isinstance(parsed_output, dict):
            if isinstance(parsed_output.get("error"), str) and parsed_output["error"]:
                await bridge.emit(error=parsed_output["error"], done=True)
                return
            if server_name == "image-search":
                raw_images = parsed_output.get("images")
                image_items = []
                source_links = []
                if isinstance(raw_images, list):
                    for image in raw_images:
                        if not isinstance(image, dict):
                            continue
                        image_url = image.get("thumbnail_url") or image.get("image_url")
                        if not isinstance(image_url, str) or not image_url:
                            continue
                        title = image.get("title")
                        image_items.append({
                            "url": image_url,
                            "alt": title if isinstance(title, str) else query,
                        })
                        source_url = image.get("source_page_url")
                        if isinstance(source_url, str) and source_url:
                            source_links.append({
                                "url": source_url,
                                "title": title if isinstance(title, str) and title else source_url,
                            })
                await bridge.emit(
                    text=f"Found {len(image_items)} images for '{query}'." if image_items else f"No image results found for '{query}'.",
                    links=_normalize_links(source_links),
                    images=_normalize_images(image_items),
                    done=True,
                )
                return
            summary = parsed_output.get("summary")
            links = _normalize_links(parsed_output.get("links"))
            images = _normalize_images(parsed_output.get("images"))
            await bridge.emit(
                text=summary if isinstance(summary, str) and summary else "Search completed.",
                links=links,
                images=images,
                done=True,
            )
        elif not tool_output:
            await bridge.emit(error=f"{display_name} returned no output.", done=True)
        else:
            await bridge.emit(text=tool_output, done=True)
    except asyncio.CancelledError:
        raise
    except Exception as error:
        logger.exception("Direct MCP request failed for %s", server_name)
        if track_in_host:
            await bridge.send({
                "tool": {
                    "id": call_id,
                    "name": tool_name,
                    "state": "error",
                    "summary": str(error).splitlines()[0][:120],
                }
            })
        await bridge.emit(error=f"{display_name} failed: {error}", done=True)


def _clean_markdown_text(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    text = _strip_tool_markup(raw.strip())

    if text.startswith("{") and text.endswith("}"):
        parsed = JSONSanitizer.extract_and_parse(text)
        if isinstance(parsed, dict):
            if isinstance(parsed.get("tool_call"), dict):
                args = parsed["tool_call"].get("arguments") or {}
                if isinstance(args, dict) and isinstance(args.get("text"), str):
                    text = _strip_tool_markup(args["text"])
                else:
                    return ""
            elif isinstance(parsed.get("text"), str):
                text = _strip_tool_markup(parsed["text"])

    if "\\n" in text and "\n" not in text:
        text = text.replace("\\r\\n", "\n").replace("\\n", "\n")

    text = re.sub(r"/[^\s\"']+search_data/research-[^\s\"']+\.json", "", text)
    return text.strip()


def _normalize_links(raw_links: Any) -> List[Dict[str, str]]:
    if not isinstance(raw_links, list):
        return []
    out: List[Dict[str, str]] = []
    seen = set()
    for item in raw_links:
        if isinstance(item, str):
            url = item.strip()
            title = url
        elif isinstance(item, dict):
            url = (item.get("url") or "").strip()
            title = (item.get("title") or item.get("domain") or url).strip()
        else:
            continue
        if not url or "google.com/goto" in url or url in seen:
            continue
        seen.add(url)
        out.append({"url": url, "title": title})
    return out[:6]


def _normalize_images(raw_images: Any) -> List[Dict[str, str]]:
    if not isinstance(raw_images, list):
        return []
    out: List[Dict[str, str]] = []
    seen = set()
    for item in raw_images:
        if isinstance(item, str):
            url = item.strip()
            alt = ""
        elif isinstance(item, dict):
            url = (item.get("url") or "").strip()
            alt = (item.get("alt") or item.get("caption") or "").strip()
        else:
            continue
        if not url or url in seen:
            continue
        seen.add(url)
        out.append({"url": url, "alt": alt})
    return out[:4]


def _normalize_ui_send_args(
    fn_args: Dict[str, Any],
    *,
    seen_image_urls: Optional[set[str]] = None,
) -> Dict[str, Any]:
    cleaned: Dict[str, Any] = dict(fn_args)

    if isinstance(cleaned.get("text"), str):
        s = cleaned["text"].strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                inner = json.loads(s)
                if isinstance(inner, dict):
                    for k in ("text", "links", "images", "status", "table", "artifact", "done"):
                        if k in inner and (k not in cleaned or k == "text"):
                            cleaned[k] = inner[k]
            except json.JSONDecodeError:
                pass

    if "text" in cleaned:
        cleaned["text"] = _clean_markdown_text(cleaned.get("text"))
    if "status" in cleaned and isinstance(cleaned["status"], str):
        cleaned["status"] = _clean_markdown_text(cleaned["status"])
    if "links" in cleaned:
        cleaned["links"] = _normalize_links(cleaned.get("links"))
    if "images" in cleaned:
        images = _normalize_images(cleaned.get("images"))
        if seen_image_urls is not None:
            images = [image for image in images if image["url"] not in seen_image_urls]
            seen_image_urls.update(image["url"] for image in images)
        cleaned["images"] = images

    return cleaned


def _build_tool_calling_prompt(base_system: str, tools: List[Dict[str, Any]]) -> str:
    tools_json = json.dumps(tools, ensure_ascii=False, indent=2)
    return (
        f"{base_system}\n\n"
        "## Dedicated UI Server (`hina-ui`)\n"
        "The `ui_send` tool is hosted on the `hina-ui` MCP server (`web-research` handles web search, "
        "`image-search` handles Bing image search, and `music` handles playback). Use `ui_send` to push status updates, markdown `text`, `links`, `images`, "
        "`tables`, or `artifacts`, and call `ui_send(..., done=True)` once your final answer is ready.\n\n"
        "## Available Tools\n"
        f"{tools_json}\n\n"
        "## How to Invoke a Tool\n"
        "When you need to call a tool, output ONLY this JSON object:\n"
        '{"tool_call": {"name": "<exact_tool_name>", "arguments": { ... }}}\n'
        "Do NOT output `<tool_call>` XML tags, `<|channel|>` markers, or raw JSON in normal chat replies.\n"
        "Once tools have run and you are ready to finish, call `ui_send(..., done=True)` "
        "and/or write your final clear Markdown answer in English."
    )


def _extract_tool_call(raw_text: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    if not raw_text:
        return None

    xml_match = _XML_TOOL_CALL_RE.search(raw_text)
    if xml_match:
        fn_name = _sanitize_tool_name(xml_match.group(1))
        body = xml_match.group(2).strip()
        args = JSONSanitizer.extract_and_parse(body)
        if not isinstance(args, dict):
            args = {}
        return fn_name, args

    parsed = JSONSanitizer.extract_and_parse(raw_text)
    if not isinstance(parsed, dict):
        return None

    tc = parsed.get("tool_call") if isinstance(parsed.get("tool_call"), dict) else None
    if tc is None and isinstance(parsed.get("name"), str) and ("arguments" in parsed or "parameters" in parsed):
        tc = parsed

    if not tc or not isinstance(tc.get("name"), str):
        return None

    name = _sanitize_tool_name(tc["name"])
    args = tc.get("arguments")
    if args is None:
        args = tc.get("parameters", {})
    if isinstance(args, str):
        parsed_args = JSONSanitizer.extract_and_parse(args)
        args = parsed_args if isinstance(parsed_args, dict) else {}
    if not isinstance(args, dict):
        args = {}
    return name, args


def _format_transcript_for_registry(messages: List[Dict[str, Any]]) -> str:
    parts: List[str] = []
    for m in messages[-8:]:
        role = m.get("role", "user")
        if role == "system":
            continue
        content = m.get("content", "")
        if isinstance(content, (dict, list)):
            content = json.dumps(content, ensure_ascii=False)
        content_str = str(content)
        if len(content_str) > 3500:
            content_str = content_str[:3500] + "... [truncated]"
        if role == "user":
            parts.append(f"User: {content_str}")
        elif role == "assistant":
            parts.append(f"Assistant: {content_str}")
        elif role == "tool":
            tool_name = m.get("name", "tool")
            parts.append(f"ToolResult ({tool_name}): {content_str}")
    return "\n\n".join(parts)


async def _call_registry_async(
    *,
    prompt: str,
    query: str,
    mode: Mode,
    fmt: Format = Format.TEXT,
    json_schema_hint: Optional[dict] = None,
):
    return await asyncio.to_thread(
        ai_caller.call,
        prompt=prompt,
        query=query,
        mode=mode,
        format=fmt,
        json_schema_hint=json_schema_hint,
    )


# ---------------------------------------------------------------------------
# 4. Main turn loop
# ---------------------------------------------------------------------------
async def run_agent_turn(user_text: str):
    print(f"\n[Frontend Query]: {user_text}")
    ui_done_sent = False
    last_emit_signature: Optional[str] = None
    seen_image_urls: set[str] = set()
    server_entries = _read_mcp_server_entries()
    direct_request = parse_direct_mcp_mention(user_text, server_entries)

    async def _emit_once(**kwargs: Any) -> None:
        nonlocal last_emit_signature
        sig = json.dumps(kwargs, sort_keys=True, ensure_ascii=False, default=str)
        if sig == last_emit_signature:
            return
        last_emit_signature = sig
        await bridge.emit(**kwargs)

    tool_to_session: Dict[str, ClientSession] = {}
    tool_to_server: Dict[str, str] = {}
    tool_schemas: List[Dict[str, Any]] = list(LOCAL_TOOL_SCHEMAS)

    try:
        if direct_request:
            await _run_direct_mcp_turn(*direct_request, server_entries)
            return

        mcp_servers = load_mcp_servers()
        async with AsyncExitStack() as stack:
            for server_name, params in mcp_servers.items():
                try:
                    read, write = await stack.enter_async_context(stdio_client(params))
                    session = await stack.enter_async_context(ClientSession(read, write))
                    await session.initialize()
                    listed = await session.list_tools()
                except Exception as srv_err:
                    print(f"  ! Failed to connect MCP server '{server_name}': {srv_err}")
                    continue

                for t in listed.tools:
                    if t.name in tool_to_session or t.name in LOCAL_TOOL_HANDLERS:
                        continue
                    tool_to_session[t.name] = session
                    tool_to_server[t.name] = server_name
                    tool_schemas.append({
                        "name": t.name,
                        "description": f"[{server_name}] {t.description or ''}".strip(),
                        "parameters": (
                            getattr(t, "input_schema", None)
                            or getattr(t, "inputSchema", None)
                            or {"type": "object", "properties": {}}
                        ),
                    })

            base_system = f"{UI_SYSTEM_PROMPT}\n\n{UI_UX_PROTOCOL}"
            system_with_tools = _build_tool_calling_prompt(base_system, tool_schemas)
            messages: List[Dict[str, Any]] = [
                {"role": "system", "content": system_with_tools},
                {"role": "user", "content": user_text},
            ]

            for step in range(MAX_LOOP_STEPS):
                transcript = _format_transcript_for_registry(messages)
                active_mode = Mode.AGENT if step < MAX_LOOP_STEPS - 1 else Mode.HUMAN

                res = await _call_registry_async(
                    prompt=system_with_tools,
                    query=transcript,
                    mode=active_mode,
                    fmt=Format.TEXT,
                )

                if not res.ok:
                    logger.error("AICaller failed on step %d: %s", step + 1, res.error)
                    if not ui_done_sent:
                        await _emit_once(
                            text=res.error or "All configured models/keys failed for this request.",
                            done=True,
                        )
                        ui_done_sent = True
                    break

                reply_text = res.text or ""
                parsed_call = _extract_tool_call(reply_text)

                if parsed_call:
                    fn_name, fn_args = parsed_call
                    messages.append({"role": "assistant", "content": reply_text})

                    if fn_name == "search_images":
                        query = fn_args.get("query")
                        if not isinstance(query, str) or not query.strip():
                            query = infer_image_query(user_text)
                            if query:
                                fn_args = {**fn_args, "query": query}
                                logger.warning("search_images omitted its query; recovered it from the user request.")
                            else:
                                await _emit_once(
                                    text="What would you like me to search for?",
                                    done=True,
                                )
                                ui_done_sent = True
                                break

                    if fn_name in LOCAL_TOOL_HANDLERS:
                        print(f"  -> [local] Calling {fn_name}({fn_args}) via {res.provider}/{res.model_used}")
                        try:
                            handler = LOCAL_TOOL_HANDLERS[fn_name]
                            out = handler(**fn_args)
                            tool_output = await out if asyncio.iscoroutine(out) else str(out)
                        except Exception as local_err:
                            tool_output = f"Local tool error: {local_err}"

                        messages.append({"role": "tool", "name": fn_name, "content": tool_output})
                        continue

                    session = tool_to_session.get(fn_name)
                    server_name = tool_to_server.get(fn_name, "unknown")

                    if not session:
                        messages.append({
                            "role": "tool",
                            "name": fn_name,
                            "content": f"Error: Tool '{fn_name}' is not available.",
                        })
                        continue

                    if fn_name == "ui_send":
                        fn_args = _normalize_ui_send_args(
                            fn_args,
                            seen_image_urls=seen_image_urls,
                        )
                        is_done = bool(fn_args.get("done") is True)
                        if is_done:
                            ui_done_sent = True

                        print(f"  -> [{server_name}] Calling {fn_name}({fn_args}) [{res.provider}:{res.model_used}]")
                        try:
                            mcp_result = await session.call_tool(fn_name, fn_args)
                            tool_output = _extract_mcp_text(mcp_result) or "ok"
                        except Exception as tool_err:
                            tool_output = f"Tool execution error: {tool_err}"

                        messages.append({"role": "tool", "name": fn_name, "content": tool_output})
                        if ui_done_sent:
                            break
                        continue

                    if fn_name == "web_search" and isinstance(fn_args.get("max_images"), int) and fn_args["max_images"] > 5:
                        fn_args["max_images"] = 5

                    await _emit_once(
                        status=f"Step {step + 1}: running `{fn_name}` ({server_name})...",
                        icon="Layers",
                    )

                    print(f"  -> [{server_name}] Calling {fn_name}({fn_args}) [{res.provider}:{res.model_used}]")
                    track_id = None
                    if server_name in {"music", "image-search"}:
                        track_id = uuid.uuid4().hex[:8]
                        await bridge.send({
                            "tool": {
                                "id": track_id,
                                "name": fn_name,
                                "state": "running",
                                "args": fn_args,
                            }
                        })

                    tool_state = "ok"
                    try:
                        mcp_result = await session.call_tool(fn_name, fn_args)
                        tool_output = _extract_mcp_text(mcp_result)
                        if getattr(mcp_result, "isError", False):
                            tool_state = "error"
                    except Exception as tool_err:
                        tool_output = f"Tool execution error: {tool_err}"
                        tool_state = "error"

                    if track_id:
                        await bridge.send({
                            "tool": {
                                "id": track_id,
                                "name": fn_name,
                                "state": tool_state,
                                "summary": tool_output.splitlines()[0][:120] if tool_output else tool_state,
                                "output": tool_output,
                            }
                        })

                    if server_name == "music":
                        playback_event = _music_playback_event(fn_name, fn_args, tool_output)
                        if playback_event:
                            await bridge.send(playback_event)

                    messages.append({"role": "tool", "name": fn_name, "content": tool_output})
                    if ui_done_sent:
                        break
                else:
                    if not ui_done_sent:
                        clean_reply = _clean_markdown_text(reply_text)
                        await _emit_once(text=clean_reply, done=True)
                        ui_done_sent = True
                    break

            if not ui_done_sent:
                await _emit_once(done=True)

    except Exception as turn_err:
        logger.exception("Unhandled turn error: %s", turn_err)
        if not ui_done_sent:
            try:
                await _emit_once(
                    text="An unexpected error occurred while processing your request.",
                    done=True,
                )
            except Exception:
                pass


def _has_any_provider_key() -> bool:
    return any(bool(pool.current()) for pool in ai_caller.keypools.values())


if __name__ == "__main__":
    if not _has_any_provider_key():
        raise RuntimeError(
            "No provider API keys found. Set groq_api / GROQ_API_KEY / api1..api5, "
            "gem1..gem2, tk, or nova1..nova2 in .env or environment."
        )
    asyncio.run(bridge.serve(run_agent_turn))