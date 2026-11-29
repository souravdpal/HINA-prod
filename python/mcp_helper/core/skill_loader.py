"""Task-scoped skill parsing and binding to tools discovered from MCP servers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"
_SKILL_CACHE: dict[Path, tuple[float, "SkillPlaybook"]] = {}
MAX_SKILL_CHARS = 8_000
MAX_ACTIVE_SKILL_CONTEXT = 14_000


@dataclass(frozen=True)
class SkillPlaybook:
    server: str
    label: str
    path: str
    goal: str
    required_tools: tuple[str, ...]
    steps: str
    output_format: str
    guards: str
    full_text: str


def _section(text: str, aliases: tuple[str, ...]) -> str:
    pattern = r"(?ims)^#{1,3}\s*(?:" + "|".join(re.escape(alias) for alias in aliases) + r")\s*\n(.*?)(?=^#{1,3}\s+|\Z)"
    match = re.search(pattern, text)
    return match.group(1).strip() if match else ""


def _tool_names(section: str) -> tuple[str, ...]:
    values = re.findall(r"`([A-Za-z][A-Za-z0-9_-]*)`", section)
    if not values:
        values = re.findall(r"\b([a-z][a-z0-9]+(?:_[a-z0-9]+)+)\b", section)
    return tuple(dict.fromkeys(values))


def load_skill(server_name: str, entry: Any) -> SkillPlaybook | None:
    """Read one safe Markdown skill configured for a server."""
    if not isinstance(entry, dict):
        return None
    relative = entry.get("skillPath")
    if not isinstance(relative, str) or not relative.strip():
        return None
    path = (SKILLS_DIR.parent / relative).resolve()
    try:
        path.relative_to(SKILLS_DIR.resolve())
    except ValueError:
        return None
    if path.suffix.lower() != ".md" or not path.is_file():
        return None
    try:
        mtime = path.stat().st_mtime
        cached = _SKILL_CACHE.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        content = path.read_text(encoding="utf-8").strip()[:MAX_SKILL_CHARS]
    except OSError:
        return None
    ui = entry.get("ui") if isinstance(entry.get("ui"), dict) else {}
    label = str(ui.get("label") or server_name)
    playbook = SkillPlaybook(
        server=server_name,
        label=label,
        path=relative,
        goal=_section(content, ("Goal", "Purpose", "Use this skill")) or content.splitlines()[0][:280],
        required_tools=_tool_names(_section(content, ("Required MCP tools", "Tools", "Available tools"))),
        steps=_section(content, ("Execution steps", "Workflow", "Execution")) or content,
        output_format=_section(content, ("Output format", "Output schema", "Deliverable")) or "Follow the user's requested format and include the tool result.",
        guards=_section(content, ("Guards", "Edge cases", "Safety", "Constraints")) or "Use only tools discovered from this connected MCP server.",
        full_text=content,
    )
    _SKILL_CACHE[path] = (mtime, playbook)
    return playbook


def load_active_skills(
    server_names: list[str],
    entries: dict[str, Any],
    tool_names_by_server: dict[str, list[str]],
) -> list[SkillPlaybook]:
    """Load only skills whose servers have tools available for this turn."""
    active = []
    for name in server_names:
        if not tool_names_by_server.get(name):
            continue
        skill = load_skill(name, entries.get(name))
        if skill:
            active.append(skill)
    return active


def render_skill_playbooks(skills: list[SkillPlaybook], tool_names_by_server: dict[str, list[str]]) -> str:
    sections = ["## ACTIVE SKILL & MCP PLAYBOOK"]
    for skill in skills:
        available = list(dict.fromkeys(tool_names_by_server.get(skill.server, [])))
        required = [name for name in skill.required_tools if name in available]
        if skill.required_tools:
            missing = [name for name in skill.required_tools if name not in available]
            required_line = ", ".join(required) or "none available"
            if missing:
                required_line += "; unavailable this turn: " + ", ".join(missing)
        else:
            required_line = ", ".join(available) or "none"
        sections.append(
            f"### {skill.label} skill (read from `{skill.path}`)\n"
            f"Goal: {skill.goal}\n"
            f"Bound MCP tools: {required_line}\n"
            f"Execution steps:\n{skill.steps}\n"
            f"Output format:\n{skill.output_format}\n"
            f"Guards:\n{skill.guards}"
        )
    return "\n\n".join(sections)[:MAX_ACTIVE_SKILL_CONTEXT]


def skill_activation_lines(skills: list[SkillPlaybook], tool_names_by_server: dict[str, list[str]]) -> list[str]:
    """Human-readable status labels; never include paths or raw tool payloads."""
    lines = []
    for skill in skills:
        tools = skill.required_tools or tuple(tool_names_by_server.get(skill.server, []))
        bound = [name for name in tools if name in tool_names_by_server.get(skill.server, [])]
        lines.append(f"Reading skill: {skill.label}")
        if bound:
            lines.append(f"Binding tools: {', '.join(bound[:8])}")
    return lines


def load_server_skill(server_name: str, entry: Any) -> str:
    """Compatibility helper for old call sites."""
    skill = load_skill(server_name, entry)
    return skill.full_text if skill else ""


def skills_for_servers(server_names: list[str], entries: dict[str, Any]) -> str:
    """Compatibility helper used when tool schemas are not yet discovered."""
    skills = [skill for name in server_names if (skill := load_skill(name, entries.get(name)))]
    return render_skill_playbooks(skills, {skill.server: list(skill.required_tools) for skill in skills})