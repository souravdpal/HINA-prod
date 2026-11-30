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
    r"fix\s+(?:it|that|this)|try\s+again|r?etry(?:\s+(?:it|that|this|properly|again))?|redo(?:\s+(?:it|that|this))?|"
    r"run\s+(?:it|that|this)\s+again|do\s+(?:it|that)|finish\s+(?:it|that)|"
    r"continue\s+(?:it|that|this)|complete\s+(?:it|that|this)|"
    r"yes(?:,?\s*(?:please|do\s+it|go\s+ahead|summarize|read\s+it))?|go\s+ahead|do\s+it)\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_CONVERSATIONAL_REFERENCE_RE = re.compile(
    r"^\s*(?:and\s+)?(?:what|when|where|why|how|who|will|would|could|did|does|is|are|was|were|do|can|tell\s+me)\b"
    r".{0,140}\b(?:he|she|they|it|him|her|them|his|hers|their|its|this|that|those|there|then|again|back|same)\b.*$",
    re.IGNORECASE,
)
_CORRECTION_FOLLOWUP_RE = re.compile(
    r"^\s*(?:no[, ]+)?(?:i\s+mean|i\s+meant|i\s+was\s+referring\s+to|i\s+meant\s+to\s+say)\s+.{1,100}$",
    re.IGNORECASE,
)
_WORKSPACE_FOLLOWUP_RE = re.compile(
    r"^\s*(?:yes[,\s]+)?(?:please\s+)?(?:test|debug|patch|fix|run|execute|check|verify|inspect|read|open|list|show|explain|review)\b"
    r".{0,120}\b(?:that|this|the)\s+(?:file|script|code|workspace|workplace|output|error|command)\b.*$",
    re.IGNORECASE,
)
_FILE_FOLLOWUP_RE = re.compile(
    r"^\s*(?:please\s+)?(?:"
    r"(?:what(?:'s|\s+is)\s+(?:in|inside)\s+(?:the\s+|that\s+|this\s+)?(?:zip|md|pdf|file|doc|document|archive|folder|it|that))|"
    r"(?:(?:read|open|extract|inspect|show|summari[sz]e|explain|analy[sz]e|review|list)\s+(?:the\s+|that\s+|this\s+)?(?:zip|md|pdf|file|doc|document|archive|checklist|main\s+sections|unchecked\s+items|it|that|this)(?:\s+(?:inside|content|contents))?)"
    r")\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_FILENAME_RE = re.compile(
    r"\b[\w.-]+\.(?:txt|md|pdf|zip|docx?|xlsx?|pptx?|csv|json|py|js|ts|tsx|jsx|html?|css|ya?ml|sql|sh)\b",
    re.IGNORECASE,
)
_SUBJECT_RE = re.compile(r"\b(?:about|on|for|of|regarding)\s+(.+)$", re.IGNORECASE)
_FILE_FORMAT_RE = re.compile(r"\b(pdf|html|zip|document|notes|summary|next chapter)\b", re.I)


def is_contextual_followup(text: str) -> bool:
    return bool(
        _FOLLOWUP_RE.fullmatch(text or "")
        or _WEB_FOLLOWUP_RE.fullmatch(text or "")
        or _TASK_CONTINUATION_RE.fullmatch(text or "")
        or _CONVERSATIONAL_REFERENCE_RE.fullmatch(text or "")
        or _CORRECTION_FOLLOWUP_RE.fullmatch(text or "")
        or _FILE_FOLLOWUP_RE.fullmatch(text or "")
        or _WORKSPACE_FOLLOWUP_RE.fullmatch(text or "")
    )


def is_web_search_followup(text: str) -> bool:
    return bool(_WEB_FOLLOWUP_RE.fullmatch(text or ""))


def is_workspace_followup(text: str) -> bool:
    """Recognize a short follow-up that explicitly continues a workspace action."""
    return bool(_WORKSPACE_FOLLOWUP_RE.fullmatch(text or ""))


def is_retry_followup(text: str) -> bool:
    return bool(
        _TASK_CONTINUATION_RE.fullmatch(text or "")
        and re.search(r"\b(?:r?etry|redo|again)\b", text or "", re.I)
    )


