"""Focused Hina workflow handlers with injectable runtime dependencies."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

async def _run_multifile_project_turn(user_text: str, tool_to_session: Dict[str, Any], *, dependencies: Mapping[str, Any]) -> bool:
    """Generate a multi-file project via Mode.CODE_FILES, save all files, verify them in the workspace, and ZIP them."""
    Format = dependencies['Format']
    Mode = dependencies['Mode']
    Path = dependencies['Path']
    _TURN_SESSION_ID = dependencies['_TURN_SESSION_ID']
    _TURN_THINKING = dependencies['_TURN_THINKING']
    _call_registry_async = dependencies['_call_registry_async']
    _extract_mcp_text = dependencies['_extract_mcp_text']
    _parse_tool_payload = dependencies['_parse_tool_payload']
    _remove_unverified_output = dependencies['_remove_unverified_output']
    _save_turn_state = dependencies['_save_turn_state']
    _verify_created_file = dependencies['_verify_created_file']
    asyncio = dependencies['asyncio']
    bridge = dependencies['bridge']
    datetime = dependencies['datetime']
    parse_code_files = dependencies['parse_code_files']
    re = dependencies['re']
    shlex = dependencies['shlex']
    uuid = dependencies['uuid']
    file_session = tool_to_session.get("create_file")
    zip_session = tool_to_session.get("create_zip")
    docker_session = tool_to_session.get("docker_session_exec")
    if not file_session or not zip_session or not docker_session:
        return False

    folder_seed = re.sub(
        r"^\s*(?:please\s+)?(?:make|create|build|develop|implement|generate|write|design)\s+(?:(?:me|a|an|the)\s+)*",
        "",
        user_text,
        flags=re.I,
    )
    project_dir = re.sub(r"[^a-z0-9]+", "-", folder_seed.casefold()).strip("-")[:36] or "project"

    await bridge.emit(status="Designing multi-file project architecture…", icon="Brain")
    gen = await _call_registry_async(
        prompt=(
            "Build a complete, production-quality multi-file project for the user's request. "
            "Include separate files (e.g., index.html, styles.css, app.js, or Python modules + tests) "
            "with clean relative references between them."
        ),
        query=user_text,
        mode=Mode.CODE_FILES,
        fmt=Format.TEXT,
        max_tokens=16384,
    )
    files_map = parse_code_files(gen.text) if gen.ok else None
    if not files_map:
        return False

    saved_names: List[str] = []
    failed_files: List[str] = []
    html_preview_content = ""
    docker_files: Dict[str, str] = {}
    for raw_name, content in list(files_map.items())[:12]:
        relative_name = str(raw_name or "").strip().replace("\\", "/")
        path_parts = relative_name.split("/")
        workspace_name = f"{project_dir}/{relative_name}"
        if (
            not relative_name
            or len(path_parts) > 8
            or any(part in {"", ".", ".."} for part in path_parts)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,120}", workspace_name)
            or ".." in path_parts
            or not content.strip()
        ):
            failed_files.append(str(raw_name or "(unnamed file)")[:120])
            continue
        call_id = uuid.uuid4().hex[:8]
        await bridge.send({"tool": {"id": call_id, "name": "create_file", "state": "running", "args": {"filename": workspace_name}}})
        try:
            res = await asyncio.wait_for(
                file_session.call_tool("create_file", {"filename": workspace_name, "content": content, "encoding": "text"}),
                timeout=25,
            )
            if getattr(res, "isError", False):
                failed_files.append(workspace_name)
                await bridge.send({"tool": {"id": call_id, "name": "create_file", "state": "error", "summary": f"Failed to save {workspace_name}"}})
                continue
            saved_names.append(workspace_name)
            docker_files[workspace_name] = content
            if Path(relative_name).name.lower() in {"index.html", "app.html"} and not html_preview_content:
                html_preview_content = content
            await bridge.send({"tool": {"id": call_id, "name": "create_file", "state": "ok", "summary": f"Saved {workspace_name}"}})
        except Exception as err:
            failed_files.append(workspace_name)
            await bridge.send({"tool": {"id": call_id, "name": "create_file", "state": "error", "summary": str(err)[:120]}})

    if not saved_names:
        return False

    if html_preview_content:
        await bridge.emit(artifact={
            "id": f"html-{uuid.uuid4().hex[:10]}",
            "title": "Project Preview (index.html)",
            "kind": "html",
            "language": "html",
            "content": html_preview_content,
        })

    py_files = [Path(n).relative_to(project_dir).as_posix() for n in saved_names if n.endswith(".py")]
    if docker_session:
        test_files = [name for name in py_files if Path(name).name.startswith("test_")]
        quoted_files = " ".join(shlex.quote(name) for name in py_files)
        workspace_paths = list(saved_names)
        file_checks = " && ".join(f"test -s {shlex.quote(name)}" for name in workspace_paths)
        cmd = file_checks
        if py_files:
            cmd += f" && cd {shlex.quote(project_dir)} && python3 -m py_compile {quoted_files}"
        if test_files:
            cmd += " && python3 -m unittest discover -v"
        await bridge.emit(status="Checking the generated files in Hina’s workspace…", icon="Terminal")
        try:
            test_result = await asyncio.wait_for(
                docker_session.call_tool("docker_session_exec", {
                    "command": cmd,
                    "session_id": _TURN_SESSION_ID.get(),
                    "files": docker_files,
                }),
                timeout=35,
            )
            test_raw = _extract_mcp_text(test_result)
            test_data = _parse_tool_payload(test_raw)
            staged_files = test_data.get("staged_files", []) if isinstance(test_data, dict) else []
            staged_paths = {str(name).strip("/") for name in staged_files} if isinstance(staged_files, list) else set()
            test_ok = (
                not getattr(test_result, "isError", False)
                and isinstance(test_data, dict)
                and test_data.get("ok") is True
                and set(workspace_paths).issubset(staged_paths)
            )
            test_output = test_data if isinstance(test_data, dict) else {}
            test_count = None
            if test_files:
                unit_test_log = "\n".join(str(test_output.get(key) or "") for key in ("stdout", "stderr"))
                test_count = re.search(r"\bRan\s+(\d+)\s+tests?\b", unit_test_log)
                test_ok = test_ok and bool(test_count) and int(test_count.group(1)) > 0
            test_summary = str(
                test_output.get("error")
                or test_output.get("stdout")
                or test_output.get("stderr")
                or f"Verified {len(saved_names)} file(s) in /workspace/{project_dir}."
            ).strip()[:220]
            if test_files and test_ok and test_count:
                test_summary = f"Ran {test_count.group(1)} Python unit test(s)."
            elif test_files and not test_ok and not test_output.get("error"):
                test_summary = "The project did not report a passing Python unit test run."
            workspace_observation = {
                "tool": "docker_session_exec",
                "purpose": "Stage and verify the generated project in Hina’s workspace.",
                "ok": bool(test_ok),
                "summary": test_summary,
                "staged_files": staged_files if isinstance(staged_files, list) else [],
                "output": {
                    "cwd": str(test_data.get("cwd") or "/workspace") if isinstance(test_data, dict) else "/workspace",
                    "command": cmd,
                    "exit_code": test_data.get("exit_code") if isinstance(test_data, dict) else None,
                    "stdout": str(test_data.get("stdout") or "") if isinstance(test_data, dict) else "",
                    "stderr": str(test_data.get("stderr") or "") if isinstance(test_data, dict) else "",
                    "staged_files": staged_files if isinstance(staged_files, list) else [],
                },
            }
            if not test_ok:
                _save_turn_state(
                    _TURN_SESSION_ID.get(),
                    {
                        "timestamp": datetime.now().isoformat(),
                        "user_request": user_text,
                        "task_summary": f"Create the {project_dir} project",
                        "scope": {"objective": user_text[:240]},
                        "attachments": [],
                        "workspace_files": [],
                        "thinking": _TURN_THINKING.get(),
                        "workspace": "Hina shared workspace",
                        "plan": [{"tool": "docker_session_exec", "purpose": f"Verify generated files in /workspace/{project_dir}"}],
                        "step_results": [{"id": "workspace_project_check", "tool": "docker_session_exec", "status": "failed", "result": test_summary}],
                        "observations": [workspace_observation],
                        "critic_review": {"passed": False, "reason": "Workspace verification did not pass."},
                    },
                )
                file_links = "\n".join(f"- `{Path(name).relative_to(project_dir).as_posix()}`" for name in saved_names)
                detail = str(test_output.get("error") or test_output.get("stderr") or test_output.get("stdout") or "The workspace check did not return verified success.")[:600]
                await bridge.emit(
                    text=f"I created the project files, but could not verify them in Hina’s workspace, so I did not package them as complete.\n\n**Check result:** {detail}\n\n**Created files:**\n{file_links}",
                    done=True,
                )
                return True
        except asyncio.CancelledError:
            raise
        except Exception as error:
            failure_summary = f"Workspace verification failed: {str(error).splitlines()[0][:160]}"
            workspace_observation = {
                "tool": "docker_session_exec",
                "purpose": "Stage and verify the generated project in Hina’s workspace.",
                "ok": False,
                "summary": failure_summary,
                "output": {"cwd": "/workspace", "command": cmd, "stderr": str(error)[:500]},
            }
            _save_turn_state(
                _TURN_SESSION_ID.get(),
                {
                    "timestamp": datetime.now().isoformat(),
                    "user_request": user_text,
                    "task_summary": f"Create the {project_dir} project",
                    "scope": {"objective": user_text[:240]},
                    "attachments": [],
                    "workspace_files": [],
                    "thinking": _TURN_THINKING.get(),
                    "workspace": "Hina shared workspace",
                    "plan": [{"tool": "docker_session_exec", "purpose": f"Verify generated files in /workspace/{project_dir}"}],
                    "step_results": [{"id": "workspace_project_check", "tool": "docker_session_exec", "status": "failed", "result": failure_summary}],
                    "observations": [workspace_observation],
                    "critic_review": {"passed": False, "reason": "Workspace verification failed."},
                },
            )
            file_links = "\n".join(f"- `{Path(name).relative_to(project_dir).as_posix()}`" for name in saved_names)
            await bridge.emit(
                text=f"I created the project files, but couldn’t verify them in Hina’s workspace, so I did not package them as complete.\n\n**Created files:**\n{file_links}",
                done=True,
            )
            return True

    if failed_files:
        failed_list = ", ".join(f"`{name}`" for name in failed_files[:6])
        _save_turn_state(
            _TURN_SESSION_ID.get(),
            {
                "timestamp": datetime.now().isoformat(),
                "user_request": user_text,
                "task_summary": f"Create the {project_dir} project",
                "scope": {"objective": user_text[:240]},
                "attachments": [],
                "workspace_files": workspace_paths,
                "thinking": _TURN_THINKING.get(),
                "workspace": "Hina shared workspace",
                "plan": [{"tool": "docker_session_exec", "purpose": f"Verify generated files in /workspace/{project_dir}"}],
                "step_results": [{"id": "workspace_project_check", "tool": "docker_session_exec", "status": "failed", "result": "Some generated files could not be saved."}],
                "observations": [workspace_observation] if workspace_observation else [],
                "critic_review": {"passed": False, "reason": "Some generated files were not saved, so the project archive was not created."},
            },
        )
        await bridge.emit(
            text=f"I verified the saved files in Hina’s workspace, but {len(failed_files)} generated file(s) could not be saved ({failed_list}). I left the project unpackaged because it would be incomplete.",
            done=True,
        )
        return True

    slug = re.sub(r"[^a-z0-9]+", "-", user_text.casefold()).strip("-")[:32] or "project"
    zip_name = f"{slug}-{datetime.now().strftime('%H%M%S')}.zip"
    zip_id = uuid.uuid4().hex[:8]
    await bridge.send({"tool": {"id": zip_id, "name": "create_zip", "state": "running", "args": {"filename": zip_name, "files": saved_names}}})
    try:
        zres = await asyncio.wait_for(
            zip_session.call_tool("create_zip", {"filename": zip_name, "files": saved_names}),
            timeout=25,
        )
        zraw = _extract_mcp_text(zres)
        zdata = _parse_tool_payload(zraw) or {}
        if getattr(zres, "isError", False) or not zdata.get("download_url"):
            raise RuntimeError("ZIP creation failed.")
        zip_verification = await _verify_created_file(tool_to_session.get("inspect_file"), zip_name, user_text)
        if not zip_verification.get("ok"):
            _remove_unverified_output(zip_name)
            raise RuntimeError(str(zip_verification.get("reason") or "The project ZIP did not pass verification."))
        await bridge.send({"tool": {"id": zip_id, "name": "create_zip", "state": "ok", "summary": f"Bundled {len(saved_names)} files into {zip_name}"}})
        _save_turn_state(
            _TURN_SESSION_ID.get(),
            {
                "timestamp": datetime.now().isoformat(),
                "user_request": user_text,
                "task_summary": f"Created the {project_dir} project",
                "scope": {"objective": user_text[:240], "in_scope": ["Create project files", "Verify them in the workspace", "Package them for download"]},
                "attachments": [],
                "workspace_files": workspace_paths,
                "thinking": _TURN_THINKING.get(),
                "workspace": "Hina shared workspace",
                "plan": [{"tool": "docker_session_exec", "purpose": f"Verify generated files in /workspace/{project_dir}"}],
                "step_results": [{"id": "workspace_project_check", "tool": "docker_session_exec", "status": "complete", "result": workspace_observation.get("summary", "Verified generated project files.")}],
                "observations": [workspace_observation] if workspace_observation else [],
                "critic_review": {"passed": True, "reason": "Project files were confirmed in the active workspace and output archive was inspected."},
            },
        )
        file_bullets = "\n".join(f"- `{Path(n).relative_to(project_dir).as_posix()}`" for n in saved_names)
        await bridge.emit(
            text=(
                f"Created **{len(saved_names)} project files** in Hina’s workspace at `/workspace/{project_dir}/` and bundled them into a ZIP archive:\n\n"
                f"- [Download {zip_name}]({zdata['download_url']})\n\n"
                f"**Included files:**\n{file_bullets}"
            ),
            done=True,
        )
        return True
    except Exception as err:
        await bridge.send({"tool": {"id": zip_id, "name": "create_zip", "state": "error", "summary": str(err)[:120]}})
        return False

