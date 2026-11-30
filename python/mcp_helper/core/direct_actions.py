"""Focused Hina workflow handlers with injectable runtime dependencies."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

from .image_support import image_search_timeout_seconds

async def _call_mcp_tool_direct(server_name: str, tool_name: str, fn_args: Dict[str, Any], *, dependencies: Mapping[str, Any]) -> Tuple[bool, str]:
    """Run one known MCP tool without asking the language model to select it."""
    AsyncExitStack = dependencies['AsyncExitStack']
    TOOL_TIMEOUT_SECONDS = dependencies['TOOL_TIMEOUT_SECONDS']
    _connect_mcp_server = dependencies['_connect_mcp_server']
    _extract_mcp_text = dependencies['_extract_mcp_text']
    asyncio = dependencies['asyncio']
    load_mcp_servers = dependencies['load_mcp_servers']
    params = load_mcp_servers().get(server_name)
    if params is None:
        raise RuntimeError(f"{server_name} is not enabled or configured.")

    async with AsyncExitStack() as stack:
        _, server_stack, session, listed = await _connect_mcp_server(server_name, params)
        stack.push_async_exit(server_stack.__aexit__)
        if not any(tool.name == tool_name for tool in listed.tools):
            raise RuntimeError(f"Tool '{tool_name}' is not available on {server_name}.")
        result = await asyncio.wait_for(
            session.call_tool(tool_name, fn_args),
            timeout=(image_search_timeout_seconds(fn_args.get("max_results", 20), TOOL_TIMEOUT_SECONDS.get(tool_name, 45))
                     if tool_name == "search_images" else TOOL_TIMEOUT_SECONDS.get(tool_name, 45)),
        )
        return not getattr(result, "isError", False), _extract_mcp_text(result)


async def _run_direct_mcp_turn(server_name: str, query: str, server_entries: Dict[str, Any], *, dependencies: Mapping[str, Any]) -> None:
    AsyncExitStack = dependencies['AsyncExitStack']
    DIRECT_MCP_MODES = dependencies['DIRECT_MCP_MODES']
    TOOL_TIMEOUT_SECONDS = dependencies['TOOL_TIMEOUT_SECONDS']
    _TURN_CONTEXT_DETAILS = dependencies['_TURN_CONTEXT_DETAILS']
    _compact_tool_observation = dependencies['_compact_tool_observation']
    _connect_mcp_server = dependencies['_connect_mcp_server']
    _extract_mcp_text = dependencies['_extract_mcp_text']
    _music_playback_event = dependencies['_music_playback_event']
    _music_tracks = dependencies['_music_tracks']
    _music_wire_event = dependencies['_music_wire_event']
    _normalize_images = dependencies['_normalize_images']
    _normalize_links = dependencies['_normalize_links']
    _synthesize_and_emit = dependencies['_synthesize_and_emit']
    asyncio = dependencies['asyncio']
    bridge = dependencies['bridge']
    json = dependencies['json']
    load_mcp_servers = dependencies['load_mcp_servers']
    logger = dependencies['logger']
    resolve_direct_mcp_call = dependencies['resolve_direct_mcp_call']
    uuid = dependencies['uuid']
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
    if tool_name == "web_search":
        fn_args["max_sources"] = 6
        fn_args["max_images"] = 0
        fn_args["fast"] = True
    params = load_mcp_servers().get(server_name)
    if params is None:
        await bridge.emit(error=f"{display_name} is not enabled or configured.", done=True)
        return

    if server_name == "image-search":
        progress, progress_icon = f"Searching images for {query}…", "ImageIcon"
    elif server_name == "web-research":
        progress, progress_icon = f"Researching {query}…", "Globe"
    elif server_name == "music":
        progress, progress_icon = f"Finding music for {query}…", "Music2"
    else:
        progress, progress_icon = f"Running {display_name}…", "Server"
    await bridge.emit(status=progress, icon=progress_icon)
    call_id = uuid.uuid4().hex[:8]
    track_in_host = server_name in {"music", "image-search"}
    if track_in_host:
        await bridge.send({"tool": {"id": call_id, "name": tool_name, "state": "running", "args": fn_args}})

    try:
        async with AsyncExitStack() as stack:
            _, server_stack, session, listed = await _connect_mcp_server(server_name, params)
            stack.push_async_exit(server_stack.__aexit__)
            if not any(tool.name == tool_name for tool in listed.tools):
                raise RuntimeError(f"Tool '{tool_name}' is not available on {display_name}.")
            result = await asyncio.wait_for(
                session.call_tool(tool_name, fn_args),
                timeout=(image_search_timeout_seconds(fn_args.get("max_results", 20), TOOL_TIMEOUT_SECONDS.get(tool_name, 45))
                         if tool_name == "search_images" else TOOL_TIMEOUT_SECONDS.get(tool_name, 45)),
            )
            tool_output = _extract_mcp_text(result)

        card_observation = _compact_tool_observation(
            tool_name,
            tool_output,
            f"Run {display_name}.",
            ok=not getattr(result, "isError", False),
        )
        tool_summary = str(
            card_observation.get("error")
            or card_observation.get("tool_summary")
            or card_observation.get("summary")
            or ("Completed" if not getattr(result, "isError", False) else "Tool failed")
        ).splitlines()[0][:120]
        if tool_name == "play_music":
            tracks = _music_tracks(tool_output)
            if tracks:
                tool_summary = f"Found {tracks[0]['title']} · {len(tracks) - 1} related tracks cached"

        if track_in_host:
            state = "error" if getattr(result, "isError", False) else "ok"
            await bridge.send({
                "tool": {
                    "id": call_id,
                    "name": tool_name,
                    "state": state,
                    "summary": tool_summary,
                }
            })

        if getattr(result, "isError", False):
            failure = card_observation.get("error") or card_observation.get("summary")
            await bridge.emit(error=str(failure or f"{display_name} returned an error."), done=True)
            return

        if server_name == "music":
            playback_event = _music_playback_event(tool_name, fn_args, tool_output)
            if playback_event:
                await bridge.send(_music_wire_event(playback_event))
            tracks = _music_tracks(tool_output) if tool_name == "play_music" else []
            if tracks:
                await bridge.emit(text=f"Loading **{tracks[0]['title']}** in the browser player.", done=True)
            elif tool_name == "play_music" and playback_event:
                await bridge.emit(
                    text=f"Loading **{playback_event.get('title') or 'your requested track'}** in the browser player.",
                    done=True,
                )
            elif tool_name == "pause_music" and tool_output.startswith("Playback action 'pause'"):
                await bridge.emit(text="Music playback is paused.", done=True)
            elif tool_name == "pause_music" and tool_output.startswith("Playback action 'resume'"):
                await bridge.emit(text="Music playback resumed.", done=True)
            elif tool_name == "stop_music" and tool_output == "Music stopped.":
                await bridge.emit(text="Music playback stopped.", done=True)
            else:
                await bridge.emit(text=tool_output or "Music command completed.", done=True)
            return

        if server_name in {"web-research", "image-search"}:
            observation = _compact_tool_observation(
                tool_name,
                tool_output,
                f"Complete the requested {display_name.lower()} action.",
                ok=not getattr(result, "isError", False),
            )
            await bridge.emit(status="Reviewing the results and preparing your answer…", icon="Check")
            await _synthesize_and_emit(query, [observation], context=_TURN_CONTEXT_DETAILS.get())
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
            summary = parsed_output.get("summary")
            links = _normalize_links(parsed_output.get("links"))
            images = _normalize_images(parsed_output.get("images"))
            if isinstance(summary, str) and summary.strip():
                response_text = summary.strip()
            elif links:
                response_text = f"I found {len(links)} sources for **{query}**, but the search did not return a summary."
            elif images:
                response_text = f"The search returned {len(images)} image results for **{query}**."
            else:
                await bridge.emit(
                    error=f"The search ran but returned no summary, sources, or images for '{query}'. Try a more specific search.",
                    done=True,
                )
                return
            await bridge.emit(
                text=response_text,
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
        if isinstance(error, asyncio.TimeoutError):
            failure_message = f"{display_name} timed out before returning a result. Try again or check its service."
        elif isinstance(error, (ConnectionError, FileNotFoundError)) or "connection refused" in str(error).lower():
            failure_message = f"I couldn't connect to the {display_name} MCP server. Check that it is enabled and can start."
        else:
            detail = (str(error) or type(error).__name__).splitlines()[0][:180]
            failure_message = f"{display_name} failed: {detail}"
        if track_in_host:
            await bridge.send({
                "tool": {
                    "id": call_id,
                    "name": tool_name,
                    "state": "error",
                    "summary": failure_message.splitlines()[0][:120],
                }
            })
        await bridge.emit(error=failure_message, done=True)


async def _run_research_file_turn(query: str, user_text: str = "", *, dependencies: Mapping[str, Any]) -> None:
    """Research, synthesize the evidence, then save the synthesized answer."""
    _compact_tool_observation = dependencies['_compact_tool_observation']
    _run_tracked_direct_tool = dependencies['_run_tracked_direct_tool']
    _synthesize_and_emit = dependencies['_synthesize_and_emit']
    _TURN_CONTEXT_DETAILS = dependencies['_TURN_CONTEXT_DETAILS']
    _requested_ext = dependencies['_requested_ext']
    _requested_filename = dependencies['_requested_filename']
    bridge = dependencies['bridge']
    has_sufficient_web_evidence = dependencies['has_sufficient_web_evidence']
    await bridge.emit(status=f"Researching {query} and preparing a text file…", icon="Globe")
    web_ok, web_output = await _run_tracked_direct_tool(
        "web-research",
        "web_search",
        {"query": query, "max_sources": 6, "max_images": 0, "fast": True},
    )
    observation = _compact_tool_observation(
        "web_search",
        web_output,
        "Find source-backed current information for the requested text file.",
        ok=web_ok,
    )
    observations = [observation]
    if observation.get("ok") and observation.get("links") and not has_sufficient_web_evidence(observation):
        source = observation["links"][0]
        page_ok, page_output = await _run_tracked_direct_tool(
            "web-research",
            "read_website",
            {"url": source["url"], "max_chars": 5000},
        )
        observations.append(_compact_tool_observation(
            "read_website",
            page_output,
            "Read the leading search result because search returned links without enough detail.",
            ok=page_ok,
        ))
    await bridge.emit(status="Reviewing the results and preparing your answer…", icon="Check")
    await _synthesize_and_emit(
        f"Research {query}, summarize the findings with sources, and save the answer as a text file.",
        observations,
        file_query=query,
        file_ext=_requested_ext(user_text),
        file_stem=(_requested_filename(user_text) or "").rsplit(".", 1)[0] or None,
        context=_TURN_CONTEXT_DETAILS.get(),
    )


async def _run_tracked_direct_tool(server_name: str, tool_name: str, fn_args: Dict[str, Any], *, dependencies: Mapping[str, Any]) -> Tuple[bool, str]:
    SELF_TRACKING_TOOLS = dependencies['SELF_TRACKING_TOOLS']
    _compact_tool_observation = dependencies['_compact_tool_observation']
    _call_mcp_tool_direct = dependencies['_call_mcp_tool_direct']
    bridge = dependencies['bridge']
    uuid = dependencies['uuid']
    call_id = uuid.uuid4().hex[:8]
    self_tracking = tool_name in SELF_TRACKING_TOOLS and server_name == "web-research"
    if not self_tracking:
        await bridge.emit(tool={"id": call_id, "name": tool_name, "state": "running", "args": fn_args})
    try:
        ok, output = await _call_mcp_tool_direct(server_name, tool_name, fn_args)
    except Exception as error:
        ok, output = False, str(error)
    observation = _compact_tool_observation(tool_name, output, f"Run {tool_name}.", ok=ok)
    error_text = observation.get("error")
    if error_text:
        ok = False
    summary = str(error_text or observation.get("tool_summary") or observation.get("summary") or ("Completed" if ok else "Tool failed"))
    summary = summary.splitlines()[0][:120]
    if not self_tracking:
        await bridge.emit(tool={
            "id": call_id,
            "name": tool_name,
            "state": "ok" if ok else "error",
            "summary": summary,
        })
    return ok, output

