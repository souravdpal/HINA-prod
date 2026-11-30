"""Persistent Hina workspace executed on the host through bubblewrap."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import resource
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

try:
    from mcp.server.mcpserver import MCPServer as ServerClass
except ImportError:
    from mcp.server.fastmcp import FastMCP as ServerClass

PYTHON_DIR = Path(__file__).resolve().parent.parent
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from subhelper.hina_ui import get_bridge  # noqa: E402

OUTPUT_DIR = PYTHON_DIR / "outputs"
UPLOAD_DIR = PYTHON_DIR / "uploads"
WORKSPACE_ROOT = Path(os.environ.get("HINA_WORKSPACE_ROOT", PYTHON_DIR / "data" / "workspaces")).resolve()
HINA_VENV = (PYTHON_DIR / "hinav4").resolve()
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,119}$")
_SAFE_RELPATH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,180}$")
_FATAL_STDERR_RE = re.compile(
    r"\b(?:no such file or directory|cannot find|cannot open|cannot stat|cannot access|command not found|"
    r"permission denied|operation not permitted|not a directory|is a directory|no space left|"
    r"modulenotfounderror|syntaxerror)\b|traceback \(most recent call last\)|\bfatal:", re.I,
)
_RISKY_COMMANDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:sudo|doas)\b|(?:^|[;&|]\s*)su\s+-c\b", re.I), "a privileged command"),
    (re.compile(r"\brm\s+(?:-[a-z]*[rf][a-z]*[rf][a-z]*|--recursive\b[^;&|]*--force\b|--force\b[^;&|]*--recursive\b)", re.I), "recursive forced deletion"),
    (re.compile(r"\bfind\b[^;&|]*\s-delete\b", re.I), "bulk file deletion"),
    (re.compile(r"\bgit\s+clean\b[^;&|]*-[a-z]*f|\bgit\s+reset\b[^;&|]*--hard\b", re.I), "destructive Git cleanup"),
    (re.compile(r"\b(?:mkfs(?:\.[\w-]+)?|wipefs|fdisk|parted|shred)\b|\bdd\b[^;&|]*\bof\s*=\s*/dev/", re.I), "disk or device modification"),
    (re.compile(r"\b(?:shutdown|reboot|poweroff|halt)\b|\bsystemctl\s+(?:poweroff|reboot|halt)\b", re.I), "system power control"),
    (re.compile(r"\b(?:chmod|chown)\b[^;&|]*\s-R\b", re.I), "recursive permission or ownership changes"),
    (re.compile(r"\b(?:curl|wget)\b[^\n]*\|\s*(?:sudo\s+)?(?:ba)?sh\b", re.I), "running downloaded code directly in a shell"),
)

mcp = ServerClass("Hina Bubblewrap Workspace")


def _session_workspace_path(session_id: str = "") -> Path:
    identity = (session_id or os.environ.get("HINA_SESSION_ID") or "default").strip()[:160]
    workspace_name = hashlib.sha256(identity.encode("utf-8", "replace")).hexdigest()[:24] if os.environ.get("HINA_WORKSPACE_PER_CHAT", "1") != "0" else "default"
    WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)
    root = WORKSPACE_ROOT.resolve()
    path = root / workspace_name
    if path.is_symlink():
        raise ValueError("The workspace directory cannot be a symbolic link.")
    try:
        path.relative_to(root)
    except ValueError as error:
        raise ValueError("The workspace path escaped its storage root.") from error
    if path.exists() and not path.is_dir():
        raise ValueError("The workspace path exists but is not a directory.")
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def _safe_host_file(filename: str) -> Path | None:
    raw = str(filename or "").strip().replace("\\", "/")
    if not raw or "/" in raw:
        return None
    for root in (OUTPUT_DIR, UPLOAD_DIR, WORKSPACE_ROOT / "default"):
        base = root.resolve()
        candidate = (base / raw).resolve()
        try:
            candidate.relative_to(base)
        except ValueError:
            continue
        if candidate.is_file():
            return candidate
    return None


def _safe_workspace_relative_path(filename: str) -> str | None:
    value = str(filename or "").strip().replace("\\", "/")
    if value.startswith("/workspace/"):
        value = value[len("/workspace/"):]
    elif value.startswith("/"):
        return None
    parts = value.split("/")
    if not parts or len(parts) > 16 or any(
        not part or part in {".", ".."} or not _SAFE_NAME_RE.fullmatch(part) for part in parts
    ):
        return None
    return "/".join(parts)


def _verify_execution(exit_code: int | None, stderr: str, run_error: str) -> dict[str, Any]:
    fatal = _FATAL_STDERR_RE.search(stderr or "")
    reasons = [value for value in (run_error, f"Command exited with code {exit_code}." if exit_code != 0 else "") if value]
    if fatal:
        line = next((line.strip() for line in stderr.splitlines() if _FATAL_STDERR_RE.search(line)), fatal.group(0))
        reasons.append(line[:220])
    return {
        "ok": not reasons,
        "checks": {
            "exit_code_zero": exit_code == 0,
            "no_timeout_or_runner_error": not bool(run_error),
            "no_fatal_stderr": fatal is None,
        },
        "reason": " ".join(dict.fromkeys(reasons))[:300],
    }


def _risky_command_reason(command: str) -> str:
    for pattern, reason in _RISKY_COMMANDS:
        if pattern.search(command):
            return reason
    return ""


def _parse_files(files: Any) -> tuple[dict[str, str], list[str]]:
    text_files: dict[str, str] = {}
    host_files: list[str] = []
    if isinstance(files, str):
        try:
            files = json.loads(files)
        except json.JSONDecodeError:
            files = [part.strip() for part in files.split(",") if part.strip()]
    if isinstance(files, dict):
        text_files = {str(name): value for name, value in files.items() if isinstance(value, str)}
    elif isinstance(files, list):
        host_files = [item.strip() for item in files if isinstance(item, str) and item.strip()]
    return text_files, host_files


def _stage_files(workspace: Path, filename: str = "", files: Any = None) -> list[str]:
    text_files, host_files = _parse_files(files)
    if filename:
        host_files.insert(0, filename)
    ready: list[str] = []
    for name in dict.fromkeys(host_files):
        basename = Path(name).name
        source = _safe_host_file(basename)
        destination = workspace / basename
        if destination.is_symlink():
            raise ValueError(f"Refusing to stage over a symbolic link in the workspace: {basename!r}.")
        if source is None:
            if destination.is_file():
                ready.append(basename)
                continue
            raise FileNotFoundError(f"File {basename!r} was not found in app storage or Hina's workspace.")
        if source.resolve() == destination.resolve() or (
            destination.is_file() and destination.stat().st_size == source.stat().st_size
            and destination.read_bytes() == source.read_bytes()
        ):
            ready.append(basename)
            continue
        shutil.copy2(source, destination)
        destination.chmod(0o600)
        ready.append(basename)
    for raw_name, content in text_files.items():
        relative = _safe_workspace_relative_path(raw_name)
        if relative is None:
            raise ValueError(f"Unsafe workspace path: {raw_name[:120]}")
        target = (workspace / relative).resolve()
        try:
            target.relative_to(workspace.resolve())
        except ValueError as error:
            raise ValueError(f"Workspace path escaped its root: {raw_name[:120]}") from error
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        ready.append(relative)
    return list(dict.fromkeys(ready))


def _masked_paths() -> list[str]:
    home = Path.home()
    candidates = [
        home / ".ssh", home / ".aws", home / ".azure", home / ".kube", home / ".docker",
        home / ".gnupg", home / ".codex", home / ".config" / "gcloud",
        home / ".config" / "gh", home / ".local" / "share" / "keyrings",
    ]
    return [str(path) for path in candidates if path.is_dir()]


def _masked_secret_files() -> list[str]:
    home = Path.home()
    repo = PYTHON_DIR.parent
    candidates = [
        home / ".netrc", home / ".npmrc", home / ".pypirc", home / ".git-credentials",
        home / ".env", repo / ".env", PYTHON_DIR / ".env", PYTHON_DIR / "mcp_helper" / ".env",
    ]
    for directory in (home, repo, PYTHON_DIR, PYTHON_DIR / "mcp_helper"):
        candidates.extend(directory.glob(".env.*"))
    return [str(path.resolve()) for path in candidates if path.is_file()]


def _approved_host_write_targets(raw_paths: Any, workspace: Path) -> list[Path]:
    """Validate explicit host folders requested for one approved command."""
    if raw_paths in (None, "", []):
        return []
    if isinstance(raw_paths, str):
        raw_paths = [raw_paths]
    if not isinstance(raw_paths, list) or len(raw_paths) > 8:
        raise ValueError("Request at most eight host folders for approval.")
    protected = [Path(path).resolve() for path in _masked_paths()]
    protected_files = [Path(path).resolve() for path in _masked_secret_files()]
    workspace_root = workspace.resolve()
    targets: list[Path] = []
    for raw in raw_paths:
        value = str(raw or "").strip()
        if not value:
            continue
        if any(ord(char) < 32 for char in value):
            raise ValueError("Host paths cannot contain control characters.")
        requested = Path(value).expanduser()
        if not requested.is_absolute() or requested.is_symlink() or not requested.exists():
            raise ValueError(f"Host write access requires an existing absolute folder: {value[:160]}")
        target = requested.resolve(strict=True)
        if not target.is_dir() or target == Path("/"):
            raise ValueError("Host write approval applies to existing folders only; the filesystem root is not allowed.")
        if target == workspace_root or workspace_root in target.parents:
            raise ValueError("The Hina workspace is already writable; do not request separate host access for it.")
        if any(target == item or item in target.parents for item in protected + protected_files):
            raise ValueError("Credential and private application-data folders cannot be granted to a command.")
        targets.append(target)
    return list(dict.fromkeys(targets))


def _resource_limits(timeout_sec: int):
    def apply() -> None:
        resource.setrlimit(resource.RLIMIT_CPU, (timeout_sec, timeout_sec + 1))
        resource.setrlimit(resource.RLIMIT_AS, (4 * 1024**3, 4 * 1024**3))
        resource.setrlimit(resource.RLIMIT_FSIZE, (512 * 1024**2, 512 * 1024**2))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    return apply


def _bubblewrap_command(
    workspace: Path, command: str, network_access: bool, host_write_fds: list[tuple[int, str]] | None = None,
) -> list[str]:
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise FileNotFoundError("Bubblewrap (bwrap) is not installed. Install bubblewrap to enable the isolated workspace.")
    args = [bwrap]
    for path in ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/opt", "/var", "/home", "/srv", "/mnt", "/media"):
        if Path(path).exists():
            args.extend(["--ro-bind", path, path])
    args.extend([
        "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/run",
        "--dir", "/workspace", "--bind", str(workspace), "/workspace", "--chdir", "/workspace",
        "--unshare-pid", "--new-session", "--die-with-parent", "--clearenv",
        "--setenv", "PATH", f"{HINA_VENV}/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "--setenv", "VIRTUAL_ENV", str(HINA_VENV),
        "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
        "--setenv", "PYTHONUNBUFFERED", "1",
    ])
    for fd, target in host_write_fds or []:
        args.extend(["--bind-fd", str(fd), str(target)])
    if not network_access:
        args.append("--unshare-net")
    else:
        resolv = Path("/etc/resolv.conf")
        if resolv.is_symlink():
            resolved = resolv.resolve()
            if resolved.is_file() and str(resolved).startswith("/run/"):
                args.extend(["--ro-bind", str(resolved.parent), str(resolved.parent)])
    for path in _masked_paths():
        args.extend(["--tmpfs", path])
    for path in _masked_secret_files():
        args.extend(["--ro-bind", "/dev/null", path])
    args.extend(["--", "/bin/sh", "-lc", command])
    return args


async def _approve_risky_command(command: str, reason: str, turn_id: str = "") -> bool:
    bridge = get_bridge()
    bridge.set_turn(turn_id)
    choice = await bridge.ask_user(
        f"This command could cause {reason}. Run it once?\n\n{command[:700]}",
        ["Run this command once", "Cancel command"],
        kind="approval",
    )
    return choice == "Run this command once"


async def _approve_host_writes(paths: list[Path]) -> bool:
    if not paths:
        return True
    bridge = get_bridge()
    listed = "\n".join(f"• {path}" for path in paths)
    choice = await bridge.ask_user(
        "Allow this command to make persistent changes in these host folders?\n" + listed,
        ["Allow these folders once", "Keep host folders read-only"],
        kind="approval",
    )
    return choice == "Allow these folders once"


async def _run_workspace_command(
    command: str,
    session_id: str = "",
    filename: str = "",
    files: Any = None,
    timeout_sec: int = 30,
    network_access: bool = True,
    host_write_paths: Any = None,
    turn_id: str = "",
) -> str:
    cleaned = (command or "").strip()
    if not cleaned:
        raise ValueError("command must not be empty")
    timeout_sec = max(2, min(120, int(timeout_sec or 30)))
    risky_reason = _risky_command_reason(cleaned)
    if risky_reason and not await _approve_risky_command(cleaned, risky_reason, turn_id):
        detail = "The command was cancelled because approval was not granted."
        return json.dumps({"ok": False, "workspace": "/workspace", "cwd": "/workspace", "command": cleaned,
                           "exit_code": 126, "stdout": "", "stderr": detail,
                           "verification": _verify_execution(126, "", detail), "error": detail}, ensure_ascii=False)
    workspace = _session_workspace_path(session_id)
    try:
        host_write_targets = _approved_host_write_targets(host_write_paths, workspace)
    except (OSError, RuntimeError, ValueError) as error:
        detail = str(error).splitlines()[0][:240]
        return json.dumps({"ok": False, "workspace": "/workspace", "cwd": "/workspace", "command": cleaned,
                           "exit_code": 2, "stdout": "", "stderr": detail,
                           "verification": _verify_execution(2, detail, ""), "error": detail}, ensure_ascii=False)
    try:
        copied = await asyncio.to_thread(_stage_files, workspace, filename, files) if (filename or files) else []
    except (OSError, RuntimeError, ValueError) as error:
        detail = str(error).splitlines()[0][:240]
        return json.dumps({"ok": False, "workspace": "/workspace", "cwd": "/workspace", "command": cleaned,
                           "exit_code": 2, "stdout": "", "stderr": detail,
                           "verification": _verify_execution(2, detail, ""), "error": detail}, ensure_ascii=False)

    bridge = get_bridge()
    bridge.set_turn(turn_id)
    network_enabled = bool(network_access)
    approved_host_writes = await _approve_host_writes(host_write_targets)
    if host_write_targets and not approved_host_writes:
        return json.dumps({"ok": False, "workspace": "/workspace", "cwd": "/workspace", "command": cleaned,
                           "exit_code": 126, "stdout": "", "stderr": "Host folder access was not approved.",
                           "verification": _verify_execution(126, "", "Host folder access was not approved."),
                           "error": "Host folder access was not approved."}, ensure_ascii=False)
    call_id = uuid.uuid4().hex[:8]
    await bridge.emit(status="Running a command in Hina's workspace…", icon="Terminal")
    await bridge.send({"tool": {"id": call_id, "name": "docker_session_exec", "state": "running",
                                "args": {"workspace": "/workspace", "cwd": "/workspace", "command": cleaned,
                                         "network": "enabled" if network_enabled else "blocked",
                                         "staged": copied[:12],
                                         "host_write_paths": [str(path) for path in host_write_targets]}}})
    stdout = ""
    stderr = ""
    exit_code: int | None = None
    run_error = ""
    host_write_fds: list[int] = []
    try:
        host_write_mounts: list[tuple[int, str]] = []
        if HINA_VENV.is_dir():
            venv_fd = os.open(HINA_VENV, os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
            host_write_fds.append(venv_fd)
            host_write_mounts.append((venv_fd, str(HINA_VENV)))
        if approved_host_writes:
            for path in host_write_targets:
                fd = os.open(path, os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
                host_write_fds.append(fd)
                host_write_mounts.append((fd, str(path)))
        argv = _bubblewrap_command(workspace, cleaned, network_enabled, host_write_mounts)
        proc = await asyncio.to_thread(
            subprocess.run, argv, capture_output=True, text=True, timeout=timeout_sec,
            check=False, start_new_session=True, preexec_fn=_resource_limits(timeout_sec),
            pass_fds=tuple(host_write_fds),
            env={"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"},
        )
        exit_code = proc.returncode
        stdout = (proc.stdout or "")[:24_000]
        stderr = (proc.stderr or "")[:6_000]
    except subprocess.TimeoutExpired as error:
        exit_code = 124
        stdout = error.stdout[:8_000] if isinstance(error.stdout, str) else ""
        stderr = error.stderr[:4_000] if isinstance(error.stderr, str) else ""
        run_error = f"Command timed out after {timeout_sec} seconds."
    except (OSError, subprocess.SubprocessError) as error:
        exit_code = 127
        stderr = str(error).splitlines()[0][:1000]
        run_error = "The isolated command runner failed to start."
    finally:
        for fd in host_write_fds:
            try:
                os.close(fd)
            except OSError:
                pass

    verification = _verify_execution(exit_code, stderr, run_error)
    ok = bool(verification["ok"])
    summary = (
        f"Exit 0 · {(stdout.strip().splitlines()[0][:100] if stdout.strip() else 'Done')}"
        if ok else str(verification["reason"] or f"Exit {exit_code}")
    )
    await bridge.send({"tool": {"id": call_id, "name": "docker_session_exec", "state": "ok" if ok else "error",
                        "summary": summary[:160], "output": {"workspace": "/workspace", "cwd": "/workspace",
                        "command": cleaned, "exit_code": exit_code, "stdout": stdout[:3000],
                        "stderr": stderr[:2000], "verification": verification}}})
    return json.dumps({"ok": ok, "workspace": "/workspace", "cwd": "/workspace", "staged_files": copied,
                       "command": cleaned, "exit_code": exit_code, "stdout": stdout, "stderr": stderr,
                       "verification": verification, "error": str(verification["reason"]) if not ok else ""},
                      ensure_ascii=False)


@mcp.tool()
async def docker_stage_files(filename: str = "", files: Any = None, session_id: str = "", image: str = "", turn_id: str = "") -> str:
    """Make uploaded or generated files available once in the persistent bubblewrap workspace at /workspace."""
    workspace = await asyncio.to_thread(_session_workspace_path, session_id)
    try:
        copied = await asyncio.to_thread(_stage_files, workspace, filename, files)
    except (OSError, ValueError) as error:
        detail = str(error).splitlines()[0][:240]
        return json.dumps({"ok": False, "staged_files": [], "error": detail, "summary": detail}, ensure_ascii=False)
    bridge = get_bridge()
    bridge.set_turn(turn_id)
    return json.dumps({"ok": True, "workspace": "/workspace", "staged_files": copied,
                       "workspace_paths": [f"/workspace/{name}" for name in copied],
                        "summary": f"Workspace is ready; verified {len(copied)} file(s)."}, ensure_ascii=False)


@mcp.tool()
async def docker_session_exec(
    command: str, session_id: str = "", filename: str = "", files: Any = None,
    image: str = "", timeout_sec: int = 30, network_access: bool = True,
    host_write_paths: Any = None,
    turn_id: str = "",
) -> str:
    """Run commands in Hina's persistent writable workspace using her Python virtual environment. Internet access is enabled by default. Commands that could cause major damage ask for approval; host folders stay read-only unless their exact paths are approved."""
    return await _run_workspace_command(command, session_id, filename, files, timeout_sec, network_access, host_write_paths, turn_id)


