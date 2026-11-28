"""Request routing and bounded MCP plan construction."""

import json
import re
from typing import Any, Dict, List

from core.file_requests import infer_research_file_query, is_file_tool_request as _is_file_tool_request
from direct_mcp import (
    infer_current_research_query,
    infer_image_query,
    infer_web_research_query,
)

MAX_PLANNED_TOOL_CALLS = 4
_MEMORY_REQUEST_RE = re.compile(
    r"\b(?:do you remember|do you recall|remember when|remember what|past chats?|previous(?:ly| chat| conversation)?|"
    r"prior conversation|last time|last week|last month|earlier conversation|old(?:er)? chat|chat history|conversation history|in our chats?|"
    r"we discussed|we talked about|what did we decide|what did we discuss|what did we mention|what date did|"
    r"what date was|what was the date i|when did i mention|did i mention|what did i say about|"
    r"what did i tell you|when did we talk about|what were we talking about|what did we talk about)\b",
    re.IGNORECASE,
)
_MEMORY_QUERY_START_RE = re.compile(
    r"^(?:what|when|where|who|which|why|how|did|do|can|could|if|whether|to)\b",
    re.IGNORECASE,
)
_SENSITIVE_MEMORY_RE = re.compile(
    r"\b(?:password|passcode|secret|api\s*key|token|credential|bank|card number|private key)\b",
    re.IGNORECASE,
)


def is_memory_request(user_text: str) -> bool:
    return bool(_MEMORY_REQUEST_RE.search(user_text))


def _requested_memory_note(user_text: str) -> str | None:
    """Extract only a clear remember command, never a question about memory."""
    match = re.match(r"^\s*(?:please\s+)?remember\s+(?:that\s+)?(.+)$", user_text, re.I | re.S)
    if not match:
        return None
    content = match.group(1).strip()
    content = re.sub(r"^this\s+for\s+(?:next time|future conversations)\s*[:, -]*", "", content, flags=re.I)
    if not content or _MEMORY_QUERY_START_RE.match(content) or _SENSITIVE_MEMORY_RE.search(content):
        return None
    return content[:1500]


def _tool_request_needs_planning(user_text: str) -> bool:
    return bool(
        infer_research_file_query(user_text)
        or _is_file_tool_request(user_text)
        or is_memory_request(user_text)
        or _requested_memory_note(user_text)
        or re.search(
            r"\b(?:search|research|look\s+up|browse|find|latest|recent|current|today|compare|"
            r"images?|photos?|pictures?|pics?|screenshots?|play|pause|resume|stop)\b",
            user_text,
            flags=re.IGNORECASE,
        )
    )


def _likely_mcp_servers(user_text: str, configured_servers: List[str]) -> List[str]:
    requested: set[str] = set()
    image_query = infer_image_query(user_text)
    if re.search(r"\b(?:images?|photos?|pictures?|pics?|screenshots?)\b", user_text, re.I):
        requested.add("image-search")
    if infer_research_file_query(user_text) or infer_web_research_query(user_text) or re.search(
        r"\b(?:research|latest|recent|current|today|compare|news|interviews?|film|movie|laptop|price)\b",
        user_text,
        re.I,
    ):
        requested.add("web-research")
    if image_query and infer_current_research_query(user_text, image_query):
        requested.add("web-research")
    if re.search(r"\b(?:play|pause|resume|stop|music|song|track)\b", user_text, re.I):
        requested.add("music")
    if _is_file_tool_request(user_text):
        requested.add("file-tools")
    if is_memory_request(user_text) or _requested_memory_note(user_text):
        requested.add("memory")
    if not requested:
        return configured_servers
    return [name for name in configured_servers if name in requested]


