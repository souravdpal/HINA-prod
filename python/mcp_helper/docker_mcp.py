"""Persistent session-scoped Docker workspace + ephemeral test sandbox for Hina."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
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
_SAFE_IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,100}(?::[A-Za-z0-9._-]{1,40})?$")
_SAFE_RELPATH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,120}$")
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,119}$")
_FATAL_STDERR_RE = re.compile(
    r"\b(?:no such file or directory|cannot find|cannot open|can't open|cannot stat|cannot access|"
    r"can't access|command not found|permission denied|operation not permitted|not a directory|"
    r"is a directory|no space left on device|disk quota exceeded|modulenotfounderror|syntaxerror)\b|"
    r"traceback \(most recent call last\)|\bfatal:",
    re.IGNORECASE,
)

mcp = ServerClass("Docker Sandbox")


def _safe_host_file(filename: str) -> Path | None:
    clean = Path(filename).name.strip()
    if not clean:
        return None
    for root in (OUTPUT_DIR, UPLOAD_DIR):
        candidate = (root / clean).resolve()
        try:
            candidate.relative_to(root.resolve())
        except ValueError:
            continue
        if candidate.is_file():
            return candidate
    return None


def _run_docker(args: list[str], *, timeout: int = 20) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _verify_execution(exit_code: int | None, stderr: str, run_error: str) -> dict[str, Any]:
    """Check execution evidence; a zero exit status cannot override explicit shell errors."""
    fatal_stderr = _FATAL_STDERR_RE.search(stderr or "")
    reasons = []
    if run_error:
        reasons.append(run_error)
    if exit_code != 0:
        reasons.append(f"Command exited with code {exit_code}.")
    if fatal_stderr:
        line = next(
            (line.strip() for line in (stderr or "").splitlines() if _FATAL_STDERR_RE.search(line)),
            fatal_stderr.group(0),
        )
        reasons.append(line[:220])
    return {
        "ok": not reasons,
        "checks": {
            "exit_code_zero": exit_code == 0,
            "no_timeout_or_runner_error": not bool(run_error),
            "no_fatal_stderr": fatal_stderr is None,
        },
        "reason": " ".join(dict.fromkeys(reasons))[:300],
    }


_ACTIVE_DISTRO_FILE = Path("/tmp/hina_active_distro.txt")
_DISTRO_IMAGES = {
    "arch": ("hina-arch:latest", "archlinux:latest"),
    "debian": ("hina-base:latest", "python:3.12-slim"),
    "ubuntu": ("hina-base:latest", "ubuntu:24.04"),
    "fedora": ("fedora:latest", "fedora:latest"),
}


def _image_exists(tag: str) -> bool:
    return _run_docker(["image", "inspect", tag], timeout=5).returncode == 0


def _pick_image_for_distro(distro: str) -> str:
    preferred, fallback = _DISTRO_IMAGES.get(distro, ("hina-base:latest", "python:3.12-slim"))
    return preferred if _image_exists(preferred) else fallback


def _get_active_distro() -> str:
    try:
        val = _ACTIVE_DISTRO_FILE.read_text(encoding="utf-8").strip().lower()
        if val in _DISTRO_IMAGES:
            return val
    except OSError:
        pass
    return "debian"


def _set_active_distro(distro: str) -> str:
    clean = distro.strip().lower()
    if clean not in _DISTRO_IMAGES:
        clean = "debian"
    _ACTIVE_DISTRO_FILE.write_text(clean, encoding="utf-8")
    return clean


def _session_container_name(session_id: str = "", distro: str = "") -> str:
    d = (distro or _get_active_distro()).strip().lower()
    if d == "debian":
        return "hina-workplace"
    return f"hina-workplace-{d}"


def _choose_default_image(command: str = "", filename: str = "") -> str:
    lower_cmd = (command or "").lower()
    suffix = Path(filename or "").suffix.lower()
    if suffix in {".js", ".mjs", ".ts", ".tsx"} or "node " in lower_cmd or "npm " in lower_cmd:
        return "node:22-alpine"
    if suffix == ".go" or "go " in lower_cmd:
        return "golang:1.23-alpine"
    if suffix in {".sh", ".bash", ".zsh"} or "bash " in lower_cmd or lower_cmd.startswith("bash"):
        return "debian:bookworm-slim"
    return "python:3.12-slim"


def _ensure_session_container(session_id: str = "", image: str = "", distro: str = "") -> tuple[bool, str, str]:
    """Return (ok, container_name, error_or_status)."""
    if not shutil.which("docker"):
        return False, "", "Docker CLI is not installed on this system."
    active_distro = _set_active_distro(distro) if distro else _get_active_distro()
    container_name = _session_container_name(session_id, active_distro)
    inspect_proc = _run_docker(["inspect", "-f", "{{.State.Running}}", container_name], timeout=8)
    if inspect_proc.returncode == 0:
        if inspect_proc.stdout.strip().lower() == "true":
            return True, container_name, "reused"
        start_proc = _run_docker(["start", container_name], timeout=12)
        if start_proc.returncode == 0:
            return True, container_name, "restarted"
        _run_docker(["rm", "-f", container_name], timeout=10)

    chosen_image = (image or "").strip() or _pick_image_for_distro(active_distro)
    if not _SAFE_IMAGE_RE.fullmatch(chosen_image):
        return False, container_name, "Invalid Docker image name."

    daemon_check = _run_docker(["info", "--format", "{{.ServerVersion}}"], timeout=8)
    if daemon_check.returncode != 0:
        err = (daemon_check.stderr or daemon_check.stdout or "Docker daemon unreachable.").strip().splitlines()[0][:200]
        return False, container_name, f"Docker daemon unavailable: {err}"

    create_proc = _run_docker(
        [
            "run", "-d",
            "--name", container_name,
            "--network", os.environ.get("HINA_DOCKER_NETWORK", "bridge"),
            "--memory", "512m",
            "--cpus", "1",
            "--pids-limit", "128",
            "--workdir", "/workspace",
            "--label", "hina.workspace=true",
            "--label", f"hina.session={session_id or 'default'}",
            chosen_image,
            "sh", "-lc", "mkdir -p /workspace && sleep infinity",
        ],
        timeout=30,
    )
    if create_proc.returncode != 0:
        err = (create_proc.stderr or create_proc.stdout or "Failed to start workspace container.").strip().splitlines()[0][:200]
        return False, container_name, err
    return True, container_name, "created"


def _copy_files_into_container(container_name: str, filename: str = "", files: Any = None) -> list[str]:
    copied: list[str] = []
    extra_files: dict[str, str] = {}
    extra_host_names: list[str] = []

    if isinstance(files, str):
        raw = files.strip()
        if raw.startswith("{") or raw.startswith("["):
            try:
                files = json.loads(raw)
            except json.JSONDecodeError:
                files = [p.strip() for p in raw.split(",") if p.strip()]
        elif raw:
            files = [p.strip() for p in raw.split(",") if p.strip()]

    if isinstance(files, dict):
        extra_files = {str(k): str(v) for k, v in files.items() if isinstance(k, str) and isinstance(v, str)}
    elif isinstance(files, list):
        extra_host_names = [str(item).strip() for item in files if isinstance(item, str) and item.strip()]

    host_names = list(dict.fromkeys(name for name in ([filename] if filename else []) + extra_host_names if name))
    missing_files: list[str] = []
    with tempfile.TemporaryDirectory(prefix="hina-stage-") as workdir:
        work_path = Path(workdir)
        for name in host_names:
            host_file = _safe_host_file(name)
            if host_file:
                shutil.copy2(host_file, work_path / host_file.name)
                if host_file.name not in copied:
                    copied.append(host_file.name)
            else:
                missing_files.append(Path(name).name)
        for rel_path, content in extra_files.items():
            normalized = rel_path.strip().lstrip("/")
            if ".." in normalized.split("/") or not _SAFE_RELPATH_RE.fullmatch(normalized):
                raise ValueError(f"Unsafe workspace path: {rel_path[:120]}")
            target = (work_path / normalized).resolve()
            try:
                target.relative_to(work_path.resolve())
            except ValueError:
                raise ValueError(f"Workspace path escaped its root: {rel_path[:120]}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            copied.append(normalized)
        if missing_files:
            raise FileNotFoundError("Could not stage uploaded file(s) from outputs/uploads: " + ", ".join(missing_files[:8]))
        if copied:
            result = _run_docker(["cp", f"{workdir}/.", f"{container_name}:/workspace"], timeout=15)
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "Docker could not copy files into /workspace.").strip().splitlines()[0]
                raise RuntimeError(detail[:240])
    return copied


def cleanup_turn_containers(turn_id: str) -> list[str]:
    """Force-remove ephemeral containers labeled with the given turn_id."""
    if not turn_id or not shutil.which("docker"):
        return []
    try:
        listed = _run_docker(["ps", "-aq", "--filter", f"label=hina.turn={turn_id}"], timeout=8)
        ids = [line.strip() for line in listed.stdout.splitlines() if line.strip()]
        if ids:
            _run_docker(["rm", "-f", *ids], timeout=12)
        return ids
    except Exception:
        return []


@mcp.tool()
async def docker_stage_files(
    filename: str = "",
    files: Any = None,
    session_id: str = "",
    image: str = "",
) -> str:
    """Copy uploaded files from outputs/uploads into the same filename under the persistent /workspace; report missing files or copy failures."""
    ok, container_name, state = await asyncio.to_thread(_ensure_session_container, session_id, image)
    if not ok:
        return json.dumps({"ok": False, "error": state}, ensure_ascii=False)
    copied = await asyncio.to_thread(_copy_files_into_container, container_name, filename, files)
    return json.dumps({
        "ok": True,
        "container": container_name,
        "container_state": state,
        "staged_files": copied,
        "workspace_paths": [f"/workspace/{name}" for name in copied],
        "summary": f"Staged {len(copied)} file(s) in {container_name}:/workspace.",
    }, ensure_ascii=False)


@mcp.tool()
async def docker_session_exec(
    command: str,
    session_id: str = "",
    filename: str = "",
    files: Any = None,
    image: str = "",
    timeout_sec: int = 30,
) -> str:
    """Run a shell command (ls, grep, sed -i, python, tests, etc.) inside the persistent session Docker container."""
    cleaned_command = (command or "").strip()
    if not cleaned_command:
        raise ValueError("command must not be empty")
    timeout_sec = max(5, min(90, int(timeout_sec or 30)))

    bridge = get_bridge()
    chosen_image = (image or "").strip()
    ok, container_name, state = await asyncio.to_thread(_ensure_session_container, session_id, chosen_image)
    if not ok:
        return json.dumps({"ok": False, "error": state}, ensure_ascii=False)

    copied = await asyncio.to_thread(_copy_files_into_container, container_name, filename, files) if (filename or files) else []

    exec_id = uuid.uuid4().hex[:8]
    await bridge.emit(status=f"Running in workspace container ({container_name})…", icon="Terminal")
    await bridge.send({
        "tool": {
            "id": exec_id,
            "name": "docker_session_exec",
            "state": "running",
            "args": {"container": container_name, "command": cleaned_command, "staged": copied[:12]},
        }
    })

    stdout_text = ""
    stderr_text = ""
    exit_code: int | None = None
    run_error = ""
    try:
        proc = await asyncio.to_thread(
            _run_docker,
            ["exec", container_name, "sh", "-lc", cleaned_command],
            timeout=timeout_sec,
        )
        exit_code = proc.returncode
        stdout_text = (proc.stdout or "")[:12_000]
        stderr_text = (proc.stderr or "")[:6_000]
    except subprocess.TimeoutExpired as timeout_exc:
        exit_code = 124
        stdout_text = (timeout_exc.stdout or "")[:8_000] if isinstance(timeout_exc.stdout, str) else ""
        stderr_text = (timeout_exc.stderr or "")[:4_000] if isinstance(timeout_exc.stderr, str) else ""
        run_error = f"Command timed out after {timeout_sec}s."

    verification = _verify_execution(exit_code, stderr_text, run_error)
    exec_ok = bool(verification["ok"])
    summary = (
        f"Exit 0 · {(stdout_text.strip().splitlines()[0][:100] if stdout_text.strip() else 'Done')}"
        if exec_ok
        else (str(verification["reason"]) or f"Exit {exit_code}: {(stderr_text or stdout_text).strip().splitlines()[0][:100]}")
    )
    await bridge.send({
        "tool": {
            "id": exec_id,
            "name": "docker_session_exec",
            "state": "ok" if exec_ok else "error",
            "summary": summary[:160],
            "output": {
                "exit_code": exit_code,
                "stdout": stdout_text[:3000],
                "stderr": stderr_text[:2000],
                "verification": verification,
            },
        }
    })

    return json.dumps({
        "ok": exec_ok,
        "container": container_name,
        "container_state": state,
        "staged_files": copied,
        "command": cleaned_command,
        "exit_code": exit_code,
        "stdout": stdout_text,
        "stderr": stderr_text,
        "verification": verification,
        "error": str(verification["reason"]) if not exec_ok else "",
    }, ensure_ascii=False)


@mcp.tool()
async def docker_export_file(
    container_path: str,
    output_filename: str = "",
    session_id: str = "",
) -> str:
    """Copy a file created or edited inside the session Docker container back to python/outputs for download."""
    container_name = _session_container_name(session_id)
    src = (container_path or "").strip()
    if not src:
        raise ValueError("container_path is required")
    if not src.startswith("/"):
        src = f"/workspace/{src}"
    if ".." in src.split("/"):
        raise ValueError("Invalid container_path")

    target_name = (output_filename or Path(src).name).strip()
    if not _SAFE_NAME_RE.fullmatch(target_name):
        raise ValueError("Invalid output_filename")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    host_dest = (OUTPUT_DIR / target_name).resolve()
    if not host_dest.is_relative_to(OUTPUT_DIR.resolve()):
        raise ValueError("Invalid destination path")

    cp_proc = await asyncio.to_thread(_run_docker, ["cp", f"{container_name}:{src}", str(host_dest)], timeout=15)
    if cp_proc.returncode != 0 or not host_dest.is_file():
        err = (cp_proc.stderr or cp_proc.stdout or "Failed to copy file from container.").strip()[:200]
        return json.dumps({"ok": False, "error": err}, ensure_ascii=False)

    return json.dumps({
        "ok": True,
        "filename": host_dest.name,
        "file_name": host_dest.name,
        "size_bytes": host_dest.stat().st_size,
        "download_url": f"/api/outputs/{quote(host_dest.name)}",
    }, ensure_ascii=False)




@mcp.tool()
async def docker_switch_distro(distro: str = "arch") -> str:
    """Switch the active Docker workplace container to another Linux distro (arch, debian, ubuntu, fedora) and sync /workspace."""
    target = (distro or "arch").strip().lower()
    if target not in _DISTRO_IMAGES:
        raise ValueError("Supported distros: arch, debian, ubuntu, fedora")
    prev_container = _session_container_name("", _get_active_distro())
    ok, new_container, state = await asyncio.to_thread(_ensure_session_container, "", "", target)
    if not ok:
        return json.dumps({"ok": False, "error": state}, ensure_ascii=False)
    if prev_container != new_container:
        with tempfile.TemporaryDirectory(prefix="hina-sync-") as tmp:
            cp_out = await asyncio.to_thread(_run_docker, ["cp", f"{prev_container}:/workspace/.", tmp], timeout=15)
            if cp_out.returncode == 0:
                await asyncio.to_thread(_run_docker, ["cp", f"{tmp}/.", f"{new_container}:/workspace"], timeout=15)
    return json.dumps({
        "ok": True,
        "distro": target,
        "container": new_container,
        "image": _pick_image_for_distro(target),
        "state": state,
        "summary": f"Switched active Docker workplace to {target} ({new_container}).",
    }, ensure_ascii=False)


@mcp.tool()
async def docker_destroy_session(session_id: str = "") -> str:
    """Destroy the persistent session Docker container when the workspace is messed up or no longer needed."""
    container_name = _session_container_name(session_id)
    rm_proc = await asyncio.to_thread(_run_docker, ["rm", "-f", container_name], timeout=12)
    return json.dumps({
        "ok": rm_proc.returncode == 0,
        "container": container_name,
        "destroyed": rm_proc.returncode == 0,
        "message": f"Container {container_name} destroyed." if rm_proc.returncode == 0 else (rm_proc.stderr or "Container not found.").strip()[:200],
    }, ensure_ascii=False)


@mcp.tool()
async def docker_run_test(
    command: str,
    filename: str = "",
    files: Any = None,
    image: str = "",
    timeout_sec: int = 30,
) -> str:
    """Run a command in the session Docker workspace (kept alive for follow-ups until destroyed)."""
    return await docker_session_exec(
        command=command,
        session_id=os.environ.get("HINA_SESSION_ID", ""),
        filename=filename,
        files=files,
        image=image,
        timeout_sec=timeout_sec,
    )


if __name__ == "__main__":
    mcp.run()
