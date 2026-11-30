"""Validated execution-plan shape and safe structured step-data handoff."""

from __future__ import annotations

from typing import Any

MAX_PLAN_STEPS = 6

PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "task_summary": {"type": "string", "maxLength": 240},
        "clarification_question": {"type": "string", "maxLength": 600},
        "clarification_options": {"type": "array", "items": {"type": "string", "maxLength": 140}, "maxItems": 6},
        "scope": {
            "type": "object",
            "properties": {
                "objective": {"type": "string", "maxLength": 240},
                "in_scope": {"type": "array", "items": {"type": "string", "maxLength": 180}, "maxItems": 6},
                "constraints": {"type": "array", "items": {"type": "string", "maxLength": 180}, "maxItems": 6},
                "acceptance_criteria": {"type": "array", "items": {"type": "string", "maxLength": 180}, "maxItems": 6},
            },
            "required": ["objective", "in_scope", "constraints", "acceptance_criteria"],
        },
        "inferred_context": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "maxLength": 240},
                "audience_or_owner": {"type": "string", "maxLength": 120},
                "target_format": {"type": "string", "maxLength": 40},
                "source": {"type": "string", "maxLength": 40},
            },
            "required": [],
        },
        "steps": {
            "type": "array",
            "maxItems": MAX_PLAN_STEPS,
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "maxLength": 40},
                    "action": {"type": "string", "maxLength": 100},
                    "purpose": {"type": "string", "maxLength": 200},
                    "tool": {"type": ["string", "null"]},
                    "arguments": {"type": "object"},
                    "input_from": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
                    "output_key": {"type": "string", "maxLength": 80},
                },
                "required": ["action", "tool", "arguments"],
            },
        },
    },
    "required": ["task_summary", "clarification_question", "scope", "inferred_context", "steps"],
}


