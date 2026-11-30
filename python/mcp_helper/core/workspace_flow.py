"""Workspace inventory, archive planning, execution tracking, and verification."""
from __future__ import annotations

import re
import shlex
import uuid
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .task_verification import classify_tool_failure

def _workspace_inventory_fallback(files: List[str]) -> List[Dict[str, Any]]:
    """Inspect current staged uploads when every model provider is unavailable."""
    commands: List[str] = []
    if not files:
        commands.append("find /workspace -maxdepth 3 -type f -printf '%p (%s bytes)\\n' | sed -n '1,50p'")
    for raw_name in files[:5]:
        name = Path(str(raw_name)).name
        if not name:
            continue
        path = f"/workspace/{name}"
        quoted = shlex.quote(path)
        suffix = Path(name).suffix.casefold()
        if suffix == ".zip":
            listing = "import sys, zipfile; z=zipfile.ZipFile(sys.argv[1]); print('\\n'.join(f'{item.file_size:>10}  {item.filename}' for item in z.infolist()[:80]))"
            commands.append(f"ls -lh -- {quoted} && python3 -c {shlex.quote(listing)} {quoted}")
        elif suffix in {".pdf", ".docx", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".webp"}:
            commands.append(f"ls -lh -- {quoted}")
        else:
            commands.append(f"ls -lh -- {quoted} && wc -l -- {quoted}")
    if not commands:
        return []
    return [{
        "id": "workspace_attachment_inventory",
        "action": "Verify the new upload in the workspace",
        "purpose": "Confirm the current attachment path and inspect a bounded archive listing if applicable.",
        "tool": "docker_session_exec",
        "arguments": {"command": " && ".join(commands), "timeout_sec": 45},
        "input_from": [],
        "output_key": "workspace_attachment_inventory_result",
    }]

def _archive_extraction_step(filename: str) -> Dict[str, Any]:
    """Build a safe, generic extraction step for a ZIP the user asks Hina to inspect."""
    archive_name = Path(filename).name
    slug = re.sub(r"[^a-z0-9]+", "-", Path(archive_name).stem.casefold()).strip("-")[:48] or "archive"
    directory_name = f"{slug}-extracted-{uuid.uuid4().hex[:8]}"
    script = f'''from pathlib import Path, PurePosixPath
from zipfile import ZipFile
import os, shutil, stat
root = Path("/workspace").resolve()
source = root / {archive_name!r}
destination = root / {directory_name!r}
if not source.is_file():
    raise SystemExit(f"Archive is missing: {{source.name}}")
destination.mkdir(parents=True, exist_ok=False)
total_bytes = 0
written = []
skipped = []
with ZipFile(source) as archive:
    members = archive.infolist()
    if len(members) > 5000:
        raise SystemExit("Archive contains too many entries to extract safely.")
    for member in members:
        relative = PurePosixPath(member.filename)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            skipped.append(member.filename)
            continue
        target = (destination / Path(*relative.parts)).resolve()
        if os.path.commonpath((str(destination.resolve()), str(target))) != str(destination.resolve()):
            skipped.append(member.filename)
            continue
        if member.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        mode = member.external_attr >> 16
        if stat.S_ISLNK(mode) or member.file_size > 100_000_000 or total_bytes + member.file_size > 500_000_000:
            skipped.append(member.filename)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as source_file, target.open("wb") as target_file:
            shutil.copyfileobj(source_file, target_file)
        total_bytes += member.file_size
        written.append(target)
print(f"Extracted {{len(written)}} files to /workspace/{directory_name} ({{total_bytes}} bytes).")
for path in sorted(written, key=lambda item: str(item).casefold())[:80]:
    print(path.relative_to(root))
if skipped:
    print(f"Skipped {{len(skipped)}} unsafe, oversized, or unsupported archive entries.")
'''
    return {
        "id": "extract_uploaded_archive",
        "action": "Extract the uploaded ZIP safely",
        "purpose": "Make archive files available at confirmed workspace paths before source inspection.",
        "tool": "docker_session_exec",
        "arguments": {"command": "python3 -c " + shlex.quote(script), "timeout_sec": 60},
        "input_from": [],
        "output_key": "extracted_uploaded_archive_result",
        "workspace_directory": f"/workspace/{directory_name}",
        "status": "pending",
    }

