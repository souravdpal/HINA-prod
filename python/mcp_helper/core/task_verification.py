"""Small, deterministic checks around tool failure recovery and final answers."""

from __future__ import annotations

import re
import shlex
from typing import Any, Dict, List

_FAILURE_PATTERNS = (
    ("sandbox_setup_failure", re.compile(r"(?:^|\n)bwrap:.*(?:requires|failed|cannot|can't|read-only|permission|invalid|not found)", re.I)),
    ("rate_limited", re.compile(r"\b429\b|rate.?limit|too many requests", re.I)),
    ("timed_out", re.compile(r"timed?\s*out|timeout|deadline exceeded", re.I)),
    ("permission_denied", re.compile(r"permission denied|operation not permitted|access is denied", re.I)),
    ("missing_utility", re.compile(r"command not found|(?:^|\n).*?:\s*\d*\s*(?:\S+): not found\b|executable not found", re.I)),
    ("missing_path", re.compile(r"no such file or directory|cannot find (?:the )?path|cannot stat|file not found|not a directory", re.I)),
    ("invalid_arguments", re.compile(r"invalid argument|unknown option|unrecognized option|usage:\s|expected .* argument", re.I)),
    ("service_unavailable", re.compile(r"\b(?:502|503|504)\b|temporarily unavailable|service unavailable|connection refused|connection reset|no route to host|could not connect|daemon unavailable", re.I)),
)
_URL_RE = re.compile(r"https?://[^\s)\]>\"']+", re.I)
_INTERNAL_REVIEW_PREFIX_RE = re.compile(
    r"^\s*Status:\s*(?:blocked|partially complete|incomplete)\.[^\n]*(?:\n\s*)?"
    r"(?:Unverified:\s*[^\n]*(?:\n\s*)?)?",
    re.I,
)
_INTERNAL_REVIEW_LINE_RE = re.compile(
    r"^\s*(?:scope|acceptance criteria|completion status|requirements completion table|unverified)\s*:.*$",
    re.I | re.M,
)
_NATURAL_LIMITATION_RE = re.compile(
    r"^\s*(?:i\s+)?(?:could(?:n't| not)|cannot|can't|wasn't able to|am unable to)\s+"
    r"(?:confirm|verify|complete|finish|read|inspect|trace|identify|reliably|establish)\b|"
    r"\b(?:could not be (?:read|inspected|traced|verified)|was not enough evidence|failed because)\b",
    re.I,
)


def classify_tool_failure(observation: Dict[str, Any]) -> str | None:
    """Classify observed failures, including a tool name mistakenly sent as shell input."""
    if observation.get("ok"):
        return None
    output = observation.get("output") if isinstance(observation.get("output"), dict) else {}
    command = str(output.get("command") or "").strip()
    tool_name = str(observation.get("tool") or "").strip()
    if command and tool_name and command == tool_name:
        return "tool_name_as_command"
    evidence = "\n".join(str(value or "") for value in (
        output.get("stderr"), output.get("stdout"), observation.get("error"), observation.get("summary"),
    ))
    for label, pattern in _FAILURE_PATTERNS:
        if pattern.search(evidence):
            return label
    if output.get("exit_code") == 127:
        return "missing_utility"
    if output.get("exit_code") == 124:
        return "timed_out"
    return "execution_failed"


def is_tool_name_command(command: Any, tool_names: Any) -> bool:
    """Detect when a controller puts an MCP function name in a shell-command field."""
    value = str(command or "").strip()
    if not value or not isinstance(tool_names, (list, tuple, set, frozenset)):
        return False
    try:
        tokens = shlex.split(value)
    except ValueError:
        tokens = value.split()
    first = tokens[0].rstrip(";|&") if tokens else ""
    return bool(first and first in {str(name) for name in tool_names if name})


def deterministic_workspace_recovery_command(failure_class: Any) -> str | None:
    """Return a safe, evidence-gathering command for common workspace misroutes."""
    if str(failure_class or "") == "tool_name_as_command":
        return "find . -maxdepth 4 -type f -print"
    if str(failure_class or "") == "missing_path":
        return "find . -maxdepth 6 -type f -print | sed -n '1,160p'"
    if str(failure_class or "") == "missing_utility":
        return "find . -maxdepth 6 -type f -print | sed -n '1,160p'"
    return None


def requirements_for_scope(task_scope: Dict[str, Any] | None, user_request: str) -> List[Dict[str, str]]:
    """Create stable requirement IDs from the planner's explicit, bounded checklist."""
    scope = task_scope if isinstance(task_scope, dict) else {}
    criteria = scope.get("acceptance_criteria")
    if not isinstance(criteria, list) or not any(str(item).strip() for item in criteria):
        criteria = scope.get("in_scope")
    if not isinstance(criteria, list) or not any(str(item).strip() for item in criteria):
        criteria = [str(scope.get("objective") or user_request or "Answer the user's request")]
    requirements: List[Dict[str, str]] = []
    seen: set[str] = set()
    for item in criteria:
        text = re.sub(r"\s+", " ", str(item or "")).strip()[:180]
        if not text or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        requirements.append({"id": f"R{len(requirements) + 1}", "requirement": text})
        if len(requirements) >= 8:
            break
    return requirements


