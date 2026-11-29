"""Resolve short follow-up requests from the active chat's recent turns."""

from __future__ import annotations

import re
from typing import Any

_FOLLOWUP_RE = re.compile(
    r"^\s*(?:please\s+)?(?:make|create|save|export|turn|convert|put|do|send)\s+"
    r"(?:(?:me|this|that|it|these|those|the above|above|same|the)\s+)*(?:a\s+)?"
    r"(?:(?:as|into)\s+)?(?:a\s+)?"
    r"(?:pdf|html|zip|file|document|notes|summary|next chapter)(?:\s+(?:file|version|document|format))?\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_WEB_FOLLOWUP_RE = re.compile(
    r"^\s*(?:please\s+)?(?:search(?:\s+(?:online|the\s+web|for\s+it|for\s+that|again|more))?|"
    r"look\s+(?:it|that|this)\s+up|research\s+(?:it|that|this)|find\s+(?:it|that|this)|"
    r"check\s+(?:it|that|this)|browse\s+(?:online|the\s+web)|tell\s+me\s+more(?:\s+about\s+(?:it|that|this))?|more\s+details?|"
    r"go\s+on|continue|keep\s+going)\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_TASK_CONTINUATION_RE = re.compile(
    r"^\s*(?:please\s+)?(?:use\s+(?:the\s+)?(?:html|live|preview|canvas)(?:\s+(?:live|preview|now))?|"
    r"make\s+(?:it|that|this)\s+(?:live|interactive)|use\s+(?:it|that|this)\s+live|"
    r"fix\s+(?:it|that|this)|try\s+again|do\s+(?:it|that)|finish\s+(?:it|that)|"
    r"continue\s+(?:it|that|this)|complete\s+(?:it|that|this))\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_FILE_FOLLOWUP_RE = re.compile(
    r"^\s*(?:please\s+)?(?:"
    r"(?:what(?:'s|\s+is)\s+(?:in|inside)\s+(?:the\s+|that\s+|this\s+)?(?:zip|md|pdf|file|doc|document|archive|folder|it|that))|"
    r"(?:(?:read|open|extract|inspect|show|summari[sz]e|explain)\s+(?:the\s+|that\s+|this\s+)?(?:zip|md|pdf|file|doc|document|archive|it|that)(?:\s+(?:inside|content|contents))?)"
    r")\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_SUBJECT_RE = re.compile(r"\b(?:about|on|for|of|regarding)\s+(.+)$", re.IGNORECASE)
_FILE_FORMAT_RE = re.compile(r"\b(pdf|html|zip|document|notes|summary|next chapter)\b", re.I)


def is_contextual_followup(text: str) -> bool:
    return bool(
        _FOLLOWUP_RE.fullmatch(text or "")
        or _WEB_FOLLOWUP_RE.fullmatch(text or "")
        or _TASK_CONTINUATION_RE.fullmatch(text or "")
        or _FILE_FOLLOWUP_RE.fullmatch(text or "")
    )


def is_web_search_followup(text: str) -> bool:
    return bool(_WEB_FOLLOWUP_RE.fullmatch(text or ""))


def _topic_from_turn(user_text: str) -> str:
    cleaned = re.sub(r"\s+", " ", user_text).strip(" .,!?:;")
    starters = (
        r"^(?:please\s+)?(?:tell me (?:more )?about|explain|describe|teach me about|what is|what are|summari[sz]e)\s+",
        r"^(?:please\s+)?(?:make|create|write|prepare|generate)\s+(?:(?:me|a|an|the)\s+)*(?:pdf|document|notes|summary|file)\s+(?:of|about|on|for)\s+",
    )
    for pattern in starters:
        updated = re.sub(pattern, "", cleaned, flags=re.I)
        if updated != cleaned:
            cleaned = updated
            break
    match = re.search(r"\b(?:about|regarding|on)\s+(.+)$", cleaned, re.I)
    if match:
        return match.group(1).strip(" .,!?:;")[:240]
    return cleaned[:240]


def resolve_contextual_followup(text: str, recent: list[dict[str, Any]]) -> dict[str, Any]:
    """Return a compact, explicit request based on recent turns in this chat only."""
    if not is_contextual_followup(text):
        return {"matched": False, "request": text, "context": {}, "status": ""}
    latest = next(
        (item for item in reversed(recent) if isinstance(item, dict) and str(item.get("user_text") or "").strip()),
        None,
    )
    if not latest:
        return {"matched": False, "request": text, "context": {}, "status": ""}
    # Follow-up chains such as "search online" -> "more details" should keep
    # pointing at the last substantive request instead of making "search online"
    # itself the next search topic.
    root = next((
        item for item in reversed(recent)
        if isinstance(item, dict)
        and str(item.get("user_text") or "").strip()
        and not is_contextual_followup(str(item.get("user_text") or ""))
    ), latest)
    root_request = str(root.get("user_text") or "").strip()
    topic = _topic_from_turn(root_request)
    answer = str(latest.get("assistant_text") or "").strip()
    fmt_match = _FILE_FORMAT_RE.search(text)
    target_format = (fmt_match.group(1).lower() if fmt_match else "").replace("document", "pdf")
    if not topic and not answer:
        return {"matched": False, "request": text, "context": {}, "status": ""}
    context = {
        "topic": topic,
        "audience_or_owner": "The user",
        "target_format": target_format,
        "source": "recent_turn",
        "previous_user_request": root_request[:1000],
        "previous_answer": answer[:5_000],
        "previous_date": str(root.get("date") or ""),
    }
    topic_label = topic or "the recent conversation"
    if _WEB_FOLLOWUP_RE.fullmatch(text or ""):
        instruction = (
            f"Search the web for current, reliable information about {topic_label}. "
            "Use the topic from the previous substantive user request; do not search for the words 'search online'."
        )
    elif _FILE_FOLLOWUP_RE.fullmatch(text or ""):
        instruction = (
            f"The user is asking about a file or archive from the previous turn ({topic_label}): {text.strip()}. "
            "Use file-tools (such as read_any_file or read_pdf) on the exact filename mentioned in the previous turn "
            "(or inspect/read the archive member if it is inside a ZIP)."
        )
    elif _TASK_CONTINUATION_RE.fullmatch(text or ""):
        instruction = (
            f"Continue the user's previous task about {topic_label} and fulfill this follow-up: {text.strip()}. "
            "Re-read the original user request; the previous assistant response may have misunderstood the task or been inaccurate. "
            "Treat it as context only, then fulfill the benign task directly instead of returning only raw code or a promise."
        )
    else:
        instruction = f"Fulfill the user's follow-up: {text.strip()} Use the recent conversation topic: {topic_label}."
    resolved = (
        f"{instruction}\n"
        f"Previous substantive user request: {context['previous_user_request']}\n"
        f"Most recent assistant response (context only; it may have missed the intent, and factual claims need evidence): {context['previous_answer']}"
    )
    return {
        "matched": True,
        "request": resolved,
        "context": context,
        "status": f"Using recent chat context: {topic_label[:90]}",
    }