def _workspace_files_from_state(state: Dict[str, Any]) -> List[str]:
    """Recover file names from staged metadata or an earlier real workspace listing."""
    files: List[str] = []
    files.extend(str(name) for name in state.get("attachments", []) if isinstance(name, str))
    files.extend(str(name) for name in state.get("workspace_files", []) if isinstance(name, str))
    observations = state.get("observations") if isinstance(state.get("observations"), list) else []
    accepted = r"(?:txt|md|log|csv|json|py|js|jsx|ts|tsx|html?|css|sh|bash|zsh|go|rs|c|cpp|h|hpp|java|sql|yaml|yml|xml|toml|ini|zip|pdf|docx|xlsx|pptx|png|jpe?g|webp)"
    file_pattern = re.compile(rf"(?<![A-Za-z0-9])([A-Za-z0-9][A-Za-z0-9._/-]{{0,150}}\.(?:{accepted}))(?![A-Za-z0-9])", re.I)
    for observation in observations:
        if not isinstance(observation, dict):
            continue
        files.extend(str(name) for name in observation.get("staged_files", []) if isinstance(name, str))
        output = observation.get("output") if isinstance(observation.get("output"), dict) else {}
        files.extend(str(name) for name in output.get("staged_files", []) if isinstance(name, str))
        command = str(output.get("command") or "")
        if observation.get("tool") != "docker_session_exec" or not re.search(r"\b(?:ls|find)\b.*?/workspace", command):
            continue
        stdout = str(output.get("stdout") or "")
        files.extend(match.group(1).strip("/'\\\"") for match in file_pattern.finditer(stdout))
    clean = []
    for name in files:
        value = str(name).strip().lstrip("/")
        if value and ".." not in Path(value).parts and value not in clean:
            clean.append(value)
    return clean[:10]

_PROGRESS_GERUNDS = {
    "analyze": "analyzing", "analyse": "analysing", "calculate": "calculating", "check": "checking",
    "compare": "comparing", "confirm": "confirming", "create": "creating", "debug": "debugging",
    "execute": "running", "export": "exporting", "extract": "extracting", "find": "finding",
    "generate": "generating", "inspect": "inspecting", "install": "installing", "list": "listing",
    "open": "opening", "patch": "patching", "read": "reading", "review": "reviewing",
    "run": "running", "save": "saving", "search": "searching", "stage": "staging",
    "summarize": "summarizing", "test": "testing", "verify": "verifying", "write": "writing",
}

def _step_progress(step: Dict[str, Any], index: int, total: int, previous_failed: bool = False) -> str:
    purpose = re.sub(r"\s+", " ", str(step.get("purpose") or step.get("action") or "the next step")).strip().rstrip(".")
    words = purpose.split(" ", 1)
    if words and words[0].casefold() in _PROGRESS_GERUNDS:
        task = _PROGRESS_GERUNDS[words[0].casefold()] + (f" {words[1]}" if len(words) > 1 else "")
    else:
        task = f"working on: {purpose}"
    if index <= 1:
        return f"I’m {task}. I’ll check the result before I continue."
    if previous_failed:
        return f"The last check exposed an error. I’m {task} now, then I’ll rerun the relevant check."
    return f"That step is complete. I’m {task} next and will check its result."

def _command_executes_target(command: str, target: str) -> bool:
    target_name = Path(target).name
    if not command or not target_name:
        return False
    for segment in re.split(r"&&|\|\||;", command):
        try:
            tokens = shlex.split(segment.strip())
        except ValueError:
            continue
        if not tokens:
            continue
        matches_target = [index for index, token in enumerate(tokens) if Path(token).name == target_name]
        if not matches_target:
            continue
        command_name = Path(tokens[0]).name.casefold()
        if command_name in {"sh", "bash", "python", "python3", "node", "deno", "ruby", "perl"}:
            if "-n" in tokens or "--check" in tokens or "py_compile" in tokens:
                continue
            if any(index > 0 for index in matches_target):
                return True
        elif matches_target[0] == 0 and (
            tokens[0].startswith("/") or tokens[0].startswith("./") or tokens[0] == target_name
        ):
            return True
    return False