def validate_completion_review(
    requirements: List[Dict[str, str]],
    raw_review: Any,
    observations: List[Dict[str, Any]],
    answer: str,
) -> Dict[str, Any]:
    """Validate reviewer coverage and evidence references before trusting its pass flag."""
    raw = raw_review if isinstance(raw_review, dict) else {}
    raw_rows = raw.get("criteria_results")
    raw_rows = raw_rows if isinstance(raw_rows, list) else []
    by_id = {
        str(item.get("id")): item
        for item in raw_rows
        if isinstance(item, dict) and str(item.get("id") or "")
    }
    evidence_rows = [item for item in observations if isinstance(item, dict)]
    allowed_urls: set[str] = set()
    for item in evidence_rows:
        for key in ("links", "findings"):
            values = item.get(key) if isinstance(item.get(key), list) else []
            for value in values:
                if isinstance(value, dict):
                    url = str(value.get("url") or "").rstrip(".,;:")
                    if url.startswith(("http://", "https://")):
                        allowed_urls.add(url.rstrip("/"))
    for item in evidence_rows:
        file_info = item.get("file") if isinstance(item.get("file"), dict) else {}
        url = str(file_info.get("download_url") or "")
        if url.startswith("/api/outputs/"):
            allowed_urls.add(url)
        for link in item.get("links", []) if isinstance(item.get("links"), list) else []:
            if isinstance(link, dict) and str(link.get("url") or "").startswith("/api/outputs/"):
                allowed_urls.add(str(link["url"]))

    results: List[Dict[str, Any]] = []
    for requirement in requirements:
        req_id = str(requirement.get("id") or "")
        row = by_id.get(req_id, {})
        status = str(row.get("status") or "unknown").casefold()
        if status not in {"complete", "partial", "not_done", "unknown"}:
            status = "unknown"
        refs = row.get("evidence_indices")
        refs = refs if isinstance(refs, list) else []
        valid_refs = sorted({
            value for value in refs
            if isinstance(value, int) and not isinstance(value, bool)
            and 0 <= value < len(evidence_rows)
            and evidence_rows[value].get("ok") is True
            and not evidence_rows[value].get("ignored")
        })
        if evidence_rows and status == "complete" and not valid_refs:
            status = "unknown"
        results.append({
            "id": req_id,
            "requirement": str(requirement.get("requirement") or "")[:180],
            "status": status,
            "evidence_indices": valid_refs,
            "reason": re.sub(r"\s+", " ", str(row.get("reason") or "")).strip()[:220],
        })

    cited_urls = {url.rstrip(".,;:").rstrip("/") for url in _URL_RE.findall(answer or "")}
    unsupported_urls = sorted(url for url in cited_urls if url not in allowed_urls)
    incomplete = [item for item in results if item["status"] != "complete"]
    reviewer_passed = raw.get("passed") is True
    passed = bool(requirements) and reviewer_passed and not incomplete and not unsupported_urls
    if not requirements:
        passed = reviewer_passed and not unsupported_urls
    issues = [
        f"{item['id']} is {item['status']}: {item['reason'] or item['requirement']}"
        for item in incomplete
    ]
    if unsupported_urls:
        issues.append("The draft cites URLs that were not present in the collected evidence.")
    if not raw:
        issues.append("The final answer review did not return a usable result.")
    elif not reviewer_passed:
        reviewer_reason = re.sub(r"\s+", " ", str(raw.get("reason") or "")).strip()
        issues.append(reviewer_reason[:220] or "The verifier did not confirm that the answer meets the checklist.")
    return {
        "passed": passed,
        "status": "complete" if passed else ("blocked" if not evidence_rows else "partial"),
        "criteria_results": results,
        "unsupported_urls": unsupported_urls,
        "issues": issues[:10],
    }


def disclose_incomplete_review(answer: str, review: Dict[str, Any]) -> str:
    """Keep verification bookkeeping internal while making real gaps clear."""
    text = str(answer or "").strip()
    text = _INTERNAL_REVIEW_PREFIX_RE.sub("", text).strip()
    text = _INTERNAL_REVIEW_LINE_RE.sub("", text).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    if review.get("passed") is True or _NATURAL_LIMITATION_RE.search(text[:600]):
        return text
    unresolved = []
    for item in review.get("criteria_results", []):
        if not isinstance(item, dict) or item.get("status") == "complete":
            continue
        label = re.sub(r"\s+", " ", str(item.get("reason") or item.get("requirement") or "")).strip()
        label = re.sub(
            r"\s+(?:is|was|has been|have been)\s+(?:provided|documented|completed|verified|addressed|included)\.?$",
            "",
            label,
            flags=re.I,
        ).strip(" .;:")
        if label:
            unresolved.append(label[:140])
    summary = "; ".join(item for item in unresolved[:3] if item)
    if not summary:
        summary = "; ".join(
            str(item).strip()[:180]
            for item in review.get("issues", [])[:2]
            if isinstance(item, str) and item.strip()
        )
    if summary:
        detail = summary.rstrip(".")
        detail = detail[:1].lower() + detail[1:] if detail else detail
        opening = (
            f"I couldn't complete this because {detail}."
            if review.get("status") == "blocked"
            else f"I couldn't confirm {detail} from the checks I completed."
        )
    elif review.get("status") == "blocked":
        opening = "I couldn't complete this with the available information or tools."
    else:
        opening = "I couldn't confirm every part from the checks I completed."
    return f"{opening}\n\n{text}" if text else opening
