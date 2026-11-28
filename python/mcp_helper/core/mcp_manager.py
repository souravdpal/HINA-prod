"""Runtime MCP capability registry and tool-boundary argument validation."""

from __future__ import annotations

from typing import Any


def build_capability_manifest(
    entries: dict[str, Any],
    tool_schemas: list[dict[str, Any]],
    tool_to_server: dict[str, str],
    connection_errors: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build a truthful, compact view of configured servers and discovered tools."""
    errors = connection_errors or {}
    tools_by_server: dict[str, list[dict[str, Any]]] = {}
    for tool in tool_schemas:
        name = str(tool.get("name") or "").strip()
        server = tool_to_server.get(name, "")
        if not name or not server:
            continue
        tools_by_server.setdefault(server, []).append(tool)

    servers = []
    for name, raw in entries.items():
        config = raw if isinstance(raw, dict) else {}
        ui = config.get("ui") if isinstance(config.get("ui"), dict) else {}
        enabled = config.get("enabled", True) is not False
        found = tools_by_server.get(name, [])
        if not enabled:
            status = "offline"
        elif name in errors:
            status = "degraded"
        elif found:
            status = "connected"
        else:
            # Servers not selected for this task have not been probed, so do not
            # describe them as broken or pretend they are connected.
            status = "not_checked"
        servers.append({
            "name": name,
            "label": str(ui.get("label") or name),
            "description": str(ui.get("description") or ""),
            "status": status,
            "tools": [
                {
                    "name": str(tool.get("name") or ""),
                    "description": str(tool.get("description") or "").split("] ", 1)[-1][:240],
                    "arguments": _schema_summary(tool.get("parameters")),
                }
                for tool in found
            ],
        })
    return {"servers": servers}


def _schema_summary(parameters: Any) -> list[dict[str, str]]:
    schema = parameters if isinstance(parameters, dict) else {}
    properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    required = set(schema.get("required", [])) if isinstance(schema.get("required"), list) else set()
    return [
        {
            "name": str(name),
            "type": str(value.get("type") or "any"),
            "required": "required" if name in required else "optional",
            "description": str(value.get("description") or "")[:100],
        }
        for name, value in list(properties.items())[:16]
        if isinstance(value, dict)
    ]


def get_capabilities_summary(manifest: dict[str, Any]) -> str:
    """Format discovered capabilities for the planner without dumping full schemas."""
    sections = []
    for server in manifest.get("servers", []):
        if not isinstance(server, dict):
            continue
        status = server.get("status")
        if status == "offline":
            continue
        tools = server.get("tools") if isinstance(server.get("tools"), list) else []
        if not tools:
            continue
        entries = []
        for tool in tools:
            if not isinstance(tool, dict):
                continue
            args = tool.get("arguments") if isinstance(tool.get("arguments"), list) else []
            names = ", ".join(str(arg.get("name")) for arg in args if isinstance(arg, dict))
            name = str(tool.get("name") or "tool")
            detail = str(tool.get("description") or "").strip()
            signature = f"{name}({names})" if names else name
            entries.append(f"{signature}: {detail}" if detail else signature)
        sections.append(f"{server.get('label')} [{status}]: " + ", ".join(entries))
    return "\n".join(sections)


def validate_tool_arguments(parameters: Any, arguments: Any) -> list[str]:
    """Validate common JSON Schema constraints before data crosses an MCP boundary."""
    if not isinstance(arguments, dict):
        return ["Arguments must be a JSON object."]
    schema = parameters if isinstance(parameters, dict) else {}
    issues: list[str] = []
    _validate_value(arguments, schema, "arguments", issues)
    return issues[:12]


def _matches_type(value: Any, expected: Any) -> bool:
    allowed = expected if isinstance(expected, list) else [expected]
    checks = {
        "object": lambda item: isinstance(item, dict),
        "array": lambda item: isinstance(item, list),
        "string": lambda item: isinstance(item, str),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool),
        "null": lambda item: item is None,
    }
    return not expected or any(checks.get(kind, lambda _: True)(value) for kind in allowed)


def _validate_value(value: Any, schema: dict[str, Any], path: str, issues: list[str]) -> None:
    expected = schema.get("type")
    if not _matches_type(value, expected):
        issues.append(f"{path} must be {expected}.")
        return
    if "enum" in schema and value not in schema["enum"]:
        issues.append(f"{path} must be one of the allowed values.")
    if isinstance(value, str):
        if isinstance(schema.get("maxLength"), int) and len(value) > schema["maxLength"]:
            issues.append(f"{path} exceeds its maximum length.")
        return
    if isinstance(value, list):
        if isinstance(schema.get("maxItems"), int) and len(value) > schema["maxItems"]:
            issues.append(f"{path} has too many items.")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value[:100]):
                _validate_value(item, item_schema, f"{path}[{index}]", issues)
        return
    if isinstance(value, dict):
        properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        required = schema.get("required") if isinstance(schema.get("required"), list) else []
        for key in required:
            if key not in value:
                issues.append(f"{path}.{key} is required.")
        for key, item in value.items():
            child_schema = properties.get(key)
            if isinstance(child_schema, dict):
                _validate_value(item, child_schema, f"{path}.{key}", issues)
            elif schema.get("additionalProperties") is False:
                issues.append(f"{path}.{key} is not an allowed field.")
