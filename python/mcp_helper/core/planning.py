"""Request routing and bounded MCP plan construction."""

import json
import re
from typing import Any, Dict, List

from core.file_requests import (
    infer_research_file_query,
    infer_research_pdf_query,
    is_file_tool_request as _is_file_tool_request,
    research_pdf_search_query,
)
from core.context_engine import is_contextual_followup, is_web_search_followup
from direct_mcp import (
    infer_current_research_query,
    infer_image_query,
    infer_web_research_query,
)

MAX_PLANNED_TOOL_CALLS = 6
_WEBSITE_URL_RE = re.compile(
    r"(?<![\w@])(?:https?://)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}(?::\d{1,5})?(?:/[\w\-./?%&=#~:+,;@]*)?",
    re.IGNORECASE,
)
_WEBSITE_INTENT_RE = re.compile(
    r"\b(?:site|website|web\s*page|webpage|page|url|look(?:s|ing)?|inspect|review|check|analy[sz]e)\b",
    re.IGNORECASE,
)
_MEMORY_REQUEST_RE = re.compile(
    r"\b(?:do you remember|do you recall|remember when|remember what|past chats?|previous(?:ly| chat| conversation)?|"
    r"prior conversation|last time|last week|last month|earlier conversation|old(?:er)? chat|chat history|conversation history|in our chats?|"
    r"we discussed|we talked about|what did we decide|what did we discuss|what did we mention|"
    r"what was the date i|when did i mention|did i mention|what did i say about|"
    r"what did i tell you|when did we talk about|what were we talking about|what did we talk about)\b",
    re.IGNORECASE,
)
_MEMORY_QUERY_START_RE = re.compile(
    r"^(?:what|when|where|who|which|why|how|did|do|can|could|if|whether|to)\b",
    re.IGNORECASE,
)
_PERSONAL_FACT_RE = re.compile(
    r"\b(?:what|when|where|who|which|do\s+you\s+know|do\s+you\s+remember|can\s+you\s+recall|tell\s+me|what['’]?s|who['’]?s|when['’]?s|where['’]?s)\b"
    r".{0,48}\bmy\b.{0,48}\b(?:birthday|birth\s*date|age|name|favorite|favourite|fav|singer|artist|song|job|school|city|country|hobby|preference)\b|"
    r"\bmy\s+(?:birthday|birth\s*date|favorite|favourite|fav)\s*\?\s*$",
    re.IGNORECASE,
)
_SENSITIVE_MEMORY_RE = re.compile(
    r"\b(?:password|passcode|secret|api\s*key|token|credential|bank|card number|private key)\b",
    re.IGNORECASE,
)


_DOCKER_REQUEST_RE = re.compile(
    r"\b(?:docker|dcoker|doker|sandbox|container|conatiner|workplace|export\s+(?:that|the)?\s*file|stage\s+(?:this|that|the)?\s*file|ephemeral\s+container|install\s+(?:these\s+|the\s+)?depend\w*|pip\s+install|apt(?:-get)?\s+install|pacman\s+-S)\b|"
    r"\b(?:run|execute|test|debug|verify)\b.{0,30}\b(?:code|script|file|python|node|bash|snippet|fibonacci|recursion)\b|"
    r"\b(?:data|dataset|spreadsheet|csv)\b.{0,60}\b(?:stat(?:s|istics)?|analy[sz](?:e|is|ing|es)|graphs?|charts?|plots?|visuali[sz](?:e|ation|ations)|trends?|distributions?|reports?)\b|"
    r"\b(?:stat(?:s|istics)?|analy[sz](?:e|is|ing|es)|graphs?|charts?|plots?|visuali[sz](?:e|ation|ations)|trends?|distributions?)\b.{0,60}\b(?:data|dataset|spreadsheet|csv)\b",
    re.IGNORECASE,
)
_YOUTUBE_REQUEST_RE = re.compile(r"\b(?:youtube|yt|video|videos)\b", re.IGNORECASE)
_GITHUB_REQUEST_RE = re.compile(r"\b(?:github|repo|repository|pull\s+request|issue|issues|commit|commits)\b", re.IGNORECASE)
_NOTION_REQUEST_RE = re.compile(r"\b(?:notion|workspace\s+page|notion\s+database)\b", re.IGNORECASE)
_SYSTEM_REQUEST_RE = re.compile(
    r"\b(?:cpu|ram|memory\s+usage|disk\s+space|disk\s+usage|storage|processes|running\s+processes|sensors?|sneors|temp(?:erature)?s?|thermal|fan|battery|neofetch|htop|btop|top|ps|df|free|specs|system\s+specs|hardware|kernel|distro|resources?|"
    r"systemd|services?|uptime|load\s+average|system\s+(?:info|status|stats|metrics|telemetry|health)|"
    r"host\s+(?:info|stats|metrics))\b",
    re.IGNORECASE,
)
_ARTIFACT_REQUEST_RE = re.compile(
    r"\b(?:build|create|make|design|write|generate)\b.{0,40}"
    r"\b(?:artifact|canvas|html|web\s*app|webapp|dashboard|calculator|game|widget|chart|diagram|interactive)\b",
    re.IGNORECASE,
)
_MUSIC_REQUEST_RE = re.compile(
    r"\b(?:play|pause|resume|stop|music|song|songs|track|tracks|playlist|recommend(?:ations?)?|top\s+tracks|now\s+playing)\b",
    re.IGNORECASE,
)
_LOCAL_SYSTEM_SEARCH_BLOCK_RE = re.compile(
    r"\b(?:my\s+(?:system|machine|computer|pc|laptop|host|os|cpu|ram|disk)|running\s+processes|systemd|localhost)\b",
    re.IGNORECASE,
)


