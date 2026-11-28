"""Small intent helpers for research-backed and downloadable file requests."""

import re

from direct_mcp import infer_research_file_query as _infer_research_file_query

_FILE_VERB = r"(?:makes?|creates?|writes?|saves?|puts?|generates?|exports?)"
FILE_TOOL_REQUEST_RE = re.compile(
    r"\b(?:pdf|zip|archive|file|spreadsheet|document|html|webpage|website|slide deck|presentation|downloadable|"
    r"\w+\.(?:pdf|zip|html?|md|txt|csv|json|docx?|xlsx?|pptx?|png|jpe?g|svg|py|js|ts|tsx|xml|yaml|yml|sql))\b",
    re.I,
)
FILE_ACTION_RE = re.compile(
    r"\b(?:create|make|write|save|generate|export|read|open|extract|summari[sz]e|package|convert|build|design)\b",
    re.I,
)


def infer_research_file_query(user_text: str) -> str | None:
    found = _infer_research_file_query(user_text)
    if found:
        return found
    if not re.search(r"\b[\w-]+\.(?:md|txt)\b|\bnotes?\b|\bmarkdown\b|\btxt\b", user_text, re.I):
        return None
    if not re.search(rf"\b{_FILE_VERB}\b", user_text, re.I):
        return None
    if not re.search(r"\b(?:search|research|look\s+up|find)\b", user_text, re.I):
        return None
    topic = re.split(rf"\b(?:and\s+)?(?:then\s+)?{_FILE_VERB}\b", user_text, maxsplit=1, flags=re.I)[0]
    topic = re.sub(r"^\s*(?:please\s+)?(?:search(?:\s+online)?(?:\s+(?:for|about))?|research|look\s+up|find)\s+", "", topic, flags=re.I)
    topic = re.sub(r"\s+(?:and|then)\s*$", "", topic.strip(" ,."), flags=re.I)
    return topic.strip(" ,.") or None


def requested_ext(user_text: str) -> str:
    match = re.search(r"\.(md|txt)\b", user_text or "", re.I)
    if match:
        return "." + match.group(1).lower()
    return ".md" if re.search(r"\b(?:markdown|notes)\b", user_text or "", re.I) else ".txt"


def requested_filename(user_text: str) -> str | None:
    match = re.search(r"\b([\w-]+\.(?:md|txt))\b", user_text or "", re.I)
    return match.group(1) if match else None


def is_file_tool_request(user_text: str) -> bool:
    return bool(FILE_TOOL_REQUEST_RE.search(user_text) and FILE_ACTION_RE.search(user_text))
