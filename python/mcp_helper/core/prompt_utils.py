"""Prompt formatting and code-block parsing shared by model callers."""
from __future__ import annotations

import json
import re
from typing import Optional, Union

from .model_registry import Mode

# --------------------------------------------------------------------------- #
# Code-files block parsing (for MCP-style file writing)
# --------------------------------------------------------------------------- #

CODE_FILE_START = "--------start of code------"
CODE_FILE_END = "-----end of code------"
FILE_HEADER_RE = re.compile(r"^#{1,3}\s*FILE:\s*(.+?)\s*$", re.MULTILINE)


def build_code_files_instruction() -> str:
    return (
        "\n\nWhen you produce code, you MUST wrap ALL files between the exact "
        f"markers `{CODE_FILE_START}` and `{CODE_FILE_END}` (each on its own "
        "line, verbatim, no markdown fences around them). Inside that block, "
        "start every file with a line `### FILE: <relative/path/filename.ext>` "
        "followed by the raw file content (no backtick fences). Multiple files "
        "are allowed, each with its own `### FILE:` header. No explanation "
        "inside the block — only marker lines, headers, and raw code."
    )


def parse_code_files(text: str) -> Optional[dict[str, str]]:
    start = text.find(CODE_FILE_START)
    end = text.find(CODE_FILE_END)
    if start == -1 or end == -1 or end <= start:
        return None
    block = text[start + len(CODE_FILE_START) : end]
    headers = list(FILE_HEADER_RE.finditer(block))
    if not headers:
        return None
    files: dict[str, str] = {}
    for i, h in enumerate(headers):
        fname = h.group(1).strip()
        content_start = h.end()
        content_end = headers[i + 1].start() if i + 1 < len(headers) else len(block)
        files[fname] = block[content_start:content_end].strip("\n")
    return files


# --------------------------------------------------------------------------- #
# Mode -> system prompt shaping
# --------------------------------------------------------------------------- #

def shape_system_prompt(base_prompt: str, mode: Mode) -> str:
    answer_rules = (
        "\n\nPrivate-reasoning rule: reason internally, but never reveal chain-of-thought, scratch work, "
        "hidden analysis, self-talk, or a step-by-step plan in a user-facing answer. Do not narrate work "
        "with phrases such as ‘Let me…’ or ‘I’ll…’. Use the app's status and tool trace for concise progress "
        "updates. When ready, answer the user's actual request directly, lead with the result, and give only "
        "a brief explanation or evidence that helps the user. Use prior chat context only when the current "
        "request clearly refers to it; do not bring unrelated memories or past failures into a simple greeting. "
        "For structured output, follow the required schema while keeping internal reasoning private."
    )
    addenda = {
        Mode.COMPLEX: (
            "\n\nMode: COMPLEX. This is a hard reasoning task. Check your logic internally and prefer "
            "correctness over speed; return only the useful result, not your private reasoning."
        ),
        Mode.SUMMARIZER: (
            "\n\nMode: SUMMARIZER. Be concise and information-dense. No filler, "
            "no restating the question, no meta-commentary."
        ),
        Mode.CODE: (
            "\n\nMode: CODE. For a chat answer, return code in one fenced block and give only a short useful explanation. "
            "When the caller requests raw file contents, follow that format exactly and return only the complete source, without a fence or commentary."
        ),
        Mode.CODE_FILES: build_code_files_instruction(),
        Mode.AGENT: (
            "\n\nMode: AGENT. You are one agent in a multi-agent pipeline. "
            "Assume your output may be consumed by another agent or automated "
            "system. Be structured and unambiguous. State assumptions explicitly."
        ),
        Mode.HUMAN: (
            "\n\nMode: HUMAN. Write for a person reading in a chat UI: warm, "
            "natural, direct, and to the point."
        ),
        Mode.COMMAND: (
            "\n\nMode: COMMAND. You are formatting output for an MCP/tool "
            "pipeline. Be fast, terse, and exact — output only what's asked."
        ),
    }
    return base_prompt + answer_rules + addenda.get(mode, "")


def build_injections_block(
    memory: Optional[Union[str, list, dict]] = None,
    agent_injection: Optional[Union[str, dict]] = None,
    retry_injection: Optional[dict] = None,
) -> str:
    parts = []
    if memory:
        mem_str = memory if isinstance(memory, str) else json.dumps(memory, ensure_ascii=False, indent=2)
        parts.append(f"### MEMORY (prior context you should use)\n{mem_str}")
    if agent_injection:
        agent_str = (
            agent_injection
            if isinstance(agent_injection, str)
            else json.dumps(agent_injection, ensure_ascii=False, indent=2)
        )
        parts.append(f"### UPSTREAM AGENT OUTPUT\n{agent_str}")
    if retry_injection:
        prev_code = retry_injection.get("previous_code")
        error = retry_injection.get("error", "")
        prev_str = (
            json.dumps(prev_code, ensure_ascii=False, indent=2)
            if isinstance(prev_code, dict)
            else str(prev_code or "")
        )
        parts.append(
            "### RETRY — PREVIOUS ATTEMPT FAILED\n"
            f"--- previous code ---\n{prev_str}\n\n--- execution error ---\n{error}\n"
        )
    return "\n\n".join(parts)


def _json_instruction(schema_hint: Optional[Union[dict, str]]) -> str:
    hint = ""
    if schema_hint:
        hint_str = schema_hint if isinstance(schema_hint, str) else json.dumps(schema_hint, indent=2)
        hint = (
            f"\nSchema/shape to follow (the values below are placeholders "
            f"showing type/shape ONLY -- never copy them literally):\n{hint_str}\n\n"
            "RULES:\n"
            "  1. Every value must come from the actual USER QUERY or the "
            "provided data -- never reuse the placeholder text shown above.\n"
            "  2. If a field's placeholder mentions 'query', copy the user's "
            "query into it verbatim -- do not summarize, translate, or replace it.\n"
            "  3. If a field's placeholder says a value must be one of a fixed "
            "set (e.g. 'must be EXACTLY one of: [...]'), use one of those exact "
            "strings and nothing else.\n"
            "  4. Only use values that actually appear in any data provided "
            "above -- never invent a name, id, or field value that isn't in it.\n"
            "  5. If nothing provided actually matches the query, say so using "
            "whatever the schema's 'none' value is (e.g. 'NONE') rather than "
            "guessing a plausible-looking answer.\n"
        )
    return (
        "\n\nOutput format: JSON ONLY. Respond with a single valid JSON value "
        "(object or array). No markdown fences, no prose, no comments, no "
        f"trailing commas.{hint}"
    )