def _fallback_plan(user_text: str, available_tools: set[str]) -> List[Dict[str, Any]]:
    """Keep obvious search requests useful when a planner model is temporarily unavailable."""
    steps: List[Dict[str, Any]] = []
    file_query = infer_research_file_query(user_text)
    web_query = infer_web_research_query(user_text)
    image_query = infer_image_query(user_text)
    if image_query:
        current_query = infer_current_research_query(user_text, image_query)
        if current_query:
            web_query = current_query
    if image_query is None and re.search(r"\b(?:images?|photos?|pictures?|pics?)\b", user_text, re.I):
        subject = re.split(r",|\band\b|\bthen\b", user_text, maxsplit=1, flags=re.I)[0]
        subject = re.sub(r"^\s*(?:please\s+)?(?:research|find|search(?:\s+for)?|look\s+up)\s+", "", subject, flags=re.I)
        image_query = subject.strip(" .,!?:;") or None
    if file_query:
        web_query = file_query
    elif not web_query and not image_query and re.search(r"\b(?:research|find|search|latest|recent|current|compare)\b", user_text, re.I):
        web_query = user_text.strip()
    if web_query and "web_search" in available_tools:
        steps.append({
            "purpose": "Find current, source-linked information for the request.",
            "tool": "web_search",
            "arguments": {"query": web_query, "max_sources": 6, "max_images": 0, "fast": True},
        })
    if image_query and "search_images" in available_tools:
        steps.append({
            "purpose": "Find relevant images requested by the user.",
            "tool": "search_images",
            "arguments": {"query": image_query, "max_results": 20, "safe_search": "Moderate"},
        })
    if is_memory_request(user_text):
        if "search_past_chats" in available_tools:
            steps.append({"purpose": "Search the conversation history for the requested context.", "tool": "search_past_chats", "arguments": {"query": user_text, "limit": 5}})
    if _is_file_tool_request(user_text):
        # File creation arguments need content generation, so defer those requests to the planner.
        if re.search(r"\b(?:read|open|extract|summari[sz]e)\b.*\.pdf\b", user_text, re.I) and "read_pdf" in available_tools:
            filename = re.search(r"([\w .-]+\.pdf)\b", user_text, re.I)
            if filename:
                steps.append({"purpose": "Read the requested PDF.", "tool": "read_pdf", "arguments": {"filename": filename.group(1).strip()}})
    memory_text = _requested_memory_note(user_text)
    if memory_text and "save_memory_note" in available_tools:
        steps.append({"purpose": "Save the user's requested memory.", "tool": "save_memory_note", "arguments": {"content": memory_text[:1500]}})
    if any(name in available_tools for name in {"play_music", "pause_music", "stop_music"}):
        command = user_text.strip()
        normalized = re.sub(r"[.!?]+$", "", command).strip().lower()
        if "pause_music" in available_tools and re.fullmatch(r"(?:please\s+)?pause(?:\s+(?:the\s+)?music)?", normalized):
            steps.append({"purpose": "Pause the active music session.", "tool": "pause_music", "arguments": {"action": "pause"}})
        elif "pause_music" in available_tools and re.fullmatch(r"(?:please\s+)?(?:resume|continue)(?:\s+(?:the\s+)?music)?", normalized):
            steps.append({"purpose": "Resume the active music session.", "tool": "pause_music", "arguments": {"action": "resume"}})
        elif "stop_music" in available_tools and re.fullmatch(r"(?:please\s+)?stop(?:\s+(?:the\s+)?music)?", normalized):
            steps.append({"purpose": "Stop the active music session.", "tool": "stop_music", "arguments": {}})
        else:
            play_query = re.sub(
                r"^\s*(?:please\s+)?play(?:\s+music)?\s+",
                "",
                command,
                flags=re.IGNORECASE,
            ).strip()
            if "play_music" in available_tools and play_query and re.search(r"\bplay\b", command, re.I):
                steps.append({
                    "purpose": "Play the requested track.",
                    "tool": "play_music",
                    "arguments": {"query": play_query},
                })
    return steps[:MAX_PLANNED_TOOL_CALLS]


def _planner_prompt(tool_catalog: List[Dict[str, Any]], skill_context: str = "") -> str:
    catalog = json.dumps(tool_catalog, ensure_ascii=False, separators=(",", ":"))
    return (
        "You are Hina's task planner. Convert the request into the smallest set of concrete tool "
        "steps that can satisfy it. Cover every requested objective, use current search for current "
        "facts, and use image search when images are requested. Avoid duplicate or speculative calls. "
        f"Choose only tools in this catalog: {catalog}\n"
        + (f"Read these relevant server skills before choosing and calling tools:\n{skill_context}\n" if skill_context else "")
        + "Return JSON only in this shape: {\"steps\":[{\"purpose\":\"short objective\","
        "\"tool\":\"exact tool name\",\"arguments\":{}}]}. Use at most four steps. "
        "Keep queries focused and arguments small. Do not call ui_send. Use file tools only when the user requests a file or artifact."
    )