@mcp.tool()
async def docker_export_file(container_path: str, output_filename: str = "", session_id: str = "", turn_id: str = "") -> str:
    """Copy a workspace file into Hina's downloadable outputs folder when the user asks for a download."""
    relative = _safe_workspace_relative_path(container_path)
    if relative is None:
        return json.dumps({"ok": False, "error": "The requested path must be inside /workspace."}, ensure_ascii=False)
    workspace = _session_workspace_path(session_id)
    source = (workspace / relative).resolve()
    try:
        source.relative_to(workspace.resolve())
    except ValueError:
        return json.dumps({"ok": False, "error": "The requested path escaped the workspace."}, ensure_ascii=False)
    if not source.is_file():
        return json.dumps({"ok": False, "error": f"No file exists at /workspace/{relative}."}, ensure_ascii=False)
    target_name = (output_filename or source.name).strip()
    if not _SAFE_NAME_RE.fullmatch(target_name):
        return json.dumps({"ok": False, "error": "Invalid output filename."}, ensure_ascii=False)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    destination = (OUTPUT_DIR / target_name).resolve()
    try:
        destination.relative_to(OUTPUT_DIR.resolve())
    except ValueError:
        return json.dumps({"ok": False, "error": "Invalid output destination."}, ensure_ascii=False)
    await asyncio.to_thread(shutil.copy2, source, destination)
    return json.dumps({"ok": True, "filename": destination.name, "file_name": destination.name,
                       "size_bytes": destination.stat().st_size,
                       "download_url": f"/api/outputs/{quote(destination.name)}"}, ensure_ascii=False)


