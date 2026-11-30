import re
from typing import Any, Dict, Optional, Tuple

DIRECT_MCP_MODES = {
    "web-research": "search",
    "music": "music",
    "image-search": "images",
    "youtube": "youtube",
}
_DIRECT_MENTION_RE = re.compile(r"^\s*@([A-Za-z0-9][A-Za-z0-9_.-]*)(?:\s+(.*))?\s*$", re.DOTALL)
_IMAGE_NOUN_RE = re.compile(r"\b(?:images?|pics?|pictures?|photos?|photographs?)\b", re.IGNORECASE)
_IMAGE_SEARCH_SHAPE_RE = re.compile(
    r"\b(?:images?|pics?|pictures?|photos?|photographs?)\s+(?:of|for)\b|"
    r"\b(?:pics?|photos?|pictures?|photographs?)\s*[?!.,]*$",
    re.IGNORECASE,
)
_IMAGE_INTENT_PREFIX_RE = re.compile(
    r"^\s*(?:(?:could you|can you)\s+)?(?:please\s+)?"
    r"(?:show|find|get|search(?:\s+for)?|look(?:\s+for|\s+up)?|display|send)\s+(?:me\s+)?",
    re.IGNORECASE,
)
_IMAGE_FOLLOWUP_RE = re.compile(
    r"\s+(?:and|also|plus)\s+"
    r"(?:tell me|explain|what|who|how|where|when|why|is|are|does|do)\b.*$",
    re.IGNORECASE,
)
_IMAGE_NOUN_PHRASE_RE = re.compile(
    r"\b(?:images?|pics?|pictures?|photos?|photographs?)\s+(?:of|for)\b",
    re.IGNORECASE,
)
_IMAGE_CLEANUP_RE = re.compile(r"\b(?:images?|pics?|pictures?|photos?|photographs?|please|some|the|a|an|me)\b", re.IGNORECASE)
_IMAGE_COUNT_RE = re.compile(r"\b([\d,]+)\s+(?:images?|pics?|pictures?|photos?|photographs?)\b", re.IGNORECASE)
_IMAGE_EXPLANATION_RE = re.compile(r"^(?:how|why|what|when|where|who|whether)\b", re.IGNORECASE)
_CURRENT_FOLLOWUP_RE = re.compile(
    r"\b(?:and|also|plus|tell me|what|who|how|where|when|why|is|are|does|do|doing)\b.*"
    r"\b(?:now|nowadays|nowdays|today|currently|recent(?:ly)?|latest|these days|up to)\b",
    re.IGNORECASE,
)
_FILE_OUTPUT_RE = re.compile(
    r"(?:\b(?:and|then|also)\s+)?\b(?:make|create|write|save|export|download|give(?:\s+me)?|provide)\b"
    r".{0,36}\b(?:\.txt|txt|text\s+file|text\s+document)(?:\s+(?:file|format|document))?\b[^\w]*$",
    re.IGNORECASE,
)
_RESEARCH_INTENT_RE = re.compile(
    r"\b(?:find|search|research|look\s+up|compare|best|top|latest|review|reviews|recommend)\b",
    re.IGNORECASE,
)
_WEB_REQUEST_PREFIX_RE = re.compile(
    r"^\s*(?:(?:could you|can you|would you|please)\s+)*(?:find|search(?:\s+for)?|research|look\s+up|browse(?:\s+for)?|compare|check)\s+",
    re.IGNORECASE,
)
_RECENT_WEB_QUERY_RE = re.compile(
    r"\b(?:latest|recent|current|today(?:'s)?|newest|up[ -]to[ -]date)\b",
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


def infer_image_count(text: str, default: Optional[int] = 20) -> Optional[int]:
    """Read an explicitly requested image count, including comma-separated thousands."""
    match = _IMAGE_COUNT_RE.search(text or "")
    if not match:
        return default
    try:
        return max(1, int(match.group(1).replace(",", "")))
    except (ValueError, OverflowError):
        return default


def infer_image_query(user_text: str) -> Optional[str]:
    """Extract the subject from a natural-language image request, if present."""
    if not _IMAGE_NOUN_RE.search(user_text):
        return None
    intent_prefix = _IMAGE_INTENT_PREFIX_RE.match(user_text)
    if intent_prefix and _IMAGE_EXPLANATION_RE.match(user_text[intent_prefix.end():].lstrip()):
        return None
    if not intent_prefix and not _IMAGE_SEARCH_SHAPE_RE.search(user_text):
        return None

    query = _IMAGE_COUNT_RE.sub(" ", user_text, count=1)
    query = _IMAGE_INTENT_PREFIX_RE.sub("", query, count=1)
    query = _IMAGE_FOLLOWUP_RE.sub("", query, count=1)
    query = _IMAGE_NOUN_PHRASE_RE.sub(" ", query)
    query = _IMAGE_CLEANUP_RE.sub(" ", query)
    query = re.sub(r"\s+", " ", query).strip(" \t\r\n.,!?-")
    return query or None


def infer_current_research_query(user_text: str, image_query: str) -> Optional[str]:
    """Turn an image request with a current-status follow-up into a web query."""
    if not image_query or not _CURRENT_FOLLOWUP_RE.search(user_text):
        return None
    return f"{image_query} latest news, recent projects, and current activities"


def infer_research_file_query(user_text: str) -> Optional[str]:
    """Extract a web research query when the user asks for a text-file deliverable."""
    match = _FILE_OUTPUT_RE.search(user_text)
    if not match or not _RESEARCH_INTENT_RE.search(user_text):
        return None

    query = user_text[:match.start()].strip(" \t\r\n,;:-")
    query = re.sub(r"^\s*@web-research\s*", "", query, flags=re.IGNORECASE)
    query = re.sub(r"^(?:(?:please|can you|could you|help me)\s+)+", "", query, flags=re.IGNORECASE)
    query = re.sub(
        r"^(?:find|search(?:\s+for)?|research|look\s+up|compare|list|recommend)\s+",
        "",
        query,
        flags=re.IGNORECASE,
    )
    query = re.sub(r"^(?:the\s+web\s+for|online\s+for)\s+", "", query, flags=re.IGNORECASE)
    query = re.sub(r"\s+", " ", query).strip(" \t\r\n,;:-")
    return query or None


def infer_web_research_query(user_text: str) -> Optional[str]:
    """Extract a clear natural-language web search request for direct execution."""
    if infer_image_query(user_text) or _FILE_OUTPUT_RE.search(user_text):
        return None

    prefix = _WEB_REQUEST_PREFIX_RE.match(user_text)
    recent = _RECENT_WEB_QUERY_RE.search(user_text)
    if not prefix and not recent:
        return None

    query = user_text[prefix.end():] if prefix else user_text
    query = re.sub(
        r"^\s*(?:(?:what(?:'s|\s+is|\s+are)|tell me(?:\s+about)?|show me|give me|explain)\s+)+",
        "",
        query,
        flags=re.IGNORECASE,
    )
    query = re.sub(r"^(?:the|a|an|some)\s+", "", query, flags=re.IGNORECASE)
    query = re.sub(r"\s+as\s+(?:a\s+)?(?:summary|report|answer)\s*$", "", query, flags=re.IGNORECASE)
    query = re.sub(r"\s+please\s*$", "", query, flags=re.IGNORECASE)
    query = re.sub(r"\s+", " ", query).strip(" \t\r\n,;:-.!?")
    return query or None


def resolve_direct_mcp_call(
    server_name: str,
    query: str,
) -> Optional[Tuple[str, Dict[str, Any]]]:
    if server_name == "web-research" and DIRECT_MCP_MODES[server_name] == "search":
        return "web_search", {"query": query, "max_sources": 6, "max_images": 4}

    if server_name == "image-search" and DIRECT_MCP_MODES[server_name] == "images":
        max_results = infer_image_count(query, default=20) or 20
        cleaned_query = infer_image_query(query) or _IMAGE_COUNT_RE.sub(" ", query, count=1).strip()
        page_url = re.search(r"https?://[^\s<>]+", query.strip(), re.IGNORECASE)
        if page_url:
            return "scrape_images_from_url", {"url": page_url.group(0).rstrip(".,);]"), "max_results": max_results}
        return "search_images", {"query": cleaned_query or query, "max_results": max_results, "safe_search": "Moderate"}

    if server_name == "youtube" and DIRECT_MCP_MODES[server_name] == "youtube":
        return "yt_finder", {"query": query}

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
