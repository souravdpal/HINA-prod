import re
from typing import Any, Dict, Optional, Tuple

DIRECT_MCP_MODES = {
    "web-research": "search",
    "music": "music",
    "image-search": "images",
}
_DIRECT_MENTION_RE = re.compile(r"^\s*@([A-Za-z0-9][A-Za-z0-9_.-]*)(?:\s+(.*))?\s*$", re.DOTALL)
_IMAGE_INTENT_PREFIX_RE = re.compile(
    r"^\s*(?:(?:could you|can you)\s+)?(?:please\s+)?"
    r"(?:show|find|get|search(?:\s+for)?|look\s+for)\s+(?:me\s+)?",
    re.IGNORECASE,
)
_IMAGE_TYPE_PREFIX_RE = re.compile(
    r"^\s*(?:(?:some|a|an|the)\s+)?(?:images?|pics?|pictures?|photos?|photographs?)\b"
    r"(?:\s+(?:of|for)\s+|\s+)?",
    re.IGNORECASE,
)
_IMAGE_TYPE_SUFFIX_RE = re.compile(
    r"\s+(?:images?|pics?|pictures?|photos?|photographs?)\s*$",
    re.IGNORECASE,
)


def parse_direct_mcp_mention(
    text: str,
    server_entries: Dict[str, Any],
) -> Optional[Tuple[str, str]]:
    match = _DIRECT_MENTION_RE.fullmatch(text)
    if not match:
        return None

    requested_name = match.group(1).lower()
    server_name = next((name for name in server_entries if name.lower() == requested_name), None)
    return (server_name, (match.group(2) or "").strip()) if server_name else None


def infer_image_query(user_text: str) -> Optional[str]:
    """Recover a missing image-search query from a clear image-search request."""
    query = _IMAGE_INTENT_PREFIX_RE.sub("", user_text, count=1)
    query = _IMAGE_TYPE_PREFIX_RE.sub("", query, count=1)
    query = _IMAGE_TYPE_SUFFIX_RE.sub("", query, count=1)
    query = query.strip(" \t\r\n.,!?")
    return query or None


def resolve_direct_mcp_call(
    server_name: str,
    query: str,
) -> Optional[Tuple[str, Dict[str, Any]]]:
    if server_name == "web-research" and DIRECT_MCP_MODES[server_name] == "search":
        return "web_search", {"query": query, "max_sources": 6, "max_images": 4}

    if server_name == "image-search" and DIRECT_MCP_MODES[server_name] == "images":
        return "search_images", {"query": query, "max_results": 12, "safe_search": "Moderate"}

    if server_name == "music" and DIRECT_MCP_MODES[server_name] == "music":
        command = query.strip()
        normalized = re.sub(r"[.!?]+$", "", command).strip().lower()
        if re.fullmatch(r"(?:please\s+)?pause(?:\s+(?:the\s+)?music)?", normalized):
            return "pause_music", {"action": "pause"}
        if re.fullmatch(r"(?:please\s+)?(?:resume|continue)(?:\s+(?:the\s+)?music)?", normalized):
            return "pause_music", {"action": "resume"}
        if re.fullmatch(r"(?:please\s+)?stop(?:\s+(?:the\s+)?music)?", normalized):
            return "stop_music", {}

        play_query = re.sub(
            r"^(?:please\s+)?(?:play(?:\s+music)?|listen(?:\s+to(?:\s+music)?)?)\s+",
            "",
            command,
            flags=re.IGNORECASE,
        ).strip()
        if play_query:
            return "play_music", {"query": play_query}

    return None
