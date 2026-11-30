"""Turn entry points: resolve conversation context and dispatch the agent."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

async def run_agent_turn(user_text: str, session_id: str='', thinking: bool=False, attachments: Optional[List[str]]=None, turn_id: str='', *, dependencies: Mapping[str, Any]) -> None:
    Path = dependencies['Path']
    _TURN_ATTACHMENTS = dependencies['_TURN_ATTACHMENTS']
    _TURN_CONTEXT_DETAILS = dependencies['_TURN_CONTEXT_DETAILS']
    _TURN_ID = dependencies['_TURN_ID']
    _TURN_IMAGE_URLS = dependencies['_TURN_IMAGE_URLS']
    _TURN_MEMORY_CONTEXT = dependencies['_TURN_MEMORY_CONTEXT']
    _TURN_RESOLVED_REQUEST = dependencies['_TURN_RESOLVED_REQUEST']
    _TURN_SESSION_FILES = dependencies['_TURN_SESSION_FILES']
    _TURN_SESSION_ID = dependencies['_TURN_SESSION_ID']
    _TURN_SKILL_CONTEXT = dependencies['_TURN_SKILL_CONTEXT']
    _TURN_THINKING = dependencies['_TURN_THINKING']
    _TURN_USER_TEXT = dependencies['_TURN_USER_TEXT']
    _attached_image_urls = dependencies['_attached_image_urls']
    _is_file_tool_request = dependencies['_is_file_tool_request']
    _is_workspace_task_request = dependencies['_is_workspace_task_request']
    _load_turn_state = dependencies['_load_turn_state']
    _workspace_files_from_state = dependencies['_workspace_files_from_state']
    asyncio = dependencies['asyncio']
    bridge = dependencies['bridge']
    format_context = dependencies['format_context']
    is_retry_followup = dependencies['is_retry_followup']
    is_workspace_followup = dependencies['is_workspace_followup']
    re = dependencies['re']
    recent_turns = dependencies['recent_turns']
    resolve_contextual_followup = dependencies['resolve_contextual_followup']
    clean_attachments = [str(a).strip() for a in (attachments or []) if isinstance(a, str) and a.strip()][:10]
    user_token = _TURN_USER_TEXT.set(user_text)
    thinking_token = _TURN_THINKING.set(bool(thinking))
    attach_token = _TURN_ATTACHMENTS.set(clean_attachments)
    attached_images = await asyncio.to_thread(_attached_image_urls, clean_attachments)
    image_token = _TURN_IMAGE_URLS.set(attached_images)
    safe_session_id = (session_id or "legacy-session")[:80]
    session_token = _TURN_SESSION_ID.set(safe_session_id)
    turn_token = _TURN_ID.set((turn_id or "")[:120])
    bridge.set_turn(turn_id)
    recent = await asyncio.to_thread(recent_turns, 8, safe_session_id)
    resolution = resolve_contextual_followup(user_text, recent)
    prior_state = await asyncio.to_thread(_load_turn_state, safe_session_id)
    retry_requested = is_retry_followup(user_text)
    prior_files = _workspace_files_from_state(prior_state)
    context_details = resolution.get("context") if isinstance(resolution.get("context"), dict) else {}
    if retry_requested and prior_state:
        saved_request = str(prior_state.get("user_request") or prior_state.get("task_summary") or "").strip()
        if saved_request:
            failures = []
            for item in (prior_state.get("observations") or []):
                if isinstance(item, dict) and not item.get("ok"):
                    detail = str(item.get("error") or item.get("summary") or "").strip()
                    if detail:
                        failures.append(f"{str(item.get('tool') or 'workspace step')}: {detail[:220]}")
            for item in (prior_state.get("step_results") or []):
                if isinstance(item, dict) and item.get("status") == "failed":
                    failures.append(f"{str(item.get('tool') or 'step')}: {str(item.get('result') or '').strip()[:180]}")
            failures = list(dict.fromkeys(failures))[:4]
            base_req = (
                f"Retry the previous task. Current instruction: {user_text}\n"
                f"Previous user request: {saved_request}\n"
                f"Previous task summary: {str(prior_state.get('task_summary') or '')[:240]}\n"
                f"Prior failed steps (claims to recheck): {failures or ['No failure details were saved; inspect the current workspace first.']}\n"
                f"Current workspace file candidates from prior verified listings: {prior_files[:8]}\n"
                "Continue from the existing /workspace, inspect actual files and command output, fix the failed part, then rerun the relevant verification. Do not ask what to retry."
            )
            resolution = {
                "matched": True,
                "request": base_req,
                "context": {
                    "source": "recent_turn",
                    "topic": str(prior_state.get("task_summary") or saved_request)[:240],
                    "previous_user_request": saved_request[:1000],
                    "referenced_files": prior_files[:8],
                    "source_kind": "saved_turn_state",
                },
                "status": "Resuming the previous task and checking its actual result…",
            }
            context_details = resolution["context"]
    if not clean_attachments and resolution.get("matched") and isinstance(context_details, dict):
        prior_files = list(dict.fromkeys([*prior_files, *(context_details.get("referenced_files") or [])]))[:10]
    # Keep task text and workspace evidence separate. The model receives the
    # current instruction as the request, with prior task state in a typed context.
    previous_request = (
        str((resolution.get("context") or {}).get("previous_user_request") or "")
        if isinstance(resolution.get("context"), dict) else ""
    )
    prior_tools = [
        str(obs.get("tool")) for obs in (prior_state.get("observations") or [])
        if isinstance(obs, dict) and obs.get("tool")
    ]
    wants_workspace = bool(
        clean_attachments
        or retry_requested
        or re.search(r"\b[\w.-]+\.(?:txt|md|pdf|zip|docx?|xlsx?|pptx?|csv|json|py|js|ts|tsx|jsx|html?|css|ya?ml|sql|sh)\b", user_text, re.I)
        or _is_file_tool_request(user_text)
        or _is_workspace_task_request(user_text)
        or (resolution.get("matched") and (
            _is_workspace_task_request(previous_request)
            or any(tool.startswith("docker_") for tool in prior_tools)
        ))
    )
    workspace_active = bool(
        clean_attachments
        or re.search(r"\b[\w.-]+\.(?:txt|md|pdf|zip|docx?|xlsx?|pptx?|csv|json|py|js|ts|tsx|jsx|html?|css|ya?ml|sql|sh)\b", user_text, re.I)
        or is_workspace_followup(user_text)
        or _is_workspace_task_request(user_text)
        or ((resolution.get("matched") or retry_requested) and (
            _is_workspace_task_request(previous_request)
            or prior_files
            or any(tool.startswith("docker_") for tool in prior_tools)
        ))
    )
    base_req = user_text if clean_attachments else str(resolution.get("request") or user_text)
    if clean_attachments:
        relevant_session_files = list(dict.fromkeys(clean_attachments))[:10]
    elif wants_workspace and (
        resolution.get("matched")
        or retry_requested
        or any(Path(name).name.casefold() in user_text.casefold() for name in prior_files)
    ):
        relevant_session_files = list(dict.fromkeys(prior_files))[:10]
    else:
        relevant_session_files = []

    if workspace_active:
        scope = prior_state.get("scope") if isinstance(prior_state.get("scope"), dict) else {}
        active_task = (
            str(prior_state.get("task_summary") or previous_request or user_text)[:500]
            if resolution.get("matched") or retry_requested else user_text[:500]
        )
        evidence = []
        saved_observations = prior_state.get("observations") if isinstance(prior_state.get("observations"), list) else []
        for item in saved_observations:
            if not isinstance(item, dict) or item.get("tool") not in {"docker_session_exec", "docker_run_test"}:
                continue
            output = item.get("output") if isinstance(item.get("output"), dict) else {}
            evidence.append({
                "ok": bool(item.get("ok")),
                "purpose": str(item.get("purpose") or "")[:120],
                "command": str(output.get("command") or "")[:240],
                "exit_code": output.get("exit_code"),
                "stdout": str(output.get("stdout") or "")[-500:],
                "stderr": str(output.get("stderr") or item.get("error") or "")[-500:],
            })
        context_details = dict(context_details)
        context_details.update({
            "workspace_active": True,
            "active_task": active_task,
            "task_scope": scope if resolution.get("matched") or retry_requested else {},
            "workspace": {
            "runtime": "bubblewrap host sandbox",
                "root": "/workspace",
                "files": relevant_session_files or prior_files[:10],
            },
            "workspace_evidence": evidence[-4:],
        })
        # Assistant prose is not evidence of workspace state; actual tool
        # observations above are the only prior results passed to the planner.
        context_details.pop("previous_answer", None)
        if resolution.get("matched") or retry_requested:
            prior_objective = str(
                prior_state.get("user_request") or previous_request or prior_state.get("task_summary") or active_task
            ).strip()
            base_req = f"{user_text}\nActive workspace task: {prior_objective[:700]}"
        else:
            base_req = user_text

    request_token = _TURN_RESOLVED_REQUEST.set(base_req)
    context_token = _TURN_CONTEXT_DETAILS.set(context_details if isinstance(context_details, dict) else {})
    session_files_token = _TURN_SESSION_FILES.set(relevant_session_files)

    contextual_followup = bool(resolution.get("matched") or retry_requested)
    mem_text = await asyncio.to_thread(
        format_context,
        user_text,
        safe_session_id,
        include_recent=contextual_followup and not retry_requested and not workspace_active,
        include_memories=True,
        include_relevant_history=True,
    )
    memory_token = _TURN_MEMORY_CONTEXT.set(mem_text)
    skill_token = _TURN_SKILL_CONTEXT.set("")
    try:
        await _run_agent_turn(user_text, dependencies=dependencies)
    finally:
        _TURN_SKILL_CONTEXT.reset(skill_token)
        _TURN_MEMORY_CONTEXT.reset(memory_token)
        _TURN_ID.reset(turn_token)
        _TURN_SESSION_FILES.reset(session_files_token)
        _TURN_CONTEXT_DETAILS.reset(context_token)
        _TURN_RESOLVED_REQUEST.reset(request_token)
        _TURN_SESSION_ID.reset(session_token)
        _TURN_USER_TEXT.reset(user_token)
        _TURN_THINKING.reset(thinking_token)
        _TURN_ATTACHMENTS.reset(attach_token)
        _TURN_IMAGE_URLS.reset(image_token)

async def _run_agent_turn(user_text: str, *, dependencies: Mapping[str, Any]):
    AsyncExitStack = dependencies['AsyncExitStack']
    BASE_DIR = dependencies['BASE_DIR']
    Path = dependencies['Path']
    _TRIVIAL_GREETING_RE = dependencies['_TRIVIAL_GREETING_RE']
    _TURN_ATTACHMENTS = dependencies['_TURN_ATTACHMENTS']
    _TURN_CONTEXT_DETAILS = dependencies['_TURN_CONTEXT_DETAILS']
    _TURN_RESOLVED_REQUEST = dependencies['_TURN_RESOLVED_REQUEST']
    _TURN_SESSION_FILES = dependencies['_TURN_SESSION_FILES']
    _TURN_SESSION_ID = dependencies['_TURN_SESSION_ID']
    _TURN_SKILL_CONTEXT = dependencies['_TURN_SKILL_CONTEXT']
    _TURN_THINKING = dependencies['_TURN_THINKING']
    _connect_mcp_server = dependencies['_connect_mcp_server']
    _extract_mcp_text = dependencies['_extract_mcp_text']
    _is_multifile_project_request = dependencies['_is_multifile_project_request']
    _is_workspace_task_request = dependencies['_is_workspace_task_request']
    _likely_mcp_servers = dependencies['_likely_mcp_servers']
    _parse_tool_payload = dependencies['_parse_tool_payload']
    _read_mcp_server_entries = dependencies['_read_mcp_server_entries']
    _run_direct_mcp_turn = dependencies['_run_direct_mcp_turn']
    _run_multifile_project_turn = dependencies['_run_multifile_project_turn']
    _run_planned_agent_turn = dependencies['_run_planned_agent_turn']
    _run_research_file_turn = dependencies['_run_research_file_turn']
    asyncio = dependencies['asyncio']
    bridge = dependencies['bridge']
    infer_research_file_query = dependencies['infer_research_file_query']
    is_web_search_followup = dependencies['is_web_search_followup']
    load_mcp_servers = dependencies['load_mcp_servers']
    load_skill = dependencies['load_skill']
    logger = dependencies['logger']
    parse_direct_mcp_mention = dependencies['parse_direct_mcp_mention']
    re = dependencies['re']
    render_skill_playbooks = dependencies['render_skill_playbooks']
    uuid = dependencies['uuid']
    print(f"\n[Frontend Query]: {user_text}")
    server_entries = _read_mcp_server_entries()
    direct_request = parse_direct_mcp_mention(user_text, server_entries)
    if direct_request and _TURN_ATTACHMENTS.get():
        # Attachments must pass through the same staging and workspace inspection
        # path even when the message begins with a direct-tool mention.
        user_text = re.sub(r"^\s*@[a-z0-9_-]+\s*", "", user_text, count=1, flags=re.I).strip()
        resolved_text = _TURN_RESOLVED_REQUEST.get()
        if resolved_text:
            _TURN_RESOLVED_REQUEST.set(re.sub(r"^\s*@[a-z0-9_-]+\s*", "", resolved_text, count=1, flags=re.I).strip())
        direct_request = None
    if is_web_search_followup(user_text) and not _TURN_CONTEXT_DETAILS.get().get("source"):
        await bridge.emit(text="What topic would you like me to search for?", done=True)
        return

    try:
        if direct_request:
            direct_server, direct_query = direct_request
            context_details = _TURN_CONTEXT_DETAILS.get()
            if (
                direct_server == "web-research"
                and is_web_search_followup(direct_query)
                and context_details.get("source") == "recent_turn"
                and str(context_details.get("topic") or "").strip()
            ):
                direct_request = (direct_server, str(context_details["topic"]).strip())
            skill = load_skill(direct_request[0], server_entries.get(direct_request[0]))
            if skill:
                _TURN_SKILL_CONTEXT.set(render_skill_playbooks([skill], {skill.server: list(skill.required_tools)}))
            if direct_request[0] == "web-research":
                file_query = infer_research_file_query(user_text)
                if file_query:
                    await _run_research_file_turn(file_query, user_text)
                    return
            await _run_direct_mcp_turn(*direct_request, server_entries)
            return

        thinking_on = _TURN_THINKING.get()
        attachments = _TURN_ATTACHMENTS.get()
        session_files = _TURN_SESSION_FILES.get()
        if _TRIVIAL_GREETING_RE.fullmatch(user_text or "") and not attachments and not thinking_on:
            await bridge.emit(text="I'm here. What can I help you with?", done=True)
            return

        await bridge.emit(status="Planning next steps…", icon="Brain")
        mcp_servers = load_mcp_servers()
        async with AsyncExitStack() as stack:
            configured_servers = [name for name in mcp_servers if name != "hina-ui"]
            server_names = _likely_mcp_servers(user_text, configured_servers, _TURN_CONTEXT_DETAILS.get())
            if (
                thinking_on or attachments or session_files or _is_multifile_project_request(user_text)
                or _is_workspace_task_request(user_text)
                or _TURN_CONTEXT_DETAILS.get().get("workspace_active")
            ):
                if "docker-sandbox" in configured_servers and "docker-sandbox" not in server_names:
                    server_names.append("docker-sandbox")
            preloaded_skills = []
            for name in server_names:
                skill = load_skill(name, server_entries.get(name))
                if skill:
                    preloaded_skills.append(skill)
            connection_results = []
            for name in server_names:
                try:
                    connection_results.append(await _connect_mcp_server(name, mcp_servers[name]))
                except asyncio.CancelledError:
                    raise
                except Exception as connection_error:
                    connection_results.append(connection_error)
            tool_to_session: Dict[str, ClientSession] = {}
            tool_to_server: Dict[str, str] = {}
            tool_schemas: List[Dict[str, Any]] = []
            connection_errors: Dict[str, str] = {}

            for server_name, connection in zip(server_names, connection_results):
                if isinstance(connection, asyncio.CancelledError):
                    raise connection
                if isinstance(connection, BaseException):
                    logger.warning("MCP server %s could not connect: %s", server_name, connection)
                    ui_config = server_entries.get(server_name, {}).get("ui", {})
                    label = ui_config.get("label") if isinstance(ui_config, dict) else None
                    connection_errors[server_name] = str(label or server_name)
                    continue
                _, server_stack, session, listed = connection
                stack.push_async_exit(server_stack.__aexit__)
                for tool in listed.tools:
                    if tool.name == "ui_send" or tool.name in tool_to_session:
                        continue
                    tool_to_session[tool.name] = session
                    tool_to_server[tool.name] = server_name
                    tool_schemas.append({
                        "name": tool.name,
                        "description": f"[{server_name}] {tool.description or ''}".strip(),
                        "parameters": (
                            getattr(tool, "input_schema", None)
                            or getattr(tool, "inputSchema", None)
                            or {"type": "object", "properties": {}}
                        ),
                    })

            # If the user refers to a file from an earlier turn, restore the
            # original upload/output into the persistent workspace when it is
            # still available in app storage. This avoids relying on a stale
            # container and never copies a file from an arbitrary host path.
            workspace_source_files = list(attachments)
            if not workspace_source_files and session_files:
                stored_roots = [BASE_DIR / "outputs", BASE_DIR / "uploads"]
                for prior_name in session_files[:10]:
                    basename = Path(prior_name).name
                    for root in stored_roots:
                        try:
                            resolved_root = root.resolve()
                            candidate = (resolved_root / basename).resolve()
                            candidate.relative_to(resolved_root)
                        except (OSError, ValueError):
                            continue
                        if candidate.is_file():
                            workspace_source_files.append(basename)
                            break

            if workspace_source_files:
                stage_id = uuid.uuid4().hex[:8]
                if "docker_stage_files" not in tool_to_session:
                    reason = "The file is saved, but Hina's workspace connection is unavailable, so I could not place it in `/workspace`."
                    await bridge.send({"tool": {"id": stage_id, "name": "docker_stage_files", "state": "error", "summary": reason}})
                    await bridge.emit(text=reason + " I stopped before trying to read a stale or guessed path.", done=True)
                    return
                await bridge.emit(status="Making the referenced file available in Hina's workspace…", icon="FolderOpen")
                await bridge.send({
                    "tool": {
                        "id": stage_id,
                        "name": "docker_stage_files",
                        "state": "running",
                        "args": {"files": workspace_source_files, "destination": "/workspace"},
                    }
                })
                try:
                    stage_result = await asyncio.wait_for(
                        tool_to_session["docker_stage_files"].call_tool(
                            "docker_stage_files", {"files": workspace_source_files, "session_id": _TURN_SESSION_ID.get()},
                        ),
                        timeout=25,
                    )
                    stage_data = _parse_tool_payload(_extract_mcp_text(stage_result))
                    expected_names = list(dict.fromkeys(Path(name).name for name in workspace_source_files))
                    staged_names = stage_data.get("staged_files", []) if isinstance(stage_data, dict) else []
                    staged_names = [Path(str(name)).name for name in staged_names] if isinstance(staged_names, list) else []
                    missing_names = [name for name in expected_names if name not in staged_names]
                    stage_ok = (
                        not getattr(stage_result, "isError", False)
                        and isinstance(stage_data, dict)
                        and stage_data.get("ok") is True
                        and not missing_names
                    )
                    if not stage_ok:
                        detail = str(
                            (stage_data.get("error") if isinstance(stage_data, dict) else "")
                            or ("Missing from workspace: " + ", ".join(missing_names) if missing_names else "Workspace copy verification failed.")
                        )
                        await bridge.send({"tool": {"id": stage_id, "name": "docker_stage_files", "state": "error", "summary": detail[:160]}})
                        await bridge.emit(
                            text=f"I found the file in app storage, but could not verify it in Hina's workspace: {detail} I did not inspect a guessed path.",
                            done=True,
                        )
                        return
                    workspace_paths = stage_data.get("workspace_paths") or [f"/workspace/{name}" for name in staged_names]
                    await bridge.send({
                        "tool": {
                            "id": stage_id,
                            "name": "docker_stage_files",
                            "state": "ok",
                            "summary": f"Verified {len(staged_names)} new file(s): " + ", ".join(str(name) for name in workspace_paths[:5]),
                        }
                    })
                    # The host stages current attachments once. Do not offer the staging tool
                    # to the planner again for this turn.
                    tool_schemas = [schema for schema in tool_schemas if schema.get("name") != "docker_stage_files"]
                except asyncio.CancelledError:
                    raise
                except Exception as stage_error:
                    detail = str(stage_error).splitlines()[0][:180]
                    await bridge.send({"tool": {"id": stage_id, "name": "docker_stage_files", "state": "error", "summary": detail}})
                    await bridge.emit(
                        text=f"I received the upload, but the workspace copy failed: {detail} I stopped before trying to open it from another location.",
                        done=True,
                    )
                    return

            if _is_multifile_project_request(user_text) and await _run_multifile_project_turn(user_text, tool_to_session):
                return

            await _run_planned_agent_turn(
                user_text,
                tool_schemas,
                tool_to_session,
                tool_to_server,
                connection_errors,
                preloaded_skills,
            )
    except asyncio.CancelledError:
        raise
    except Exception as turn_error:
        logger.exception("Unhandled turn error: %s", turn_error)
        try:
            await bridge.emit(
                text="Hina hit an unexpected problem while completing this request. Please try again.",
                done=True,
            )
        except Exception:
            pass