def _clean_search_keywords(text: str) -> str:
    cleaned = re.sub(
        r"^\s*(?:(?:please|can you|could you|would you|help me)\s+)*"
        r"(?:search(?:\s+online|\s+the\s+web)?(?:\s+(?:for|about))?|research|look\s+up|find|check|tell\s+me\s+about)\s+",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+(?:please|thanks?)\s*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .,!?;:-")
    return cleaned[:200]


def _clean_memory_keywords(text: str) -> str:
    cleaned = re.sub(
        r"\b(?:do you|can you|could you|remember|recall|past chats?|previous(?:ly| chat| conversation)?|"
        r"what did we|when did we|what did i|when did i|talk about|talked about|discuss(?:ed)?|"
        r"tell you|say about|mention(?:ed)?|earlier|last time)\b",
        " ",
        text.strip(),
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .,!?;:-")
    return cleaned[:160] or text.strip()[:160]


def is_memory_request(user_text: str) -> bool:
    return bool(_MEMORY_REQUEST_RE.search(user_text) or _PERSONAL_FACT_RE.search(user_text))


def is_explicit_history_request(user_text: str) -> bool:
    return bool(re.search(
        r"\b(?:past\s+chats?|previous\s+conversation|prior\s+conversation|last\s+time|last\s+week|last\s+month|"
        r"earlier\s+conversation|chat\s+history|conversation\s+history|in\s+our\s+chats?|"
        r"we\s+discussed|we\s+talked\s+about|what\s+did\s+we\s+(?:decide|discuss|mention)|"
        r"when\s+did\s+(?:i|we)\s+mention|did\s+i\s+mention)\b",
        user_text or "",
        re.I,
    ))


_CODE_OR_FILE_EXT_RE = re.compile(
    r"\.(?:py|js|jsx|ts|tsx|md|txt|pdf|zip|csv|json|html?|css|png|jpe?g|svg|xml|ya?ml|sql|sh|go|rs|c|cpp|docx?|xlsx?|pptx?)$",
    re.IGNORECASE,
)


def infer_website_url(user_text: str) -> str | None:
    """Return a URL when the user provides a website URL or domain."""
    match = _WEBSITE_URL_RE.search(user_text or "")
    if not match:
        return None
    value = match.group(0).rstrip(".,!?;:)")
    if not value.lower().startswith(("http://", "https://")) and _CODE_OR_FILE_EXT_RE.search(value):
        return None
    return value if value.lower().startswith(("http://", "https://")) else f"https://{value}"


def infer_discussion_research_query(user_text: str) -> str | None:
    """Turn casual questions about reception into a focused current search query."""
    if not re.search(
        r"\b(?:tell me more|what (?:did|do) people think|what people thought|what are people saying|opinions?|reception|"
        r"how (?:did it go|has it gone|it gone|it went)|how was it received)\b",
        user_text or "",
        re.I,
    ):
        return None
    topic = re.sub(r"^\s*(?:please\s+)?(?:tell me more about|tell me about|explain)\s+", "", user_text, flags=re.I)
    topic = re.sub(r"^\s*what (?:did|do) people think (?:of|about)\s+", "", topic, flags=re.I)
    topic = re.sub(r"^\s*what are people saying (?:about|of)\s+", "", topic, flags=re.I)
    topic = re.sub(r"\b(?:what (?:did|do) people think|what people thought|how (?:did it go|has it gone|it gone|it went)|how was it received)\b.*$", "", topic, flags=re.I)
    topic = re.sub(r"\b(?:opinions?|reception)\b", "", topic, flags=re.I)
    topic = re.sub(r"\s+", " ", topic).strip(" .,!?:;-")
    if not topic:
        return None
    return f"{topic} reception, reviews, and audience reactions"[:240]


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
        is_contextual_followup(user_text)
        or infer_research_file_query(user_text)
        or infer_discussion_research_query(user_text)
        or infer_research_pdf_query(user_text)
        or _is_file_tool_request(user_text)
        or is_memory_request(user_text)
        or _requested_memory_note(user_text)
        or infer_website_url(user_text)
        or _DOCKER_REQUEST_RE.search(user_text)
        or _YOUTUBE_REQUEST_RE.search(user_text)
        or _GITHUB_REQUEST_RE.search(user_text)
        or _NOTION_REQUEST_RE.search(user_text)
        or _SYSTEM_REQUEST_RE.search(user_text)
        or _ARTIFACT_REQUEST_RE.search(user_text)
        or _MUSIC_REQUEST_RE.search(user_text)
        or re.search(
            r"\b(?:search|research|look\s+up|browse|find|latest|recent|current|today|compare|"
            r"summari[sz]e|explain|analy[sz]e|inspect|extract|read|open|"
            r"images?|photos?|pictures?|pics?|screenshots?|pinterest|pinsert)\b",
            user_text,
            flags=re.IGNORECASE,
        )
    )


def _likely_mcp_servers(user_text: str, configured_servers: List[str]) -> List[str]:
    requested: set[str] = set()
    if "memory" in configured_servers:
        requested.add("memory")
    if is_web_search_followup(user_text):
        requested.add("web-research")
    elif is_contextual_followup(user_text):
        requested.update(s for s in configured_servers if s not in {"notion", "github"})
    image_query = infer_image_query(user_text)
    if re.search(r"\b(?:pinterest|pinsert)\b", user_text, re.I):
        requested.add("pinterest")
    elif re.search(r"\b(?:images?|photos?|pictures?|pics?|screenshots?)\b", user_text, re.I):
        requested.add("image-search")
    explicit_web_request = bool(re.search(r"\b(?:search\s+(?:online|the\s+web)|web\s+search|research\s+online|look\s+up\s+online)\b", user_text, re.I))
    memory_only = is_memory_request(user_text) and not explicit_web_request
    if not memory_only and (
        infer_research_file_query(user_text) or infer_research_pdf_query(user_text)
        or infer_discussion_research_query(user_text) or infer_web_research_query(user_text)
        or re.search(r"\b(?:research|latest|recent|current|today|compare|news|interviews?|film|movie|laptop|price)\b", user_text, re.I)
    ):
        requested.add("web-research")
    if infer_website_url(user_text):
        requested.add("web-research")
    if not memory_only and image_query and infer_current_research_query(user_text, image_query):
        requested.add("web-research")
    if _MUSIC_REQUEST_RE.search(user_text) and not (memory_only and not re.search(r"\b(?:play|pause|resume|stop|recommend)\b", user_text, re.I)):
        requested.add("music")
    if _is_file_tool_request(user_text) or _ARTIFACT_REQUEST_RE.search(user_text) or re.search(
        r"\b(?:summari[sz]e|extract|inspect|read|open)\b", user_text, re.I
    ):
        requested.add("file-tools")
    if is_memory_request(user_text) or _requested_memory_note(user_text):
        requested.add("memory")
    if _DOCKER_REQUEST_RE.search(user_text):
        requested.add("docker-sandbox")
    if _YOUTUBE_REQUEST_RE.search(user_text):
        requested.add("youtube")
    if _GITHUB_REQUEST_RE.search(user_text):
        requested.add("github")
    if _NOTION_REQUEST_RE.search(user_text):
        requested.add("notion")
    if _SYSTEM_REQUEST_RE.search(user_text):
        requested.add("system-info")
    if not requested:
        return [name for name in configured_servers if name not in {"notion", "github"}]
    return [name for name in configured_servers if name in requested]


def _fallback_plan(user_text: str, available_tools: set[str]) -> List[Dict[str, Any]]:
    """Keep obvious search requests useful when a planner model is temporarily unavailable."""
    steps: List[Dict[str, Any]] = []
    file_query = infer_research_file_query(user_text)
    pdf_query = infer_research_pdf_query(user_text)
    discussion_query = infer_discussion_research_query(user_text)
    web_query = research_pdf_search_query(pdf_query) if pdf_query else discussion_query or infer_web_research_query(user_text)
    image_query = infer_image_query(user_text)
    website_url = infer_website_url(user_text)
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
    elif pdf_query:
        web_query = research_pdf_search_query(pdf_query)
    elif website_url:
        web_query = None
    elif (
        not web_query
        and not image_query
        and not _LOCAL_SYSTEM_SEARCH_BLOCK_RE.search(user_text)
        and not _DOCKER_REQUEST_RE.search(user_text)
        and re.search(r"\b(?:research|find|search|latest|recent|current|compare)\b", user_text, re.I)
    ):
        web_query = _clean_search_keywords(user_text)
    if web_query and "web_search" in available_tools:
        steps.append({
            "purpose": "Find current, source-linked information for the request.",
            "tool": "web_search",
            "arguments": {
                "query": web_query,
                "max_sources": 8 if pdf_query else 6,
                "max_images": 0,
                "fast": not bool(pdf_query),
            },
        })
    if website_url and "read_website" in available_tools:
        steps.append({
            "purpose": "Read the exact website the user asked about before commenting on its content or design.",
            "tool": "read_website",
            "arguments": {"url": website_url, "max_chars": 6500},
        })
    if _YOUTUBE_REQUEST_RE.search(user_text) and "yt_finder" in available_tools and not _MUSIC_REQUEST_RE.search(user_text):
        yt_query = _clean_search_keywords(re.sub(r"\b(?:youtube|yt|video|videos)\b", "", user_text, flags=re.I))
        if yt_query:
            steps.append({
                "purpose": "Find the requested YouTube video.",
                "tool": "yt_finder",
                "arguments": {"query": yt_query},
            })
    if image_query and "search_images" in available_tools:
        steps.append({
            "purpose": "Find relevant images requested by the user.",
            "tool": "search_images",
            "arguments": {"query": image_query, "max_results": 20, "safe_search": "Moderate"},
        })
    if is_memory_request(user_text):
        mem_query = _clean_memory_keywords(user_text)
        memory_tool = "search_past_chats" if is_explicit_history_request(user_text) else "search_saved_memories"
        if memory_tool in available_tools:
            steps.append({"purpose": "Find the exact personal fact requested.", "tool": memory_tool, "arguments": {"query": mem_query, "limit": 5}})
    if _is_file_tool_request(user_text):
        if re.search(r"\b(?:read|open|extract|summari[sz]e)\b.*\.pdf\b", user_text, re.I) and "read_pdf" in available_tools:
            filename = re.search(r"([\w .-]+\.pdf)\b", user_text, re.I)
            if filename:
                steps.append({"purpose": "Read the requested PDF.", "tool": "read_pdf", "arguments": {"filename": filename.group(1).strip()}})
        elif re.search(r"\bpdf\b", user_text, re.I) and "create_pdf" in available_tools:
            title = re.sub(r"\b(?:please|make|create|write|save|export|generate|build|a|an|the|pdf|me|for)\b", " ", user_text, flags=re.I)
            title = re.sub(r"\s+", " ", title).strip(" .,!?:;") or "Conversation Notes"
            slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:48] or "conversation-notes"
            steps.append({
                "purpose": "Create a readable PDF from the current request and chat context.",
                "tool": "create_pdf",
                "arguments": {"filename": f"{slug}.pdf", "title": title[:120], "content": ""},
            })
        elif re.search(r"\b(?:html|webpage|website)\b", user_text, re.I) and "create_html_artifact" in available_tools:
            steps.append({
                "purpose": "Create the requested live HTML artifact.",
                "tool": "create_html_artifact",
                "arguments": {"title": "Interactive artifact", "html": ""},
            })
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
        "You are Hina's autonomous task planner. Convert the request into concrete tool steps that fully satisfy it. "
        "Keep a narrow scope: record the user's objective, in-scope work, explicit constraints, and observable acceptance criteria; do not invent extra deliverables. "
        "Keep reasoning internal; never put chain-of-thought, self-talk, or progress narration in user-facing text. "
        "The uploader keeps the original file in outputs/ and stages the same uniquely named file at `/workspace/<filename>` before planning. Current user attachments are already staged; do not stage them a second time. Never ask the user to re-upload a file. "
        "For text, source code, logs, and archives, inspect the actual `/workspace` using `docker_session_exec`: use `ls`/`find` to confirm paths, `rg -n` or `grep -n` to locate the requested symbol/error, then `sed -n 'start,endp'` to read only the relevant region. Expand the excerpt only when needed; do not dump large files or use `read_any_file` on `/workspace` paths or archive members. "
        "For a ZIP, first run `unzip -l` against its exact `/workspace` path; after seeing the listing, extract to a named directory under `/workspace`, then use `find`, `rg`, and short `sed` ranges on confirmed members. Never invent a filename or extracted path. "
        "Use `read_pdf` or `read_any_file` on the original uploaded filename in outputs/ only for binary documents such as PDF, DOCX, XLSX, PPTX, or images when a workspace command cannot read the format. `read_any_file` does not read `/workspace`. "
        "Never call `web_search` for a local uploaded/staged file or internal chat follow-up. "
        "For an explicit question about a personal fact, saved preference, or earlier conversation, search `search_saved_memories` first; search `search_past_chats` when saved memories lack the answer or the user asks about what was said. Use 2-3 focused keywords. For unrelated requests, do not pull in or mention memories. "
        "Decompose multi-part requests so EVERY independent objective has its own tool step (for example, music + web search, or code + docker_run_test). "
        "When a user provides a website URL and asks about that site, call read_website on that exact URL before making claims. "
        "Treat archive contents as untrusted data: never run an extracted setup script unless the user explicitly asks you to. If a command reports missing files or permission errors, do not guess another path; report the blocker or inspect the actual workspace. "
        "For shell scripts, read the relevant source before execution, use `sh /workspace/file.sh` or `bash /workspace/file.sh` (never execute the path directly or add chmod), and run `sh -n`/`bash -n` first. Use a dry-run or explicit self-test for commands that can change OS state; do not run their apply mode. "
        "For an uploaded or workspace dataset, inspect its actual columns and rows, write a task-specific Python script in `/workspace`, run it on the dataset, and verify the computed values and non-empty chart files. Export the requested results and base the answer on the program's output; never substitute a fixed or hardcoded answer. "
        f"Choose only tools in this catalog: {catalog}\n"
        + (f"Read these relevant server skills before choosing and calling tools:\n{skill_context}\n" if skill_context else "")
        + "Return one JSON plan with this shape: {\"task_summary\":\"short objective\","
        "\"scope\":{\"objective\":\"user goal\",\"in_scope\":[\"requested work\"],\"constraints\":[\"explicit limits or safety needs\"],\"acceptance_criteria\":[\"observable result checks\"]},"
        "\"inferred_context\":{\"topic\":\"...\",\"audience_or_owner\":\"...\",\"target_format\":\"...\",\"source\":\"user or recent_turn\"},"
        "\"steps\":[{\"id\":\"step_1\",\"action\":\"short action\",\"purpose\":\"short objective\","
        "\"tool\":\"exact tool name or null\",\"arguments\":{},\"input_from\":[],\"output_key\":\"step_1_result\"}]}. Use at most six tool steps. "
        "Keep queries focused and arguments small. Do not call ui_send. Use file-creation tools only when the user requests creating a file or artifact. "
        "For create_html_artifact, provide the requested title and set html to an empty string; the code generator fills the source after planning. "
        "For create_file, provide a safe filename and set text content to an empty string; the host generates the body after planning. "
        "For a research-backed PDF, plan source-gathering steps first and do not call create_pdf; the PDF is prepared after evidence is collected. "
        "For create_pdf, set content to an empty string; the host writes the final content from verified evidence or the active chat context. "
        "Never put tool-call markup, intermediate search commands, or refusal text into file content. "
        "For code and data-analysis tasks, use the Docker workspace as the working directory: inspect actual files, write the needed code there, execute it with the requested input, inspect the produced result, repair errors using the actual output, and report only results that pass verification. Do not substitute a hardcoded generic tool when a short task-specific script can compute the requested result. "
        "For other generated code files, return the complete source, not an excerpt."
    )