def _verified_execution_target(
    observations: List[Dict[str, Any]],
    files: List[str],
    request: str = "",
) -> tuple[bool, str]:
    targets = list(dict.fromkeys(Path(name).name for name in files if Path(name).name))
    request_targets = re.findall(
        r"(?<![\w.-])([\w.-]+\.(?:py|sh|bash|js|mjs|ts|tsx|jsx|rb|pl))(?![\w.-])",
        request or "",
        re.I,
    )
    targets = list(dict.fromkeys([*targets, *request_targets]))
    docker_checks = [
        item for item in observations
        if item.get("tool") in {"docker_session_exec", "docker_run_test"}
    ]

    def references(item: Dict[str, Any], target: str) -> bool:
        output = item.get("output") if isinstance(item.get("output"), dict) else {}
        command = str(output.get("command") or "")
        try:
            return any(Path(token).name == Path(target).name for token in shlex.split(command))
        except ValueError:
            return Path(target).name in command

    def command_of(item: Dict[str, Any]) -> str:
        output = item.get("output") if isinstance(item.get("output"), dict) else {}
        return str(output.get("command") or "")

    def failure(
        item: Dict[str, Any],
        target: str,
        *,
        syntax_only: bool = False,
        syntax_passed: bool = False,
    ) -> str:
        output = item.get("output") if isinstance(item.get("output"), dict) else {}
        exit_code = output.get("exit_code")
        # Preserve the actionable interpreter output; the generic wrapper error
        # (for example, "Command exited with code 127") loses the real cause.
        detail = str(output.get("stderr") or output.get("stdout") or item.get("error") or item.get("summary") or "").strip()
        detail = " ".join(line.strip() for line in detail.splitlines() if line.strip())[:260]
        if syntax_only and item.get("ok"):
            return f"{target}: syntax check passed (exit code 0), but no runtime execution of this file was recorded."
        if item.get("ok"):
            return f"{target}: the latest runtime execution completed with exit code 0."
        code = f"exit code {exit_code}" if exit_code is not None else "execution error"
        syntax_note = " Syntax validation passed before execution." if syntax_passed or re.search(r"(?:^|&&)\s*(?:sh|bash)\s+-n\b", str(output.get("command") or "")) else ""
        return f"{target}: runtime execution failed ({code}).{syntax_note} {detail}".strip()

    for target in targets:
        relevant = [item for item in docker_checks if references(item, target)]
        runtime = [
            item for item in relevant
            if _command_executes_target(command_of(item), target)
        ]
        if runtime:
            latest = runtime[-1]
            if latest.get("ok"):
                return True, target
            syntax_passed = any(
                item.get("ok") and re.search(
                    r"(?:^|[;&|])\s*(?:sh|bash)\s+-n\b|\b(?:python3?\s+-m\s+py_compile|node\s+--check)\b",
                    command_of(item),
                )
                for item in relevant
            )
            return False, failure(latest, target, syntax_passed=syntax_passed)
        syntax = [
            item for item in relevant
            if re.search(r"(?:^|[;&|])\s*(?:sh|bash)\s+-n\b|\b(?:python3?\s+-m\s+py_compile|node\s+--check)\b", command_of(item))
        ]
        if syntax:
            return False, failure(syntax[-1], target, syntax_only=True)
    if not targets:
        attempted: List[Tuple[Dict[str, Any], str]] = []
        for item in docker_checks:
            output = item.get("output") if isinstance(item.get("output"), dict) else {}
            command = str(output.get("command") or "")
            try:
                tokens = shlex.split(command)
            except ValueError:
                tokens = command.split()
            for token in tokens:
                candidate = Path(token).name
                if candidate and _command_executes_target(command, candidate):
                    attempted.append((item, candidate))
                    break
        if attempted:
            latest, target = attempted[-1]
            return (True, target) if latest.get("ok") else (False, failure(latest, target))
    target = targets[0] if targets else "the requested file"
    return False, f"{target}: no command in this turn executed the requested file."

def _docker_ledger(observations: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows = [
        o for o in observations
        if o.get("tool") in {"docker_session_exec", "docker_run_test", "docker_switch_distro"}
    ]
    out: List[Dict[str, Any]] = []
    for idx, obs in enumerate(rows, 1):
        output = obs.get("output") if isinstance(obs.get("output"), dict) else {}
        out.append({
            "step": idx,
            "tool": obs.get("tool"),
            "ok": bool(obs.get("ok")),
            "workspace": str(output.get("workspace") or output.get("container") or "Hina shared workspace"),
            "cwd": str(output.get("cwd") or "/workspace"),
            "exit_code": output.get("exit_code"),
            "command": str(output.get("command") or "")[:500],
            "summary": str(obs.get("summary") or "")[:200],
            "stdout": str(output.get("stdout") or "")[-1200:],
            "err": str(output.get("stderr") or obs.get("error") or "")[-350:],
            "verification": output.get("verification"),
            "failure_class": classify_tool_failure(obs),
        })
    return out
