"""Ephemeral Docker container sandbox for running and testing model-generated code."""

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


def cleanup_turn_containers(turn_id: str) -> list[str]:
    """Force-remove any Docker containers labeled with the given turn_id."""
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


def _choose_default_image(command: str, filename: str) -> str:
    lower_cmd = command.lower()
    suffix = Path(filename).suffix.lower()
    if suffix in {".js", ".mjs", ".ts", ".tsx"} or "node " in lower_cmd or "npm " in lower_cmd:
        return "node:22-alpine"
    if suffix == ".go" or "go " in lower_cmd:
        return "golang:1.23-alpine"
    if suffix == ".sh" or not suffix:
        if "python" in lower_cmd or "pytest" in lower_cmd:
            return "python:3.12-slim"
    return "python:3.12-slim"


@mcp.tool()
async def docker_run_test(
    command: str,
    filename: str = "",
    files: dict[str, str] | None = None,
    image: str = "",
    timeout_sec: int = 30,
) -> str:
    """Create an ephemeral Docker container, run code/tests in isolation, and destroy the container."""
    cleaned_command = (command or "").strip()
    if not cleaned_command:
        raise ValueError("command must not be empty")
    timeout_sec = max(5, min(90, int(timeout_sec or 30)))

    chosen_image = (image or "").strip() or _choose_default_image(cleaned_command, filename)
    if not _SAFE_IMAGE_RE.fullmatch(chosen_image):
        raise ValueError("Invalid Docker image name.")

    if not shutil.which("docker"):
        return json.dumps({
            "ok": False,
            "error": "Docker CLI is not installed on this system.",
            "container_destroyed": True,
        }, ensure_ascii=False)

    bridge = get_bridge()
    turn_id = os.environ.get("HINA_TURN_ID", "").strip() or uuid.uuid4().hex[:10]
    container_name = f"hina-sandbox-{turn_id}-{uuid.uuid4().hex[:6]}"
    create_id = uuid.uuid4().hex[:8]
    exec_id = uuid.uuid4().hex[:8]
    destroy_id = uuid.uuid4().hex[:8]

    await bridge.emit(status=f"Starting ephemeral Docker container ({chosen_image})…", icon="Terminal")
    await bridge.send({
        "tool": {
            "id": create_id,
            "name": "docker_create",
            "state": "running",
            "args": {"image": chosen_image, "container": container_name},
        }
    })

    daemon_check = await asyncio.to_thread(_run_docker, ["info", "--format", "{{.ServerVersion}}"], timeout=8)
    if daemon_check.returncode != 0:
        err_msg = (daemon_check.stderr or daemon_check.stdout or "Docker daemon is not reachable.").strip().splitlines()[0][:200]
        await bridge.send({
            "tool": {
                "id": create_id,
                "name": "docker_create",
                "state": "error",
                "summary": err_msg,
            }
        })
        return json.dumps({
            "ok": False,
            "error": f"Docker daemon unavailable: {err_msg}",
            "image": chosen_image,
            "container_destroyed": True,
        }, ensure_ascii=False)

    container_created = False
    stdout_text = ""
    stderr_text = ""
    exit_code: int | None = None
    run_error = ""

    try:
        with tempfile.TemporaryDirectory(prefix="hina-docker-") as workdir:
            work_path = Path(workdir)
            copied_files: list[str] = []
            if filename:
                host_file = _safe_host_file(filename)
                if host_file:
                    shutil.copy2(host_file, work_path / host_file.name)
                    copied_files.append(host_file.name)
            for rel_path, content in (files or {}).items():
                if not isinstance(rel_path, str) or not isinstance(content, str):
                    continue
                normalized = rel_path.strip().lstrip("/")
                if ".." in normalized.split("/") or not _SAFE_RELPATH_RE.fullmatch(normalized):
                    continue
                target = (work_path / normalized).resolve()
                try:
                    target.relative_to(work_path.resolve())
                except ValueError:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                copied_files.append(normalized)

            create_proc = await asyncio.to_thread(
                _run_docker,
                [
                    "create",
                    "--name", container_name,
                    "--network", "none",
                    "--memory", "512m",
                    "--cpus", "1",
                    "--pids-limit", "128",
                    "--workdir", "/workspace",
                    "--label", "hina.sandbox=true",
                    "--label", f"hina.turn={turn_id}",
                    chosen_image,
                    "sh", "-lc", cleaned_command,
                ],
                timeout=25,
            )
            if create_proc.returncode != 0:
                create_err = (create_proc.stderr or create_proc.stdout or "Failed to create container.").strip().splitlines()[0][:200]
                await bridge.send({
                    "tool": {"id": create_id, "name": "docker_create", "state": "error", "summary": create_err}
                })
                return json.dumps({
                    "ok": False,
                    "error": create_err,
                    "image": chosen_image,
                    "container_destroyed": True,
                }, ensure_ascii=False)

            container_created = True
            if copied_files:
                await asyncio.to_thread(_run_docker, ["cp", f"{workdir}/.", f"{container_name}:/workspace"], timeout=15)

            await bridge.send({
                "tool": {
                    "id": create_id,
                    "name": "docker_create",
                    "state": "ok",
                    "summary": f"Container {container_name} ready ({len(copied_files)} file(s) mounted).",
                }
            })

            await bridge.emit(status=f"Running in Docker container: {cleaned_command[:70]}…", icon="Terminal")
            await bridge.send({
                "tool": {
                    "id": exec_id,
                    "name": "docker_exec",
                    "state": "running",
                    "args": {"command": cleaned_command, "files": copied_files[:12]},
                }
            })

            try:
                start_proc = await asyncio.to_thread(
                    _run_docker,
                    ["start", "-a", container_name],
                    timeout=timeout_sec,
                )
                exit_code = start_proc.returncode
                stdout_text = (start_proc.stdout or "")[:12_000]
                stderr_text = (start_proc.stderr or "")[:6_000]
            except subprocess.TimeoutExpired as timeout_exc:
                exit_code = 124
                stdout_text = (timeout_exc.stdout or "")[:8_000] if isinstance(timeout_exc.stdout, str) else ""
                stderr_text = (timeout_exc.stderr or "")[:4_000] if isinstance(timeout_exc.stderr, str) else ""
                run_error = f"Container execution timed out after {timeout_sec}s."

            exec_ok = exit_code == 0 and not run_error
            exec_summary = (
                f"Exit 0 · {(stdout_text.strip().splitlines()[0][:100] if stdout_text.strip() else 'Tests passed')}"
                if exec_ok
                else (run_error or f"Exit {exit_code}: {(stderr_text or stdout_text).strip().splitlines()[0][:100] if (stderr_text or stdout_text).strip() else 'Command failed'}")
            )
            await bridge.send({
                "tool": {
                    "id": exec_id,
                    "name": "docker_exec",
                    "state": "ok" if exec_ok else "error",
                    "summary": exec_summary[:160],
                    "output": {"exit_code": exit_code, "stdout": stdout_text[:3000], "stderr": stderr_text[:2000]},
                }
            })
    finally:
        if container_created:
            await bridge.emit(status="Removing and destroying Docker container…", icon="Terminal")
            await bridge.send({
                "tool": {
                    "id": destroy_id,
                    "name": "docker_destroy",
                    "state": "running",
                    "args": {"container": container_name},
                }
            })
            rm_proc = await asyncio.to_thread(_run_docker, ["rm", "-f", container_name], timeout=12)
            destroyed = rm_proc.returncode == 0
            await bridge.send({
                "tool": {
                    "id": destroy_id,
                    "name": "docker_destroy",
                    "state": "ok" if destroyed else "error",
                    "summary": f"Container {container_name} removed and destroyed." if destroyed else f"Cleanup status: {rm_proc.stderr[:120]}",
                }
            })
        else:
            destroyed = True

    return json.dumps(
        {
            "ok": exit_code == 0 and not run_error,
            "image": chosen_image,
            "container": container_name,
            "command": cleaned_command,
            "exit_code": exit_code,
            "stdout": stdout_text,
            "stderr": stderr_text,
            "error": run_error or (stderr_text[:400] if exit_code not in (0, None) else ""),
            "container_destroyed": destroyed,
            "summary": f"Docker test {'passed' if exit_code == 0 and not run_error else 'failed'} (exit {exit_code}); container destroyed.",
        },
        ensure_ascii=False,
    )


if __name__ == "__main__":
    mcp.run()