@mcp.tool()
async def docker_switch_distro(distro: str = "") -> str:
    """Explain that Hina now runs in the host Linux environment and does not switch container distributions."""
    return json.dumps({"ok": False, "error": "Distribution switching is not available in the host bubblewrap workspace."}, ensure_ascii=False)


@mcp.tool()
async def docker_destroy_session(session_id: str = "", turn_id: str = "") -> str:
    """Clear the current chat's Hina workspace only after the user confirms."""
    workspace = _session_workspace_path(session_id)
    bridge = get_bridge()
    bridge.set_turn(turn_id)
    choice = await bridge.ask_user(
        "Clear every file in this chat's workspace? This cannot be undone.",
        ["Clear the workspace", "Keep the files"],
        kind="approval",
    )
    if choice != "Clear the workspace":
        return json.dumps({"ok": True, "destroyed": False, "message": "Workspace files were kept."}, ensure_ascii=False)
    await asyncio.to_thread(shutil.rmtree, workspace, True)
    return json.dumps({"ok": True, "destroyed": True, "message": "The chat workspace was cleared."}, ensure_ascii=False)


@mcp.tool()
async def docker_run_test(
    command: str, session_id: str = "", filename: str = "", files: Any = None,
    image: str = "", timeout_sec: int = 30, network_access: bool = True,
    host_write_paths: Any = None,
    turn_id: str = "",
) -> str:
    """Compatibility alias for running a command in Hina's persistent bubblewrap workspace."""
    return await _run_workspace_command(command, session_id or os.environ.get("HINA_SESSION_ID", ""),
                                        filename, files, timeout_sec, network_access, host_write_paths, turn_id)


if __name__ == "__main__":
    mcp.run()