def validate_agent_plan(
    raw_plan: Any,
    tool_schemas: list[dict[str, Any]],
    *,
    user_request: str,
    context: dict[str, Any] | None = None,
    max_steps: int = MAX_PLAN_STEPS,
) -> tuple[dict[str, Any], list[str]]:
    """Normalize legacy plans, discard unsafe tool calls, and attach execution state."""
    issues: list[str] = []
    source = raw_plan if isinstance(raw_plan, dict) else {}
    raw_steps = source.get("steps") if isinstance(source.get("steps"), list) else []
    schemas = {str(item.get("name")): item for item in tool_schemas if item.get("name")}
    steps = []
    for index, raw in enumerate(raw_steps[:max_steps], 1):
        if not isinstance(raw, dict):
            issues.append(f"Step {index} was not an object.")
            continue
        tool = raw.get("tool") or raw.get("name")
        tool = str(tool) if tool is not None else None
        arguments = raw.get("arguments", raw.get("args", {}))
        if not isinstance(arguments, dict):
            issues.append(f"Step {index} arguments were not an object.")
            continue
        if tool and tool not in schemas:
            issues.append(f"Step {index} selected unavailable tool {tool}.")
            continue
        if tool:
            from core.mcp_manager import validate_tool_arguments
            # A reference is resolved against an earlier step's structured result
            # immediately before the MCP boundary, so only validate the rest here.
            has_deferred_input = _has_deferred_reference(arguments)
            problems = [] if has_deferred_input else validate_tool_arguments(schemas[tool].get("parameters"), arguments)
            if problems:
                issues.extend(f"Step {index}: {problem}" for problem in problems)
                continue
        action = str(raw.get("action") or raw.get("purpose") or (f"Call {tool}" if tool else "Prepare task content"))[:100]
        purpose = str(raw.get("purpose") or action)[:200]
        input_from = raw.get("input_from", [])
        if not isinstance(input_from, list):
            input_from = []
        steps.append({
            "id": str(raw.get("id") or f"step_{index}")[:40],
            "action": action,
            "purpose": purpose,
            "tool": tool,
            "arguments": arguments,
            "input_from": [str(value)[:40] for value in input_from[:6]],
            "output_key": str(raw.get("output_key") or f"step_{index}_result")[:80],
            "status": "pending",
        })
    if len(raw_steps) > max_steps:
        issues.append(f"Plan was limited to {max_steps} steps.")
    inferred = source.get("inferred_context")
    inferred = inferred if isinstance(inferred, dict) else {}
    raw_scope = source.get("scope") if isinstance(source.get("scope"), dict) else {}
    def clean_scope_list(key: str, fallback: list[str]) -> list[str]:
        value = raw_scope.get(key)
        if not isinstance(value, list):
            value = fallback
        return [str(item).strip()[:180] for item in value[:6] if str(item).strip()]

    scope = {
        "objective": str(raw_scope.get("objective") or source.get("task_summary") or user_request)[:240],
        "in_scope": clean_scope_list("in_scope", [str(user_request)[:180]]),
        "constraints": clean_scope_list("constraints", []),
        "acceptance_criteria": clean_scope_list("acceptance_criteria", []),
    }
    if not scope["acceptance_criteria"]:
        # Keep a completion checklist even when an older or weaker planner omits it.
        scope["acceptance_criteria"] = list(scope["in_scope"] or [scope["objective"][:180]])
    fallback_context = context if isinstance(context, dict) else {}
    normalized = {
        "task_summary": str(source.get("task_summary") or user_request)[:240],
        "clarification_question": str(source.get("clarification_question") or "").strip()[:600],
        "clarification_options": [
            str(value).strip()[:140] for value in source.get("clarification_options", [])[:6]
            if isinstance(value, str) and value.strip()
        ] if isinstance(source.get("clarification_options"), list) else [],
        "scope": scope,
        "inferred_context": {
            "topic": str(inferred.get("topic") or fallback_context.get("topic") or "")[:240],
            "audience_or_owner": str(inferred.get("audience_or_owner") or fallback_context.get("audience_or_owner") or "")[:120],
            "target_format": str(inferred.get("target_format") or fallback_context.get("target_format") or "")[:40],
            "source": str(inferred.get("source") or fallback_context.get("source") or "user")[:40],
        },
        "steps": steps,
    }
    seen_ids: set[str] = set()
    available_outputs: set[str] = {"active_chat_context"}
    for index, step in enumerate(steps, 1):
        if step["id"] in seen_ids:
            step["id"] = f"step_{index}"
        seen_ids.add(step["id"])
        references = [*step["input_from"], *_deferred_references(step["arguments"])]
        missing = [source for source in references if source not in available_outputs]
        if missing:
            issues.append(f"Step {index} references data that is not available yet.")
            step["arguments"] = {}
            step["tool"] = None
            step["status"] = "invalid"
        available_outputs.update({step["id"], step["output_key"]})
    return normalized, issues


def _deferred_references(value: Any) -> list[str]:
    if isinstance(value, list):
        return [source for item in value for source in _deferred_references(item)]
    if isinstance(value, dict):
        source = value.get("$from")
        if isinstance(source, str) and len(value) <= 2:
            return [source]
        return [source for item in value.values() for source in _deferred_references(item)]
    return []


def _has_deferred_reference(value: Any) -> bool:
    return bool(_deferred_references(value))


def resolve_step_inputs(value: Any, prior_outputs: dict[str, Any]) -> Any:
    """Resolve explicit {"$from": "step_id"} payload references without string templating."""
    if isinstance(value, list):
        return [resolve_step_inputs(item, prior_outputs) for item in value]
    if isinstance(value, dict):
        source_id = value.get("$from")
        if isinstance(source_id, str) and len(value) <= 2:
            result = prior_outputs.get(source_id)
            path = value.get("$path")
            if isinstance(path, str):
                for part in path.split("."):
                    if isinstance(result, dict):
                        result = result.get(part)
                    elif isinstance(result, list) and part.isdigit():
                        index = int(part)
                        result = result[index] if 0 <= index < len(result) else None
                    else:
                        return None
            return result
        return {key: resolve_step_inputs(item, prior_outputs) for key, item in value.items()}
    return value


def plan_display_summary(plan: dict[str, Any]) -> str:
    steps = plan.get("steps", [])
    labels = [str(step.get("action") or step.get("tool") or "Prepare") for step in steps if isinstance(step, dict)]
    return " → ".join(labels[:6]) or "Prepare an answer from the request"
