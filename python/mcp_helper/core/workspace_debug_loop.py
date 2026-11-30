"""Focused execution phase extracted from the planner-driven agent workflow."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping

async def continue_workspace_debug(state: Mapping[str, Any]) -> None:
    """Run this workflow phase with the turn-scoped runtime collaborators."""
    Format = state['Format']
    JSONSanitizer = state['JSONSanitizer']
    Mode = state['Mode']
    _TURN_ATTACHMENTS = state['_TURN_ATTACHMENTS']
    _call_registry_async = state['_call_registry_async']
    _docker_ledger = state['_docker_ledger']
    _requests_code_execution = state['_requests_code_execution']
    _verified_execution_target = state['_verified_execution_target']
    agent_request = state['agent_request']
    archive_extract_path = state['archive_extract_path']
    archive_extraction_succeeded = state['archive_extraction_succeeded']
    auto_code_check = state['auto_code_check']
    available_tools = state['available_tools']
    bridge = state['bridge']
    classify_tool_failure = state['classify_tool_failure']
    contains_internal_tool_markup = state['contains_internal_tool_markup']
    deterministic_workspace_recovery_command = state['deterministic_workspace_recovery_command']
    docker_session = state['docker_session']
    execute_step = state['execute_step']
    is_tool_name_command = state['is_tool_name_command']
    json = state['json']
    logger = state['logger']
    normalized_plan = state['normalized_plan']
    observations = state['observations']
    re = state['re']
    session_files = state['session_files']
    unique_steps = state['unique_steps']
    workspace_agent_mode = state['workspace_agent_mode']
    # The first recovery decision happens before the loop refreshes this ledger.
    # Initialize it from the evidence already collected for this turn.
    ledger = _docker_ledger(observations)
    if docker_session and ledger and (workspace_agent_mode or not ledger[-1].get("ok")) and not bridge.cancelled:
        seen_cmds: dict[str, int] = {}
        rejected_controller_commands: Dict[str, int] = {}
        tool_name_fallback_command = deterministic_workspace_recovery_command("tool_name_as_command")
        for turn in range(1, 7):
            if bridge.cancelled:
                break
            ledger = _docker_ledger(observations)
            failure_counts: Dict[str, int] = {}
            for row in ledger:
                label = row.get("failure_class")
                if label and not row.get("ok"):
                    failure_counts[str(label)] = failure_counts.get(str(label), 0) + 1
            last_obs = next(
                (o for o in reversed(observations) if o.get("tool") in {"docker_session_exec", "docker_run_test"}),
                {},
            )
            last_class = classify_tool_failure(last_obs)
            last_output = last_obs.get("output") if isinstance(last_obs.get("output"), dict) else {}
            last_failed = not bool(last_obs.get("ok"))
            if last_class == "sandbox_setup_failure":
                logger.error("Stopping workspace recovery because bubblewrap failed to initialize: %s", str(last_output.get("stderr") or last_obs.get("error") or "")[:300])
                break
            if last_class and last_class != "execution_failed" and failure_counts.get(last_class, 0) >= 2:
                logger.info("Stopping workspace recovery after repeated %s failures", last_class)
                break
            recovery_command = deterministic_workspace_recovery_command(last_class)
            if recovery_command:
                progress = (
                    "I’m listing actual workspace files before retrying."
                    if last_class in {"missing_path", "missing_utility"}
                    else "I’m checking actual workspace paths before retrying."
                )
                await bridge.emit(text=progress, done=False)
                await bridge.emit(status="Listing files in Hina’s workspace…", icon="Terminal")
                _, recovery_obs = await execute_step(
                    len(unique_steps) + len(observations) + 1,
                    {
                        "id": f"docker_recover_workspace_{turn}",
                        "action": "Inspect actual workspace files",
                        "purpose": "Recover from a missing path, unavailable shell utility, or invalid workspace command using confirmed workspace contents.",
                        "tool": "docker_session_exec",
                        "arguments": {"command": recovery_command, "timeout_sec": 45},
                        "input_from": [],
                        "output_key": f"docker_recover_workspace_{turn}_result",
                    },
                )
                observations.append(recovery_obs)
                continue
            await bridge.emit(
                status="Reviewing the workspace result before choosing the next command…",
                icon="Wrench",
            )
            dec_res = await _call_registry_async(
                prompt=(
                    "You are Hina's autonomous workspace debugging agent in an isolated host sandbox. "
                    "The controller has already called the MCP workspace tool. The command field you return must be an actual shell command to run inside that call; NEVER put an MCP tool name such as docker_session_exec in the command field. "
                    "Read the ledger (workspace, cwd, command, exit_code, stdout, stderr, verification, failure_class) and decide ONE next command from observed results. "
                    "After a successful inspection command, keep inspecting or editing as needed; do not stop only because the command returned exit code zero. "
                    "Inspect the actual workspace with find/ls before guessing any filename or directory. For archives, inspect the listing, extract into a known directory, then read confirmed extracted paths; never execute an unfamiliar setup script. If `archive_extracted_directory` is supplied, extraction is already complete: use that path and do not extract again. Create a venv if needed for packages, patch code cleanly, and ALWAYS run a verification command before returning done='success'. "
                    "When a utility is missing, do not invoke it again: check alternatives with command -v, then use grep/find or Python pathlib/read_text as available. "
                    "When an error indicates a wrong path or arguments, correct those from observed state. Do not repeat the same command, and stop after one materially different fallback fails with the same failure class. "
                    "For codebase questions, trace imports, callers, shared state, and data flow through inspected source; distinguish verified behavior from inference and unknowns. "
                    "Never create fake stub binaries or add `|| true`. "
                    "The progress field is one short user-facing sentence describing the next action, not hidden reasoning. "
                    'Return ONLY JSON: {"progress": str|null, "command": str|null, "done": "success"|"blocked"|null}.'
                ),
                query=json.dumps({
                    "user_request": agent_request[:2000],
                    "task_scope": normalized_plan.get("scope", {}),
                    "ledger": ledger[-10:],
                    "archive_extracted_directory": archive_extract_path if archive_extraction_succeeded else None,
                    "latest_failure_class": last_class,
                    "controller_feedback": (
                        "The previous command value was the workspace tool name itself, which is not an executable. Return an actual shell command. "
                        if last_class == "tool_name_as_command" else ""
                    ) + (
                        "These tool-name command values were rejected: " + ", ".join(rejected_controller_commands)
                        + ". Do not repeat them; choose a real shell command."
                        if rejected_controller_commands else ""
                    ),
                    "last_output": last_obs.get("output") or last_obs.get("summary") or last_obs.get("error"),
                }, ensure_ascii=False, default=str),
                mode=Mode.AGENT,
                fmt=Format.JSON,
                json_schema_hint={
                    "type": "object",
                    "properties": {
                        "progress": {"type": ["string", "null"]},
                        "command": {"type": ["string", "null"]},
                        "done": {"type": ["string", "null"]},
                    },
                    "required": [],
                },
                max_tokens=600,
            )
            dec = dec_res.data if dec_res.ok and isinstance(dec_res.data, dict) else (
                JSONSanitizer.extract_and_parse(dec_res.text) if dec_res.ok else None
            )
            if not isinstance(dec, dict):
                if last_class == "tool_name_as_command":
                    dec = {
                        "progress": "Listing the actual workspace files so I can continue from confirmed paths.",
                        "command": tool_name_fallback_command,
                        "done": None,
                    }
                else:
                    break
            if dec.get("done") == "blocked":
                if last_class == "tool_name_as_command":
                    dec["done"] = None
                    dec["command"] = tool_name_fallback_command
                    dec["progress"] = "Listing the actual workspace files so I can continue from confirmed paths."
                else:
                    break
            cmd = str(dec.get("command") or "").strip()
            if cmd and is_tool_name_command(cmd, available_tools):
                rejected_controller_commands[cmd] = rejected_controller_commands.get(cmd, 0) + 1
                if rejected_controller_commands[cmd] < 2:
                    await bridge.emit(status="Correcting the workspace command selection…", icon="Wrench")
                    continue
                # A repeated tool-name command is a controller formatting error.
                # Recover with a safe inventory command so the model can choose
                # from actual workspace contents on the next pass.
                cmd = tool_name_fallback_command
                dec["progress"] = "Listing the actual workspace files so I can continue from confirmed paths."
            if dec.get("done") == "success":
                execution_required = _requests_code_execution(agent_request)
                execution_ok = False
                if execution_required:
                    execution_ok, _ = _verified_execution_target(
                        observations,
                        list(dict.fromkeys([*_TURN_ATTACHMENTS.get(), *session_files])),
                        agent_request,
                    )
                # A model's "done" label is not execution evidence. Run a
                # supplied command even if the model prematurely labels it done.
                if not cmd and (not execution_required or execution_ok) and not last_failed:
                    break
            if not cmd:
                if last_class == "tool_name_as_command":
                    cmd = tool_name_fallback_command
                    dec["progress"] = "Listing the actual workspace files so I can continue from confirmed paths."
                else:
                    break
            if cmd:
                seen_cmds[cmd] = seen_cmds.get(cmd, 0) + 1
                if seen_cmds[cmd] > 1:
                    break
            if cmd:
                last_output = last_obs.get("output") if isinstance(last_obs.get("output"), dict) else {}
                prior_exit = last_output.get("exit_code")
                progress = str(dec.get("progress") or "").strip()
                if progress and not contains_internal_tool_markup(progress):
                    progress = re.sub(r"\s+", " ", progress)[:220]
                    if len(progress) > 1:
                        await bridge.emit(text=progress, done=False)
                else:
                    await bridge.emit(
                        text=(
                            f"The previous command exited with code {prior_exit}. I’m checking the observed result with one focused command."
                            if prior_exit is not None
                            else "I’m checking the observed workspace state with one focused command."
                        ),
                        done=False,
                    )
                smsg = f"Running the next workspace command ({turn}/6)…"
                await bridge.emit(status=smsg, icon="Terminal")
                _, step_obs = await execute_step(
                    len(unique_steps) + len(observations) + 1,
                    {
                        "id": f"docker_dbg_{turn}",
                        "action": "docker_session_exec",
                        "purpose": smsg,
                        "tool": "docker_session_exec",
                        "arguments": {"command": cmd, "timeout_sec": 60},
                        "input_from": [],
                        "output_key": f"docker_dbg_{turn}_result",
                    },
                )
                observations.append(step_obs)

    if auto_code_check and "docker_export_file" in available_tools and not bridge.cancelled:
        expected_test = next((step for step in unique_steps if step[1].get("id") == auto_code_check["test_step_id"]), None)
        expected_command = str((expected_test[1].get("arguments") or {}).get("command") or "") if expected_test else ""
        passed_workspace_check = any(
            item.get("ok")
            and item.get("tool") in {"docker_run_test", "docker_session_exec"}
            and auto_code_check["filename"] in str((item.get("output") or {}).get("command") or "")
            and (
                "--self-test" not in expected_command
                or "SELF_TEST_OK" in str((item.get("output") or {}).get("stdout") or "")
            )
            for item in observations
        )
        if passed_workspace_check:
            await bridge.emit(status="Saving the verified workspace version…", icon="Download")
            _, exported_code = await execute_step(
                len(unique_steps) + len(observations) + 1,
                {
                    "id": f"export_{auto_code_check['create_step_id']}",
                    "action": "Save the verified code",
                    "purpose": "Export the verified code from Hina's workspace to the downloadable output.",
                    "tool": "docker_export_file",
                    "arguments": {
                        "container_path": f"/workspace/{auto_code_check['filename']}",
                        "output_filename": auto_code_check["filename"],
                    },
                    "input_from": [],
                    "output_key": f"verified_{auto_code_check['create_step_id']}",
                },
            )
            observations.append(exported_code)
