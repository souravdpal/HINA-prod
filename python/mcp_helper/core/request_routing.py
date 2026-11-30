"""Request intent patterns used to route chat turns to local tools."""
from __future__ import annotations

import re
from typing import Callable

_TRIVIAL_GREETING_RE = re.compile(
    r"^\s*(?:hina|hi(?:\s+hina)?|hello(?:\s+hina)?|hey(?:\s+hina)?|yo|sup|good\s+(?:morning|afternoon|evening)|ok|okay|thanks?|thank\s+you|bye|goodbye)\s*[!.]*\s*$",
    re.IGNORECASE,
)
_WORKSPACE_CONTEXT_RE = re.compile(
    r"\b(?:workspace|container|docker|script|code|file|archive|zip|python|program|project|dataset|spreadsheet|csv|"
    r"data\s+analysis|statistics|stats|analy[sz](?:e|is|ing|es)|graphs?|charts?|plots?|visuali[sz](?:e|ation|ations))\b",
    re.I,
)
_WORKSPACE_ACTION_RE = re.compile(
    r"\b(?:run|execute|test|debug|patch|fix|edit|modify|inspect|read|open|list|show|review|search|extract|unzip|"
    r"install|create|make|write|generate|save|analy[sz](?:e|is|ing|es))\b",
    re.I,
)
_EXPLICIT_WORKSPACE_RE = re.compile(r"\b(?:workspace|workplace|docker|container)\b", re.I)
_DATA_ANALYSIS_REQUEST_RE = re.compile(
    r"\b(?:data|dataset|spreadsheet|csv)\b.{0,80}\b(?:stat(?:s|istics)?|analy[sz](?:e|is|ing|es)|graphs?|charts?|plots?|visuali[sz](?:e|ation|ations)|trends?|distributions?|reports?)\b|"
    r"\b(?:stat(?:s|istics)?|analy[sz](?:e|is|ing|es)|graphs?|charts?|plots?|visuali[sz](?:e|ation|ations)|trends?|distributions?)\b.{0,80}\b(?:data|dataset|spreadsheet|csv)\b",
    re.I,
)
_MULTIFILE_PROJECT_RE = re.compile(
    r"\b(?:multi[-\s]?file|ecommerce|e-commerce|online\s+store|storefront|website|web\s*app|webapp|app|application|software|site|landing\s+page|full\s+project|web\s+project|"
    r"html\s*(?:,|and)\s*css(?:\s*(?:,|and)\s*js)?|css\s*(?:,|and)\s*html|zip\s+(?:them|all|project))\b",
    re.IGNORECASE,
)
_REQUESTS_CODE_EXECUTION_RE = re.compile(
    r"\b(?:run|execute|test|verify|check)\b.{0,55}\b(?:code|script|file|program|functionality|works?)\b|"
    r"\b(?:make sure|ensure)\b.{0,35}\b(?:it works|it is working|the file works|the script works)\b",
    re.I,
)
_REQUESTS_SELF_TEST_RE = re.compile(
    r"\b(?:test|verify|check)\b.{0,45}\b(?:code|script|file|program|functionality|works?)\b",
    re.I,
)
_WORKSPACE_REVIEW_RE = re.compile(
    r"\b(?:explain|compare|contrast|analy[sz]e|evaluate|assess|derive|prove|critique|trade.?offs?|counterexample|causes?|mechanism|relationship|difference between|how does|why does)\b",
    re.I,
)


def _is_multifile_project_request(user_text: str) -> bool:
    has_create = bool(re.search(r"\b(?:make|create|build|develop|implement|code|generate|write|design)\b", user_text, re.I))
    return has_create and bool(_MULTIFILE_PROJECT_RE.search(user_text))


def is_workspace_task_request(user_text: str, is_project_build_request: Callable[[str], bool]) -> bool:
    """Route actual local-work tasks without treating every code mention as one."""
    text = user_text or ""
    return bool(
        _EXPLICIT_WORKSPACE_RE.search(text)
        or (_WORKSPACE_ACTION_RE.search(text) and _WORKSPACE_CONTEXT_RE.search(text))
        or _DATA_ANALYSIS_REQUEST_RE.search(text)
        or is_project_build_request(text)
    )


def _needs_final_answer_review(user_request: str) -> bool:
    """Keep a final quality check for analytical or multi-part direct answers."""
    request = str(user_request or "")
    return len(request.split()) >= 35 or bool(_WORKSPACE_REVIEW_RE.search(request))


def _requests_code_execution(user_text: str) -> bool:
    return bool(_REQUESTS_CODE_EXECUTION_RE.search(user_text or ""))


def _requests_self_test(user_text: str) -> bool:
    return bool(_REQUESTS_SELF_TEST_RE.search(user_text or ""))
