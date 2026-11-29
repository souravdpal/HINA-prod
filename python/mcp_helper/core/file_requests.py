"""Small intent helpers for research-backed and downloadable file requests."""

import re

from direct_mcp import infer_research_file_query as _infer_research_file_query

_FILE_VERB = r"(?:makes?|creates?|writes?|saves?|puts?|generates?|exports?)"
FILE_TOOL_REQUEST_RE = re.compile(
    r"\b(?:pdf|zip|archive|file|spreadsheet|document|markdown|notes?|exam|quiz|worksheet|study\s+guide|html|webpage|website|slide deck|presentation|downloadable|"
    r"\w+\.(?:pdf|zip|html?|md|txt|csv|json|docx?|xlsx?|pptx?|png|jpe?g|svg|py|js|jsx|ts|tsx|css|sh|bash|zsh|go|rs|c|cpp|h|java|rb|php|xml|yaml|yml|toml|ini|sql|log))\b",
    re.I,
)
FILE_ACTION_RE = re.compile(
    r"\b(?:create|make|write|save|generate|export|read|open|extract|summari[sz]e|package|convert|build|design|inspect|debug|fix|review|analy[sz]e|check|work)\b",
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


def infer_research_pdf_query(user_text: str) -> str | None:
    """Detect a current/research-backed PDF request and extract its subject."""
    if not re.search(r"\bpdf\b", user_text, re.I) or not re.search(
        r"\b(?:create|make|write|save|generate|export|build)\b", user_text, re.I
    ):
        return None
    if not re.search(r"\b(?:find|search|research|latest|recent|new|newest|upcoming|current|20\d{2})\b", user_text, re.I):
        return None
    subject = re.sub(r"^\s*(?:(?:please|can you|could you|help me)\s+)*", "", user_text, flags=re.I)
    subject = re.sub(
        r"\b(?:create|make|write|save|generate|export|build)\s+(?:(?:me|a|an|the)\s+)*(?:pdf|\.pdf)\s*(?:of|about|on|for)?\s*",
        "",
        subject,
        flags=re.I,
    )
    subject = re.sub(r"\b(?:as|in)\s+(?:a\s+)?pdf\b", "", subject, flags=re.I)
    subject = re.sub(r"\b(?:please|thanks?)\b", "", subject, flags=re.I)
    subject = re.sub(r"\bai\s*/\s*mli\b", "AI/ML", subject, flags=re.I)
    subject = re.sub(r"(\bAI\s*/\s*ML\b)\s+mean$", r"\1", subject, flags=re.I)
    subject = re.sub(r"\s+", " ", subject).strip(" .,!?:;-_")
    return subject[:240] or None


def infer_pdf_image_query(user_text: str) -> str | None:
    """Extract a subject when the user asks for a PDF containing found images."""
    if not re.search(r"\bpdf\b", user_text, re.I) or not re.search(
        r"\b(?:images?|pics?|pictures?|photos?|photographs?)\b", user_text, re.I
    ):
        return None
    match = re.search(
        r"\b(?:images?|pics?|pictures?|photos?|photographs?)\s+(?:of|for)\s+(.+)",
        user_text,
        re.I,
    )
    if match:
        subject = match.group(1)
    else:
        match = re.search(r"\b(?:with|containing|including|using)\s+(.+)", user_text, re.I)
        subject = match.group(1) if match else user_text
    subject = re.split(
        r"\b(?:inside|in|as)\s+(?:the\s+|a\s+)?pdf\b|\bpdf\b|\b(?:and then|then)\b",
        subject,
        maxsplit=1,
        flags=re.I,
    )[0]
    subject = re.sub(r"^\s*(?:(?:please|can you|could you|help me)\s+)*", "", subject, flags=re.I)
    subject = re.sub(r"\b(?:please|thanks?)\b", "", subject, flags=re.I)
    subject = re.sub(r"\s+", " ", subject).strip(" .,!?:;-_")
    if not subject:
        return None
    return subject[:180]


def research_pdf_search_query(topic: str) -> str:
    """Expand short PDF topics into focused searches likely to return useful sources."""
    cleaned = re.sub(r"\s+", " ", topic).strip()
    year_match = re.search(r"\b20\d{2}\b", cleaned)
    year = year_match.group(0) if year_match else ""
    if re.search(r"\b(?:ai\s*/\s*ml|ai|ml|artificial intelligence|machine learning)\b", cleaned, re.I):
        if re.search(r"\broadmap\b", cleaned, re.I):
            return f"{year} AI ML learning roadmap skills curriculum machine learning deep learning generative AI MLOps courses".strip()
        if re.search(r"\b(?:trend|developments?|releases?|industry|milestones?)\b", cleaned, re.I):
            return f"{year} AI machine learning industry trends developments research model releases official reports".strip()
        return f"{year} AI artificial intelligence machine learning research developments trends model releases roadmap official sources".strip()
    if re.search(r"\b(?:sci[ -]?fi|science fiction)\b", cleaned, re.I):
        return f"{year} sci-fi science fiction films movie release dates official studio announcements".strip()
    return f"{cleaned} latest developments research roadmap official sources".strip()


def requested_ext(user_text: str) -> str:
    match = re.search(r"\.(md|txt)\b", user_text or "", re.I)
    if match:
        return "." + match.group(1).lower()
    return ".md" if re.search(r"\b(?:markdown|notes?)\b", user_text or "", re.I) else ".txt"


def requested_filename(user_text: str) -> str | None:
    match = re.search(r"\b([\w-]+\.(?:md|txt))\b", user_text or "", re.I)
    return match.group(1) if match else None


def is_file_tool_request(user_text: str) -> bool:
    return bool(FILE_TOOL_REQUEST_RE.search(user_text) and FILE_ACTION_RE.search(user_text))