def _topic_from_turn(user_text: str) -> str:
    cleaned = re.sub(r"\s+", " ", user_text).strip(" .,!?:;")
    starters = (
        r"^(?:please\s+)?(?:tell me (?:more )?about|explain|describe|teach me about|what happened to|what happen to|what became of|who is|who was|who are|who were|what is|what are|what was|what were|summari[sz]e)\s+",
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
    root = next((
        item for item in reversed(recent)
        if isinstance(item, dict)
        and str(item.get("user_text") or "").strip()
        and not is_contextual_followup(str(item.get("user_text") or ""))
    ), latest)
    root_request = str(root.get("user_text") or "").strip()
    topic = _topic_from_turn(root_request)
    answer = str(latest.get("assistant_text") or "").strip()
    is_retry = is_retry_followup(text)
    workspace_followup = is_workspace_followup(text)
    correction_followup = bool(_CORRECTION_FOLLOWUP_RE.fullmatch(text or ""))
    reference_followup = bool(_CONVERSATIONAL_REFERENCE_RE.fullmatch(text or ""))
    correction_target = next((
        str(item.get("user_text") or "").strip()
        for item in reversed(recent)
        if isinstance(item, dict)
        and str(item.get("user_text") or "").strip()
        and is_contextual_followup(str(item.get("user_text") or ""))
    ), "")
    source_text = f"{root_request}\n{answer}"
    if is_retry or workspace_followup or correction_followup or reference_followup:
        # A prior assistant may have listed a file in the immediately preceding
        # workspace turn, while the latest reply only says that a retry is needed.
        source_text = "\n".join(
            f"{item.get('user_text', '')}\n{item.get('assistant_text', '')}"
            for item in reversed(recent[-5:]) if isinstance(item, dict)
        )
    referenced_files = list(dict.fromkeys(_FILENAME_RE.findall(source_text)))[:6]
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
        "referenced_files": referenced_files,
    }
    topic_label = topic or "the recent conversation"
    files_note = f" Referenced files from recent turn: {', '.join(referenced_files)}." if referenced_files else ""
    if workspace_followup:
        # Keep the user's current instruction as the request. The prior task and
        # verified workspace evidence travel as structured context, not prose
        # that can accidentally become a web query or a new user instruction.
        instruction = text.strip()
    elif _WEB_FOLLOWUP_RE.fullmatch(text or ""):
        instruction = (
            f"Search the web for current, reliable information about {topic_label}. "
            "Use the topic from the previous substantive user request; do not search for the words 'search online'."
        )
    elif correction_followup:
        correction = re.sub(r"^\s*(?:no[, ]+)?(?:i\s+mean|i\s+meant|i\s+was\s+referring\s+to|i\s+meant\s+to\s+say)\s+", "", text, flags=re.I).strip()
        instruction = (
            f"Answer the user's preceding follow-up {correction_target or root_request!r}, interpreting its reference as {correction!r}. "
            f"Continue the original topic ({topic_label}) and use the earlier exchange to determine what they are asking. "
            "Do not ask for clarification when this resolves the reference."
        )
    elif is_retry:
        instruction = (
            f"Retry the previous task about {topic_label}. The user explicitly asked to try again: {text.strip()}.{files_note} "
            "Continue from Hina's persistent host workspace. First inspect the actual files and the last failed command; then repair only the failed part and rerun the relevant check. "
            "Treat previous assistant claims as unverified. Do not search memories or use read_any_file for workspace files."
        )
    elif _FILE_FOLLOWUP_RE.fullmatch(text or ""):
        instruction = (
            f"Fulfill the user's request about the file or topic from the previous turn ({topic_label}): {text.strip()}.{files_note} "
            "Inspect the actual workspace with the workspace command tool when the referenced file is there; use a document reader only for the original uploaded binary document. Do not ask the user to re-upload a file or search the web for it."
        )
    elif _TASK_CONTINUATION_RE.fullmatch(text or ""):
        instruction = (
            f"Continue the user's previous task about {topic_label} and fulfill this follow-up: {text.strip()}.{files_note} "
            "If a file was referenced or staged, inspect it through the actual workspace tools before answering. Treat the earlier answer as unverified."
        )
    elif reference_followup:
        instruction = (
            f"Answer this follow-up about the active topic ({topic_label}): {text.strip()}. Resolve pronouns such as he, she, it, or they "
            "from the most recent user-named subject and conversation context. Treat the previous assistant answer as context only; verify new factual claims. "
            "Do not ask who the user means when one likely subject is clear."
        )
    else:
        instruction = f"Fulfill the user's follow-up: {text.strip()} Use the recent conversation topic: {topic_label}.{files_note}"
    resolved = instruction if workspace_followup else (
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
