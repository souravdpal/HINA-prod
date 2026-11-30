"""Focused execution phase extracted from the planner-driven agent workflow."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping

async def review_and_finish_turn(state: Mapping[str, Any]) -> None:
    """Run this workflow phase with the turn-scoped runtime collaborators."""
    Format = state['Format']
    JSONSanitizer = state['JSONSanitizer']
    Mode = state['Mode']
    _TURN_ATTACHMENTS = state['_TURN_ATTACHMENTS']
    _TURN_SESSION_ID = state['_TURN_SESSION_ID']
    _TURN_THINKING = state['_TURN_THINKING']
    _call_registry_async = state['_call_registry_async']
    _docker_ledger = state['_docker_ledger']
    _requested_ext = state['_requested_ext']
    _requested_filename = state['_requested_filename']
    _requests_code_execution = state['_requests_code_execution']
    _save_turn_state = state['_save_turn_state']
    _synthesize_and_emit = state['_synthesize_and_emit']
    _verified_execution_target = state['_verified_execution_target']
    agent_request = state['agent_request']
    available_tools = state['available_tools']
    bridge = state['bridge']
    completed = state['completed']
    context_details = state['context_details']
    datetime = state['datetime']
    displayed_steps = state['displayed_steps']
    execute_step = state['execute_step']
    file_query = state['file_query']
    json = state['json']
    normalized_plan = state['normalized_plan']
    observations = state['observations']
    pdf_failure = state['pdf_failure']
    relevant_connection_errors = state['relevant_connection_errors']
    requirements_for_scope = state['requirements_for_scope']
    schema_by_name = state['schema_by_name']
    search_retry_failure = state['search_retry_failure']
    session_files = state['session_files']
    tool_to_session = state['tool_to_session']
    unique_steps = state['unique_steps']
    user_text = state['user_text']
    validate_completion_review = state['validate_completion_review']
    validate_tool_arguments = state['validate_tool_arguments']
    task_requirements = requirements_for_scope(normalized_plan.get("scope", {}), agent_request)
    critic_review: Dict[str, Any] = validate_completion_review(task_requirements, {}, observations, "")
    critic_review["reason"] = "The execution review has not returned a verified checklist."
    should_critique = bool(observations) or bool(session_files)
    if not bridge.cancelled and should_critique:
        seen_followups: set[str] = set()
        for critic_turn in range(1, 4):
            if bridge.cancelled:
                break
            await bridge.emit(status="Verifying results against your request…", icon="Check")
            critic_res = await _call_registry_async(
                prompt=(
                    "You are Hina's execution verifier. Compare the user's request, task scope, and acceptance criteria against the tool observations, "
                    "session files, and available tools. Check whether every requested deliverable has enough concrete evidence to answer completely. "
                    "A zero exit code alone is not proof of success: inspect stderr for missing-file, permission, command, or runtime errors; check that expected outputs exist and are non-empty where the request requires content; and ensure the output supports the conclusion. "
                    "For example: if a requested source file or archive member is in `/workspace` and has not been inspected, "
                    "set passed=false and return `followup_tool='docker_session_exec'` with a bounded command using its confirmed path (`rg -n`, `grep -n`, or a short `sed -n` range). Never pass `/workspace` paths or ZIP members to `read_any_file`; use the confirmed plain filename for binary documents, which can be read directly from the shared workspace. If a memory or past chat is needed, call `search_saved_memories` or `search_past_chats`. "
                    "Return exactly one criteria_results row for every requirement ID, and cite supporting observation indexes from the supplied indexed list. "
                    "Only mark complete when the listed evidence actually supports that requirement; otherwise mark partial, not_done, or unknown and name the missing proof. "
                    'Return ONLY JSON: {"passed": bool, "reason": str, "criteria_results": [{"id": str, "status": "complete"|"partial"|"not_done"|"unknown", "evidence_indices": [int], "reason": str}], "followup_tool": str|null, "followup_args": object}.'
                ),
                query=json.dumps({
                    "user_request": agent_request[:3000],
                    "task_scope": normalized_plan.get("scope", {}),
                    "requirements": task_requirements,
                    "attachments": _TURN_ATTACHMENTS.get(),
                    "session_files": session_files,
                    "observations": [
                        {"index": max(0, len(observations) - 10) + index, "observation": item}
                        for index, item in enumerate(observations[-10:])
                    ],
                    "docker_ledger": _docker_ledger(observations)[-8:],
                    "available_tools": sorted(available_tools),
                    "tool_schemas": {
                        name: schema_by_name[name].get("parameters", {})
                        for name in sorted(available_tools)
                        if name in schema_by_name
                    },
                }, ensure_ascii=False, default=str),
                mode=Mode.SUMMARIZER,
                fmt=Format.JSON,
                json_schema_hint={
                    "type": "object",
                    "properties": {
                        "passed": {"type": "boolean"},
                        "reason": {"type": "string"},
                        "criteria_results": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string"},
                                    "status": {"type": "string", "enum": ["complete", "partial", "not_done", "unknown"]},
                                    "evidence_indices": {"type": "array", "items": {"type": "integer"}},
                                    "reason": {"type": "string"},
                                },
                                "required": ["id", "status", "evidence_indices", "reason"],
                            },
                        },
                        "followup_tool": {"type": ["string", "null"]},
                        "followup_args": {"type": "object"},
                    },
                    "required": ["passed", "reason", "criteria_results"],
                },
                max_tokens=500,
            )
            parsed_critic = critic_res.data if critic_res.ok and isinstance(critic_res.data, dict) else (
                JSONSanitizer.extract_and_parse(critic_res.text) if critic_res.ok else None
            )
            if not isinstance(parsed_critic, dict):
                break
            checked_critic = validate_completion_review(
                task_requirements,
                parsed_critic,
                observations,
                "",
            )
            critic_review = {
                **checked_critic,
                "reason": str(parsed_critic.get("reason") or "")[:300],
                "followup_tool": parsed_critic.get("followup_tool"),
                "followup_args": parsed_critic.get("followup_args") if isinstance(parsed_critic.get("followup_args"), dict) else {},
            }
            if critic_review.get("passed") is True:
                break
            ftool = parsed_critic.get("followup_tool")
            fargs = parsed_critic.get("followup_args")
            if (
                isinstance(ftool, str)
                and ftool in available_tools
                and ftool in tool_to_session
                and isinstance(fargs, dict)
                and not validate_tool_arguments(schema_by_name.get(ftool, {}).get("parameters"), fargs)
            ):
                call_sig = json.dumps([ftool, fargs], sort_keys=True, ensure_ascii=False, default=str)
                if call_sig in seen_followups:
                    break
                seen_followups.add(call_sig)
                await bridge.emit(status=f"Running follow-up ({ftool})…", icon="Wrench")
                _, followup_obs = await execute_step(
                    len(unique_steps) + len(observations) + 1,
                    {
                        "id": f"critic_followup_{critic_turn}",
                        "action": ftool,
                        "purpose": str(parsed_critic.get("reason") or "Complete missing step found by critic.")[:180],
                        "tool": ftool,
                        "arguments": fargs,
                        "input_from": [],
                        "output_key": f"critic_followup_{critic_turn}_result",
                    },
                )
                observations.append(followup_obs)
            else:
                break

    execution_required = _requests_code_execution(agent_request)
    execution_verified = True
    execution_detail = ""
    if execution_required:
        execution_verified, execution_detail = _verified_execution_target(
            observations,
            list(dict.fromkeys([*_TURN_ATTACHMENTS.get(), *session_files])),
            agent_request,
        )
        if not execution_verified:
            critic_review = {
                **critic_review,
                "passed": False,
                "status": "partial",
                "reason": "The requested file was not successfully executed after the final repair attempt.",
                "issues": list(dict.fromkeys([
                    *critic_review.get("issues", []),
                    execution_detail or "No successful run was recorded.",
                ]))[:10],
            }

    _save_turn_state(
        _TURN_SESSION_ID.get(),
        {
            "timestamp": datetime.now().isoformat(),
            "user_request": user_text,
            "task_summary": normalized_plan.get("task_summary"),
            "scope": normalized_plan.get("scope", {}),
            "attachments": list(dict.fromkeys([*_TURN_ATTACHMENTS.get(), *session_files])),
            "thinking": _TURN_THINKING.get(),
            "workspace": "Hina shared workspace",
            "plan": displayed_steps,
            "step_results": [
                {
                    "id": step.get("id"),
                    "tool": step.get("tool"),
                    "status": "complete" if completed.get(index, {}).get("ok") else "failed" if index in completed else "pending",
                    "result": completed.get(index, {}).get("summary") or completed.get(index, {}).get("error") or "",
                }
                for index, step in unique_steps
            ],
            "observations": observations,
            "critic_review": critic_review,
        },
    )

    if bridge.cancelled:
        await bridge.emit(text="I stopped the remaining steps. Here is the summary of what completed.", done=False)
    await bridge.emit(status="Reviewing the results and preparing your answer…", icon="Check")
    executed_tools = {str(obs.get("tool")) for obs in observations if obs.get("tool")}
    uninvoked_tools = sorted(t for t in available_tools if t not in executed_tools)
    await _synthesize_and_emit(
        user_text,
        observations,
        context=context_details,
        file_query=file_query,
        file_ext=_requested_ext(user_text),
        file_stem=(_requested_filename(user_text) or "").rsplit(".", 1)[0] or None,
        task_scope=normalized_plan.get("scope", {}),
        completion_review=critic_review,
        failure_detail=(
            ("Could not connect to: " + ", ".join(relevant_connection_errors.values()) + ". " if relevant_connection_errors else "")
            + (pdf_failure + " " if pdf_failure else "")
        ),
        search_retry_failure=search_retry_failure or None,
        uninvoked_tools=uninvoked_tools,
    )