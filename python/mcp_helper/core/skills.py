"""Load small, task-specific model instructions from the local skills folder."""

from pathlib import Path
from typing import Any

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"
MAX_SKILL_CHARS = 8_000


def load_server_skill(server_name: str, entry: Any) -> str:
    """Read only a configured markdown skill under mcp_helper/skills."""
    if not isinstance(entry, dict):
        return ""
    relative = entry.get("skillPath")
    if not isinstance(relative, str) or not relative.strip():
        return ""
    path = (SKILLS_DIR.parent / relative).resolve()
    try:
        path.relative_to(SKILLS_DIR.resolve())
    except ValueError:
        return ""
    if path.suffix.lower() != ".md" or not path.is_file():
        return ""
    try:
        content = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return content[:MAX_SKILL_CHARS]


def skills_for_servers(server_names: list[str], entries: dict[str, Any]) -> str:
    sections = []
    for name in server_names:
        skill = load_server_skill(name, entries.get(name))
        if skill:
            sections.append(f"## {name} skill\n{skill}")
    return "\n\n".join(sections)
