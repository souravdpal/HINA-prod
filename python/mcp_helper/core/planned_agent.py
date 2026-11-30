"""The planner-driven agent workflow and its step scheduler."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

from .agent_execution import execute_agent_step as _execute_agent_step
from .completion_review import review_and_finish_turn
from .tool_result_recovery import recover_tool_results
from .workspace_debug_loop import continue_workspace_debug

async def run_planned_agent_turn(user_text: str, tool_schemas: List[Dict[str, Any]], tool_to_session: Dict[str, ClientSession], tool_to_server: Dict[str, str], connection_errors: Optional[Dict[str, str]]=None, preloaded_skills: Optional[List[Any]]=None, *, dependencies: Mapping[str, Any]) -> None:
    Format = dependencies['Format']
    JSONSanitizer = dependencies['JSONSanitizer']
    MAX_PLANNED_TOOL_CALLS = dependencies['MAX_PLANNED_TOOL_CALLS']
    Mode = dependencies['Mode']
    PLAN_SCHEMA = dependencies['PLAN_SCHEMA']
    Path = dependencies['Path']
    _TURN_ATTACHMENTS = dependencies['_TURN_ATTACHMENTS']
    _TURN_CONTEXT_DETAILS = dependencies['_TURN_CONTEXT_DETAILS']
    _TURN_IMAGE_URLS = dependencies['_TURN_IMAGE_URLS']
    _TURN_RESOLVED_REQUEST = dependencies['_TURN_RESOLVED_REQUEST']
    _TURN_SESSION_FILES = dependencies['_TURN_SESSION_FILES']
    _TURN_SESSION_ID = dependencies['_TURN_SESSION_ID']
    _TURN_SKILL_CONTEXT = dependencies['_TURN_SKILL_CONTEXT']
    _TURN_THINKING = dependencies['_TURN_THINKING']
    _TURN_USER_TEXT = dependencies['_TURN_USER_TEXT']
    _WORKSPACE_FIRST_EXTENSIONS = dependencies['_WORKSPACE_FIRST_EXTENSIONS']
    _archive_extraction_step = dependencies['_archive_extraction_step']
    _bounded_int = dependencies['_bounded_int']
    _call_registry_async = dependencies['_call_registry_async']
    _clean_memory_keywords = dependencies['_clean_memory_keywords']
    _clean_model_answer = dependencies['_clean_model_answer']
    _compact_tool_observation = dependencies['_compact_tool_observation']
    _create_research_pdf = dependencies['_create_research_pdf']
    _docker_ledger = dependencies['_docker_ledger']
    _fallback_plan = dependencies['_fallback_plan']
    _friendly_ai_failure = dependencies['_friendly_ai_failure']
    _is_file_tool_request = dependencies['_is_file_tool_request']
    _is_workspace_task_request = dependencies['_is_workspace_task_request']
    _log_ai_failure = dependencies['_log_ai_failure']
    _needs_final_answer_review = dependencies['_needs_final_answer_review']
    _pdf_research_matches = dependencies['_pdf_research_matches']
    _planner_prompt = dependencies['_planner_prompt']
    _read_mcp_server_entries = dependencies['_read_mcp_server_entries']
    _relevant_pdf_links = dependencies['_relevant_pdf_links']
    _requested_ext = dependencies['_requested_ext']
    _requested_filename = dependencies['_requested_filename']
    _requests_code_execution = dependencies['_requests_code_execution']
    _requests_self_test = dependencies['_requests_self_test']
    _review_answer_against_evidence = dependencies['_review_answer_against_evidence']
    _run_planned_agent_turn = dependencies['_run_planned_agent_turn']
    _save_turn_state = dependencies['_save_turn_state']
    _step_progress = dependencies['_step_progress']
    _synthesize_and_emit = dependencies['_synthesize_and_emit']
    _tool_request_needs_planning = dependencies['_tool_request_needs_planning']
    _verified_execution_target = dependencies['_verified_execution_target']
    _workspace_inventory_fallback = dependencies['_workspace_inventory_fallback']
    asyncio = dependencies['asyncio']
    bridge = dependencies['bridge']
    build_capability_manifest = dependencies['build_capability_manifest']
    classify_tool_failure = dependencies['classify_tool_failure']
    contains_internal_tool_markup = dependencies['contains_internal_tool_markup']
    datetime = dependencies['datetime']
    deterministic_workspace_recovery_command = dependencies['deterministic_workspace_recovery_command']
    get_capabilities_summary = dependencies['get_capabilities_summary']
    infer_current_research_query = dependencies['infer_current_research_query']
    infer_image_count = dependencies['infer_image_count']
    infer_discussion_research_query = dependencies['infer_discussion_research_query']
    infer_image_query = dependencies['infer_image_query']
    infer_pdf_image_query = dependencies['infer_pdf_image_query']
    infer_research_file_query = dependencies['infer_research_file_query']
    infer_research_pdf_query = dependencies['infer_research_pdf_query']
    infer_web_research_query = dependencies['infer_web_research_query']
    infer_website_url = dependencies['infer_website_url']
    is_explicit_history_request = dependencies['is_explicit_history_request']
    is_memory_request = dependencies['is_memory_request']
    is_project_build_request = dependencies['is_project_build_request']
    is_tool_name_command = dependencies['is_tool_name_command']
    is_web_search_followup = dependencies['is_web_search_followup']
    json = dependencies['json']
    load_active_skills = dependencies['load_active_skills']
    logger = dependencies['logger']
    needs_workspace_reference_for_artifact = dependencies['needs_workspace_reference_for_artifact']
    preference_memory_query = dependencies['preference_memory_query']
    re = dependencies['re']
    references_personal_preference = dependencies['references_personal_preference']
    render_skill_playbooks = dependencies['render_skill_playbooks']
    requirements_for_scope = dependencies['requirements_for_scope']
    research_pdf_search_query = dependencies['research_pdf_search_query']
    shlex = dependencies['shlex']
    uuid = dependencies['uuid']
    validate_agent_plan = dependencies['validate_agent_plan']
    validate_completion_review = dependencies['validate_completion_review']
    validate_tool_arguments = dependencies['validate_tool_arguments']
    web_search_quality = dependencies['web_search_quality']
    workspace_reference_read_command = dependencies['workspace_reference_read_command']
    OUTPUT_DIR = dependencies['OUTPUT_DIR']
    SELF_TRACKING_TOOLS = dependencies['SELF_TRACKING_TOOLS']
    TOOL_TIMEOUT_SECONDS = dependencies['TOOL_TIMEOUT_SECONDS']
    _TURN_ID = dependencies['_TURN_ID']
    _extract_mcp_text = dependencies['_extract_mcp_text']
    _generate_artifact_source = dependencies['_generate_artifact_source']
    _generate_document_content = dependencies['_generate_document_content']
    _looks_like_generation_refusal = dependencies['_looks_like_generation_refusal']
    _music_playback_event = dependencies['_music_playback_event']
    _music_tracks = dependencies['_music_tracks']
    _music_wire_event = dependencies['_music_wire_event']
    _parse_tool_payload = dependencies['_parse_tool_payload']
    _remove_unverified_output = dependencies['_remove_unverified_output']
    _verify_created_file = dependencies['_verify_created_file']
    clean_code_fence = dependencies['clean_code_fence']
    resolve_step_inputs = dependencies['resolve_step_inputs']
    urlsplit = dependencies['urlsplit']
    validate_generated_file = dependencies['validate_generated_file']
    validate_html_artifact = dependencies['validate_html_artifact']
    raw_user_text = _TURN_USER_TEXT.get() or user_text
    schemas = [
        schema for schema in tool_schemas
        if schema.get("name") not in {"ui_send", "save_text_file", "inspect_file"}
        and schema.get("name") in tool_to_session
    ]
    current_attachments = list(dict.fromkeys(Path(name).name for name in _TURN_ATTACHMENTS.get()))
    session_files = list(dict.fromkeys(Path(name).name for name in _TURN_SESSION_FILES.get()))
    if not re.match(r"^\s*(?:please\s+)?remember\b", raw_user_text, re.I):
        schemas = [schema for schema in schemas if schema.get("name") != "save_memory_note"]
    if current_attachments and all(Path(name).suffix.casefold() in _WORKSPACE_FIRST_EXTENSIONS for name in current_attachments):
        schemas = [schema for schema in schemas if schema.get("name") != "read_any_file"]
    context_details = _TURN_CONTEXT_DETAILS.get()
    workspace_context = bool(context_details.get("workspace_active"))
    if workspace_context:
        tool_schemas = [schema for schema in tool_schemas if schema.get("name") != "docker_run_test"]
        schemas = [schema for schema in schemas if schema.get("name") != "docker_run_test"]
        tool_to_session = {name: session for name, session in tool_to_session.items() if name != "docker_run_test"}
        tool_to_server = {name: server for name, server in tool_to_server.items() if name != "docker_run_test"}
    binary_relevant_file = any(
        Path(name).suffix.casefold() in {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"}
        for name in [*current_attachments, *session_files]
    )
    if workspace_context and not binary_relevant_file:
        schemas = [schema for schema in schemas if schema.get("name") not in {"read_any_file", "read_pdf"}]
    available_tools = {str(schema.get("name")) for schema in schemas}
    file_query = infer_research_file_query(user_text)
    pdf_query = infer_research_pdf_query(user_text)
    pdf_image_query = infer_pdf_image_query(user_text)
    discussion_query = infer_discussion_research_query(user_text)
    agent_request = _TURN_RESOLVED_REQUEST.get() or user_text
    context_discussion_query = (
        infer_discussion_research_query(str(context_details.get("previous_user_request") or ""))
        if context_details.get("source") == "recent_turn" else None
    )
    relevant_servers = list(dict.fromkeys(tool_to_server.values()))
    entries = _read_mcp_server_entries()
    tools_by_server: Dict[str, List[str]] = {}
    for name, server in tool_to_server.items():
        tools_by_server.setdefault(server, []).append(name)
    active_skills = load_active_skills(relevant_servers, entries, tools_by_server)
    if preloaded_skills:
        preloaded_by_server = {skill.server: skill for skill in preloaded_skills if skill}
        active_skills = [preloaded_by_server.get(skill.server, skill) for skill in active_skills]
    skill_context = render_skill_playbooks(active_skills, tools_by_server)
    _TURN_SKILL_CONTEXT.set(skill_context)

    manifest = build_capability_manifest(entries, tool_schemas, tool_to_server, connection_errors)
    capability_summary = get_capabilities_summary(manifest)

    if workspace_context and "docker_session_exec" not in tool_to_session:
        workspace_error = next(
            (value for name, value in (connection_errors or {}).items() if name == "docker-sandbox"),
            "the workspace command service is unavailable",
        )
        await bridge.emit(
            text=f"I couldn’t connect to Hina’s workspace ({workspace_error}), so I haven’t inspected or changed the files. Please try again after the workspace service is available.",
            done=True,
        )
        return

    if not schemas:
        direct = await _call_registry_async(
            prompt=(
                "You are Hina, a helpful assistant in a chat app. Answer the user's message directly "
                "in clear, natural Markdown. If relevant conversation history or memory context is provided, "
                "use it naturally—do not claim you lack cross-session memory when prior context is present. "
                "For analytical requests, define key terms, separate mechanisms from outcomes and assumptions from evidence, "
                "compare trade-offs separately, and include a meaningful counterexample or alternative when relevant. "
                "For mathematics, derive the general relation before applying initial conditions, explain how each constant changes the solution, and check units. "
                "Do not output JSON, tool-call markup, or internal status text."
            ),
            query=agent_request,
            mode=Mode.HUMAN,
            fmt=Format.TEXT,
            max_tokens=1200,
        )
        _log_ai_failure(direct, "direct response")
        human_answer = _clean_model_answer(direct.text) if direct.ok else ""
        if direct.ok and not human_answer:
            logger.warning("Direct response was stripped or empty, retrying once: %r", (direct.text or "")[:300])
            retry_direct = await _call_registry_async(
                prompt=(
                    "Answer the user's request directly with the complete content, design, or code. "
                    "Do NOT say 'I will', 'I'll', or 'Let me'—deliver the full result immediately."
                ),
                query=agent_request,
                mode=Mode.HUMAN,
                fmt=Format.TEXT,
                max_tokens=1500,
            )
            human_answer = _clean_model_answer(retry_direct.text) if retry_direct.ok else ""
            if not retry_direct.ok:
                direct = retry_direct
        if human_answer and _needs_final_answer_review(agent_request):
            await bridge.emit(status="Checking the answer against your request…", icon="Check")
            human_answer = await _review_answer_against_evidence(
                agent_request,
                human_answer,
                {"observations": []},
                context_details,
            )
        await bridge.emit(text=human_answer or _friendly_ai_failure(direct.error), done=True)
        return

    # If the user only attached images and is asking about the image (not a workspace/code command),
    # answer directly with vision in Mode.HUMAN instead of forcing JSON tool planning first.
    attached_images = _TURN_IMAGE_URLS.get()
    only_image_attachments = bool(attached_images) and all(
        Path(name).suffix.casefold() in {".png", ".jpg", ".jpeg", ".webp"} for name in current_attachments
    )
    if only_image_attachments and not _tool_request_needs_planning(raw_user_text):
        vision_reply = await _call_registry_async(
            prompt="You are Hina, a helpful assistant. Inspect the attached image(s) carefully and answer the user's request directly in clear Markdown.",
            query=agent_request,
            mode=Mode.HUMAN,
            fmt=Format.TEXT,
            max_tokens=1500,
        )
        _log_ai_failure(vision_reply, "direct vision response")
        vision_answer = _clean_model_answer(vision_reply.text) if vision_reply.ok else ""
        await bridge.emit(text=vision_answer or _friendly_ai_failure(vision_reply.error), done=True)
        return

    catalog = []
    for schema in schemas:
        params = schema.get("parameters") if isinstance(schema.get("parameters"), dict) else {}
        properties = params.get("properties") if isinstance(params.get("properties"), dict) else {}
        catalog.append({
            "name": schema.get("name"),
            "description": str(schema.get("description") or "")[:220],
            "arguments": {
                name: {
                    "type": prop.get("type", "string"),
                    "description": str(prop.get("description") or "")[:100],
                }
                for name, prop in list(properties.items())[:12]
                if isinstance(prop, dict)
            },
            "required": params.get("required", []),
        })

    await bridge.emit(status="Planning next steps…", icon="Brain")
    is_file_request = _is_file_tool_request(user_text)
    generates_code_source = bool(re.search(
        r"\b(?:html|webpage|website|\.py|\.js|\.jsx|\.ts|\.tsx|\.css|\.json|\.sql|\.xml|\.yaml|\.yml)\b",
        user_text,
        re.I,
    ))
    creates_file_content = is_file_request and not pdf_query and not generates_code_source and bool(
        re.search(r"\b(?:create|make|write|save|generate|export|build|design)\b", user_text, re.I)
    )
    prior_workspace_evidence = context_details.get("workspace_evidence", [])
    planner_context: Dict[str, Any] = {
        "current_user_request": agent_request,
        "active_task": {
            "objective": context_details.get("active_task") or context_details.get("previous_user_request") or agent_request,
            "topic": context_details.get("topic", ""),
            "scope": context_details.get("task_scope", {}),
        },
        "workspace": {
            "active": workspace_context,
            "name": "Hina shared workspace",
            "root": "/workspace",
            "files": current_attachments or session_files,
            "recent_command_evidence": prior_workspace_evidence[-4:] if isinstance(prior_workspace_evidence, list) else [],
        },
    }
    if not workspace_context and context_details.get("previous_answer"):
        planner_context["recent_answer_context"] = str(context_details.get("previous_answer") or "")[:1200]
    planner_input = json.dumps(planner_context, ensure_ascii=False, separators=(",", ":"))
    plan_result = await _call_registry_async(
        prompt=_planner_prompt(catalog, skill_context + ("\n\nConnected capabilities:\n" + capability_summary if capability_summary else "")),
        query=planner_input,
        mode=Mode.AGENT,
        fmt=Format.JSON,
        json_schema_hint=PLAN_SCHEMA,
        max_tokens=1400 if creates_file_content else 1000,
    )
    _log_ai_failure(plan_result, "tool planning")
    if not plan_result.ok and only_image_attachments:
        vision_reply = await _call_registry_async(
            prompt="You are Hina, a helpful assistant. Inspect the attached image(s) carefully and answer the user's request directly in clear Markdown.",
            query=agent_request,
            mode=Mode.HUMAN,
            fmt=Format.TEXT,
            max_tokens=1500,
        )
        _log_ai_failure(vision_reply, "fallback vision response")
        vision_answer = _clean_model_answer(vision_reply.text) if vision_reply.ok else ""
        await bridge.emit(text=vision_answer or _friendly_ai_failure(vision_reply.error), done=True)
        return

    plan_data = plan_result.data if plan_result.ok else None
    if not isinstance(plan_data, dict) and plan_result.ok:
        plan_data = JSONSanitizer.extract_and_parse(plan_result.text)
    fallback_steps = _fallback_plan(agent_request, available_tools)
    if "docker_session_exec" in available_tools and not fallback_steps and (session_files or workspace_context or _is_workspace_task_request(raw_user_text)):
        fallback_steps = _workspace_inventory_fallback(session_files)
    raw_plan = plan_data if isinstance(plan_data, dict) else {
        "task_summary": "Complete the user's requested task with the available tools.",
        "inferred_context": context_details,
        "steps": fallback_steps,
    }
    normalized_plan, plan_issues = validate_agent_plan(
        raw_plan,
        schemas,
        user_request=agent_request,
        context=context_details,
        max_steps=MAX_PLANNED_TOOL_CALLS,
    )
    explicit_external_search = bool(re.search(
        r"\b(?:search\s+(?:online|the\s+web)|web\s+search|research\s+online|look\s+up\s+online)\b",
        agent_request,
        re.I,
    ) or file_query or pdf_query or infer_web_research_query(agent_request))
    if is_memory_request(raw_user_text) and not explicit_external_search:
        memory_tool = "search_past_chats" if is_explicit_history_request(raw_user_text) else "search_saved_memories"
        if memory_tool in available_tools:
            normalized_plan["clarification_question"] = ""
            normalized_plan["steps"] = [{
                "id": "memory_lookup",
                "action": "Look up the requested fact from memory",
                "purpose": "Retrieve the requested fact from saved memories" if memory_tool == "search_saved_memories" else "Retrieve the requested detail from earlier conversations",
                "tool": memory_tool,
                "arguments": {"query": _clean_memory_keywords(raw_user_text), "limit": 5},
                "input_from": [],
                "output_key": "memory_lookup_result",
                "status": "pending",
            }]
    clarification_question = str(normalized_plan.get("clarification_question") or "").strip()
    if references_personal_preference(raw_user_text) and not context_details.get("preference_lookup_done"):
        mem_query = preference_memory_query(raw_user_text)
        broad_queries = list(dict.fromkeys([mem_query, *mem_query.split(), "music", "singer", "artist"]))
        mem_matches: List[str] = []
        for q in broad_queries[:4]:
            for mem_tool in ("search_saved_memories", "search_past_chats"):
                if mem_tool not in tool_to_session:
                    continue
                try:
                    res = await asyncio.wait_for(
                        tool_to_session[mem_tool].call_tool(mem_tool, {"query": q, "limit": 5}),
                        timeout=10,
                    )
                    obs = _compact_tool_observation(
                        mem_tool,
                        _extract_mcp_text(res),
                        "Resolve user preference from memory.",
                        ok=not getattr(res, "isError", False),
                        user_request=raw_user_text,
                    )
                    for m in obs.get("matches", []) if isinstance(obs.get("matches"), list) else []:
                        text = m.get("fact") or m.get("user_statement") or ""
                        if text and text not in mem_matches:
                            mem_matches.append(str(text)[:400])
                except Exception:
                    pass
            if mem_matches:
                break
        if mem_matches:
            next_context = dict(context_details)
            next_context["preference_lookup_done"] = True
            context_token = _TURN_CONTEXT_DETAILS.set(next_context)
            request_token = _TURN_RESOLVED_REQUEST.set(
                f"{agent_request}\n\nResolved from user memory ({mem_query}): " + " | ".join(mem_matches[:3])
            )
            try:
                await _run_planned_agent_turn(user_text, tool_schemas, tool_to_session, tool_to_server, connection_errors, preloaded_skills)
            finally:
                _TURN_RESOLVED_REQUEST.reset(request_token)
                _TURN_CONTEXT_DETAILS.reset(context_token)
            return
        # No preference found in memory or past chats: ask instead of playing a random "my favorite singer" video
        if re.search(r"\b(?:play|listen|music|song|singer|artist)\b", raw_user_text, re.I):
            answer = await bridge.ask_user(
                f"I checked your saved memories and past chats, but couldn't find your {mem_query}. Who or what should I play?",
                [],
                kind="clarification",
                allow_free_text=True,
            )
            if not answer:
                await bridge.emit(text="Tell me the singer or song name and I'll play it right away.", done=True)
                return
            next_context = dict(context_details)
            next_context["preference_lookup_done"] = True
            next_context["clarification_count"] = 1
            context_token = _TURN_CONTEXT_DETAILS.set(next_context)
            request_token = _TURN_RESOLVED_REQUEST.set(f"{agent_request}\n\nUser clarification: {answer[:1200]}")
            try:
                await _run_planned_agent_turn(user_text, tool_schemas, tool_to_session, tool_to_server, connection_errors, preloaded_skills)
            finally:
                _TURN_RESOLVED_REQUEST.reset(request_token)
                _TURN_CONTEXT_DETAILS.reset(context_token)
            return
    if clarification_question:
        if workspace_context and re.search(r"\b(?:system files|workspace|workplace)\b", raw_user_text, re.I):
            normalized_plan["clarification_question"] = ""
            normalized_plan["steps"] = fallback_steps or _workspace_inventory_fallback(session_files)
        else:
            clarification_count = int(context_details.get("clarification_count") or 0)
            options = normalized_plan.get("clarification_options") or []
            if clarification_count >= 1:
                normalized_plan["clarification_question"] = ""
                normalized_plan["steps"] = fallback_steps
            else:
                if not isinstance(options, list):
                    options = []
                answer = await bridge.ask_user(
                    clarification_question[:600],
                    [str(option)[:140] for option in options[:6] if str(option).strip()],
                    kind="clarification",
                    allow_free_text=True,
                )
                if not answer:
                    await bridge.emit(text="I paused here because I didn’t receive an answer to the in-chat question. Send a reply and I’ll continue from this point.", done=True)
                    return
                next_context = dict(context_details)
                next_context["clarification_count"] = 1
                context_token = _TURN_CONTEXT_DETAILS.set(next_context)
                request_token = _TURN_RESOLVED_REQUEST.set(f"{agent_request}\n\nUser clarification: {answer[:1200]}")
                try:
                    await _run_planned_agent_turn(user_text, tool_schemas, tool_to_session, tool_to_server, connection_errors, preloaded_skills)
                finally:
                    _TURN_RESOLVED_REQUEST.reset(request_token)
                    _TURN_CONTEXT_DETAILS.reset(context_token)
                return
    steps = normalized_plan["steps"]
    if not any(step.get("tool") for step in steps) and fallback_steps and (_tool_request_needs_planning(user_text) or session_files):
        normalized_plan, fallback_issues = validate_agent_plan(
            {"task_summary": "Complete the user's requested task.", "inferred_context": context_details, "steps": fallback_steps},
            schemas,
            user_request=agent_request,
            context=context_details,
            max_steps=MAX_PLANNED_TOOL_CALLS,
        )
        steps = normalized_plan["steps"]
        plan_issues.extend(fallback_issues)
    valid_steps: List[Dict[str, Any]] = []
    schema_by_name = {str(schema["name"]): schema for schema in schemas if schema.get("name")}
    for step in steps:
        name = step.get("tool") or step.get("name")
        args = step.get("arguments", step.get("args", {}))
        if not isinstance(name, str) or name not in available_tools or not isinstance(args, dict):
            continue
        if name == "read_any_file":
            raw_filename = str(args.get("filename") or "").strip()
            base_filename = Path(raw_filename).name
            current_binary_docs = {
                candidate for candidate in current_attachments
                if Path(candidate).suffix.casefold() in {".pdf", ".docx", ".xlsx", ".pptx"}
            }
            is_workspace_member = "/" in raw_filename or "\\" in raw_filename
            is_workspace_source = base_filename in current_attachments and Path(base_filename).suffix.casefold() in _WORKSPACE_FIRST_EXTENSIONS
            is_unattached_archive_member = bool(
                any(Path(candidate).suffix.casefold() == ".zip" for candidate in current_attachments)
                and base_filename not in current_attachments
                and base_filename not in current_binary_docs
            )
            if is_workspace_member or is_workspace_source or is_unattached_archive_member:
                continue
        schema = schema_by_name[name]
        params = schema.get("parameters") if isinstance(schema.get("parameters"), dict) else {}
        properties = params.get("properties") if isinstance(params.get("properties"), dict) else {}
        if properties:
            args = {key: value for key, value in args.items() if key in properties}
            invalid_argument = False
            for key, value in args.items():
                prop = properties.get(key, {})
                expected_type = prop.get("type") if isinstance(prop, dict) else None
                deferred_value = isinstance(value, dict) and isinstance(value.get("$from"), str) and len(value) <= 2
                if expected_type == "string" and not isinstance(value, str):
                    if not deferred_value:
                        invalid_argument = True
                        break
                if isinstance(value, str) and key in {"query", "url"} and not value.strip():
                    invalid_argument = True
                    break
                if isinstance(expected_type, str) and expected_type in {"integer", "number"} and not isinstance(value, (int, float)) and not deferred_value:
                    invalid_argument = True
                    break
                allowed = prop.get("enum") if isinstance(prop, dict) else None
                if isinstance(allowed, list) and value not in allowed:
                    invalid_argument = True
                    break
                if isinstance(value, str) and len(value) > 2000:
                    args[key] = value[:2000]
            if invalid_argument:
                continue
        required = params.get("required") if isinstance(params.get("required"), list) else []
        if any(key not in args for key in required):
            continue
        if name == "web_search":
            if discussion_query:
                args["query"] = discussion_query
            elif context_details.get("source") == "recent_turn" and is_web_search_followup(user_text):
                context_topic = str(context_details.get("topic") or "").strip()
                contextual_query = context_discussion_query or context_topic
                if contextual_query:
                    args["query"] = contextual_query
            search_default = 8 if pdf_query else 6
            args.setdefault("max_sources", search_default)
            args["max_sources"] = _bounded_int(args.get("max_sources"), search_default, 1, 8)
            args["max_images"] = 0 if pdf_query else _bounded_int(args.get("max_images"), 0, 0, 4)
            args["fast"] = bool(re.search(
                r"\b(?:quick|fast|brief)\s+(?:web\s+)?(?:search|research|lookup|look\s+up)\b",
                agent_request,
                re.IGNORECASE,
            )) and not bool(pdf_query)
        elif name == "read_website":
            args["max_chars"] = _bounded_int(args.get("max_chars"), 5000, 1000, 6500)
            if not re.match(r"^https?://", str(args.get("url") or ""), re.IGNORECASE):
                continue
        elif name == "search_images":
            requested_count = infer_image_count(agent_request, default=None)
            try:
                planned_count = max(1, int(args.get("max_results") or 20))
            except (TypeError, ValueError, OverflowError):
                planned_count = 20
            args["max_results"] = requested_count if requested_count is not None else planned_count
        valid_steps.append({
            "id": str(step.get("id") or f"step_{len(valid_steps) + 1}"),
            "action": str(step.get("action") or name),
            "purpose": str(step.get("purpose") or f"Complete the {name} step.")[:200],
            "tool": name,
            "arguments": args,
            "input_from": list(step.get("input_from") or []),
            "output_key": str(step.get("output_key") or f"step_{len(valid_steps) + 1}_result"),
            "status": "pending",
        })

    if not valid_steps and plan_result.ok and isinstance(plan_data, dict):
        direct = await _call_registry_async(
            prompt=(
                "You are Hina, a helpful assistant in a chat app. Answer the user's message directly "
                "in clear, natural Markdown using the provided conversation and memory context. "
                "For analytical requests, define key terms, separate mechanisms from outcomes and assumptions from evidence, "
                "compare trade-offs separately, and include a meaningful counterexample or alternative when relevant. "
                "For mathematics, derive the general relation before applying initial conditions, explain how each constant changes the solution, and check units. "
                "Do not output JSON, tool-call markup, or internal status text."
            ),
            query=planner_input,
            mode=Mode.HUMAN,
            fmt=Format.TEXT,
            max_tokens=1500,
        )
        _log_ai_failure(direct, "direct response after empty plan")
        human_answer = _clean_model_answer(direct.text) if direct.ok else ""
        if direct.ok and not human_answer:
            logger.warning("Direct response after empty plan was stripped or empty, retrying once: %r", (direct.text or "")[:300])
            retry_direct = await _call_registry_async(
                prompt=(
                    "Answer the user's request directly with the complete content, design, or code. "
                    "Do NOT say 'I will', 'I'll', or 'Let me'—deliver the full result immediately."
                ),
                query=planner_input,
                mode=Mode.HUMAN,
                fmt=Format.TEXT,
                max_tokens=1500,
            )
            human_answer = _clean_model_answer(retry_direct.text) if retry_direct.ok else ""
            if not retry_direct.ok:
                direct = retry_direct
        if human_answer and _needs_final_answer_review(agent_request):
            await bridge.emit(status="Checking the answer against your request…", icon="Check")
            human_answer = await _review_answer_against_evidence(
                agent_request,
                human_answer,
                {"observations": []},
                context_details,
                normalized_plan.get("scope", {}),
            )
        await bridge.emit(text=human_answer or _friendly_ai_failure(direct.error), done=True)
        return

    represented_tools = {step["tool"] for step in valid_steps}
    validated_fallbacks, _ = validate_agent_plan(
        {"task_summary": "Complete the requested task.", "inferred_context": context_details, "steps": fallback_steps},
        schemas,
        user_request=agent_request,
        context=context_details,
        max_steps=MAX_PLANNED_TOOL_CALLS,
    )
    valid_steps.extend(
        step for step in validated_fallbacks["steps"]
        if step.get("tool") and step["tool"] not in represented_tools
    )
    archive_extract_path = ""
    archive_name = next((
        name for name in current_attachments
        if Path(name).suffix.casefold() == ".zip"
    ), None)
    archive_inspection = bool(re.search(
        r"\b(?:inside|contents?|extract|inspect|analy[sz]e|explain|review|read|open|understand|source|code|project|purpose)\b",
        raw_user_text,
        re.I,
    ))
    if (
        archive_name
        and archive_inspection
        and workspace_context
        and "docker_session_exec" in available_tools
    ):
        extract_step = _archive_extraction_step(archive_name)
        archive_extract_path = str(extract_step.get("workspace_directory") or "")
        valid_steps = [extract_step, *valid_steps[:MAX_PLANNED_TOOL_CALLS - 1]]
        for step in valid_steps[1:]:
            dependencies = list(step.get("input_from") or [])
            step["input_from"] = list(dict.fromkeys([
                extract_step["id"],
                extract_step["output_key"],
                *dependencies,
            ]))[:6]
    if (
        workspace_context
        and needs_workspace_reference_for_artifact(agent_request)
        and "docker_session_exec" in available_tools
    ):
        artifact_positions = [
            index for index, step in enumerate(valid_steps)
            if step.get("tool") == "create_html_artifact"
        ]
        if artifact_positions:
            artifact_index = artifact_positions[0]
            artifact_step = valid_steps[artifact_index]
            read_step = next((
                step for step in valid_steps[:artifact_index]
                if step.get("tool") == "docker_session_exec"
                and re.search(
                    r"\b(?:cat|head|tail|sed)\b|read_text|open\s*\(|Path\([^)]*\)\.read",
                    str(step.get("arguments", {}).get("command") or ""),
                    re.IGNORECASE,
                )
            ), None)
            if read_step:
                dependencies = list(artifact_step.get("input_from") or [])
                for dependency_id in (read_step.get("id"), read_step.get("output_key")):
                    dependency_id = str(dependency_id or "")
                    if dependency_id and dependency_id not in dependencies:
                        dependencies.append(dependency_id)
                artifact_step["input_from"] = dependencies[:6]
            else:
                inspect_id = "inspect_workspace_config"
                if any(step.get("id") == inspect_id for step in valid_steps):
                    inspect_id = f"{inspect_id}_2"
                inspect_step = {
                    "id": inspect_id,
                    "action": "Read the matching workspace configuration",
                    "purpose": "Find the actual JSON/YAML/TOML file and read its contents before generating the artifact.",
                    "tool": "docker_session_exec",
                    "arguments": {"command": workspace_reference_read_command(agent_request)},
                    "input_from": [],
                    "output_key": f"{inspect_id}_result",
                    "status": "pending",
                }
                valid_steps.insert(artifact_index, inspect_step)
                valid_steps[artifact_index + 1]["input_from"] = list(dict.fromkeys([
                    *valid_steps[artifact_index + 1].get("input_from", []),
                    inspect_id,
                    inspect_step["output_key"],
                ]))[:6]
    if is_memory_request(raw_user_text) and not explicit_external_search:
        valid_steps = normalized_plan["steps"]
    if pdf_query:
        valid_steps = [step for step in valid_steps if step["tool"] not in {"create_pdf", "create_file"}]
        for step in valid_steps:
            if step["tool"] == "web_search":
                step["arguments"]["query"] = research_pdf_search_query(pdf_query)
    research_requested = bool(file_query or pdf_query or infer_web_research_query(agent_request))
    if research_requested and "web_search" in available_tools:
        valid_steps = [
            step for step in valid_steps
            if not (
                step.get("tool") in {"docker_session_exec", "docker_run_test"}
                and re.search(r"\b(?:curl|wget)\b", str((step.get("arguments") or {}).get("command") or ""), re.I)
            )
        ]
        if not any(step.get("tool") == "web_search" for step in valid_steps):
            query = research_pdf_search_query(pdf_query) if pdf_query else (infer_web_research_query(agent_request) or file_query)
            if query:
                valid_steps.insert(0, {
                    "id": "required_web_research",
                    "action": "Search for source material",
                    "purpose": "Use Hina's web research tool to find current, relevant sources before synthesizing or creating a report.",
                    "tool": "web_search",
                    "arguments": {"query": query, "max_sources": 8 if pdf_query else 6, "max_images": 0, "fast": False},
                    "input_from": [],
                    "output_key": "required_web_research_result",
                    "status": "pending",
                })
    if pdf_image_query:
        if "search_images" not in available_tools:
            await bridge.emit(
                text="I couldn't create the PDF gallery because image search is unavailable. Enable the Image Search tool and try again.",
                done=True,
            )
            return
        if "create_pdf" not in available_tools:
            await bridge.emit(
                text="I found that this request needs both Image Search and PDF creation, but the PDF tool is unavailable.",
                done=True,
            )
            return
        image_step = next((step for step in valid_steps if step["tool"] == "search_images"), None)
        if image_step is None:
            image_step = {
                "id": "pdf_image_search", "action": "search_images",
                "purpose": "Find actual images for the requested PDF gallery.",
                "tool": "search_images", "arguments": {}, "input_from": [],
                "output_key": "pdf_image_search_result", "status": "pending",
            }
        image_step["arguments"] = {
            "query": pdf_image_query, "max_results": 20, "safe_search": "Moderate",
        }
        if pdf_query:
            other_steps = [step for step in valid_steps if step["tool"] != "search_images"]
            valid_steps = [image_step, *other_steps[:MAX_PLANNED_TOOL_CALLS - 1]]
        else:
            create_step = next((step for step in valid_steps if step["tool"] == "create_pdf"), None)
            if create_step is None:
                slug = re.sub(r"[^a-z0-9]+", "-", pdf_image_query.casefold()).strip("-")[:48] or "image-gallery"
                create_step = {
                    "id": "create_pdf_gallery", "action": "create_pdf",
                    "purpose": "Create a designed PDF gallery with the actual image-search results.",
                    "tool": "create_pdf",
                    "arguments": {
                        "filename": f"{slug}-gallery.pdf",
                        "title": f"{pdf_image_query} Image Gallery"[:120],
                        "content": "",
                    },
                    "input_from": [], "output_key": "created_pdf_gallery", "status": "pending",
                }
            create_step["arguments"] = dict(create_step.get("arguments") or {})
            create_step["arguments"]["images"] = {"$from": image_step["id"], "$path": "images"}
            create_step["input_from"] = [*create_step.get("input_from", []), image_step["id"]]
            other_steps = [step for step in valid_steps if step["tool"] not in {"search_images", "create_pdf"}]
            valid_steps = [image_step, *other_steps[:MAX_PLANNED_TOOL_CALLS - 2], create_step]
    else:
        valid_steps = valid_steps[:MAX_PLANNED_TOOL_CALLS]
    if not valid_steps:
        valid_steps = [step for step in validated_fallbacks["steps"] if step.get("tool")]
    auto_code_check: Dict[str, str] = {}
    if _requests_code_execution(agent_request) and "docker_session_exec" in available_tools:
        code_step = next((
            step for step in valid_steps
            if step.get("tool") == "create_file"
            and Path(str((step.get("arguments") or {}).get("filename") or "")).suffix.casefold() in {".py", ".sh", ".bash", ".js", ".mjs"}
        ), None)
        if code_step:
            filename = str(code_step["arguments"]["filename"])
            quoted = shlex.quote(filename)
            suffix = Path(filename).suffix.casefold()
            if suffix == ".py":
                run = f"python3 -m py_compile {quoted} && python3 {quoted}"
            elif suffix == ".bash":
                run = f"bash -n {quoted} && bash {quoted}"
            elif suffix == ".sh":
                run = f"sh -n {quoted} && sh {quoted}"
            else:
                run = f"node --check {quoted} && node {quoted}"
            if _requests_self_test(agent_request):
                run += " --self-test"
            test_step = {
                "id": f"run_{code_step['id']}",
                "action": "Run and verify the generated code",
                "purpose": "Execute the generated code in Hina's isolated host workspace and inspect its result.",
                "tool": "docker_session_exec",
                "arguments": {
                    "command": run,
                    "files": [{"$from": code_step["id"], "$path": "filename"}],
                    "timeout_sec": 60,
                },
                "input_from": [code_step["id"]],
                "output_key": f"run_{code_step['id']}_result",
                "status": "pending",
            }
            other_steps = [
                step for step in valid_steps
                if step.get("id") != code_step.get("id") and step.get("tool") not in {"docker_run_test", "docker_session_exec"}
            ]
            valid_steps = [*other_steps[:MAX_PLANNED_TOOL_CALLS - 2], code_step, test_step]
            auto_code_check = {"filename": filename, "create_step_id": str(code_step["id"]), "test_step_id": str(test_step["id"])}
            criteria = normalized_plan.get("scope", {}).get("acceptance_criteria", [])
            if _requests_self_test(agent_request) and isinstance(criteria, list):
                criteria.append("The generated code passes its isolated self-test and reports SELF_TEST_OK.")
                normalized_plan["scope"]["acceptance_criteria"] = list(dict.fromkeys(criteria))[:6]
    workspace_agent_mode = bool(
        workspace_context
        and not explicit_external_search
        and not binary_relevant_file
        and not auto_code_check
        and "docker_session_exec" in available_tools
        and all(step.get("tool") == "docker_session_exec" for step in valid_steps)
    )
    if workspace_agent_mode:
        first_workspace_command = next(
            (index for index, step in enumerate(valid_steps) if step.get("tool") == "docker_session_exec"),
            None,
        )
        if first_workspace_command is not None:
            valid_steps = valid_steps[: first_workspace_command + 1]
    requested_servers: set[str] = set()
    if (not is_project_build_request(user_text) or explicit_external_search) and (
        file_query or pdf_query or infer_web_research_query(user_text) or infer_website_url(user_text) or re.search(
            r"\b(?:research|latest|recent|current|today|compare|news|interviews?|film|movie|laptop|price)\b",
            user_text,
            re.I,
        )
    ):
        requested_servers.add("web-research")
    image_query_for_status = infer_image_query(user_text)
    if image_query_for_status and infer_current_research_query(user_text, image_query_for_status):
        requested_servers.add("web-research")
    if re.search(r"\b(?:images?|photos?|pictures?|pics?)\b", user_text, re.I):
        requested_servers.add("image-search")
    if re.search(r"\b(?:play|pause|resume|stop|music|song|track)\b", user_text, re.I):
        requested_servers.add("music")
    if _is_file_tool_request(user_text):
        requested_servers.add("file-tools")
    if is_memory_request(raw_user_text):
        requested_servers.add("memory")
    relevant_connection_errors = {
        name: label for name, label in (connection_errors or {}).items()
        if name in requested_servers
    }
    if not valid_steps:
        if relevant_connection_errors:
            unavailable = ", ".join(relevant_connection_errors.values())
            await bridge.emit(
                text=f"I couldn't connect to {unavailable}. Check that the MCP server is enabled and its Python environment can start.",
                done=True,
            )
        elif not plan_result.ok:
            await bridge.emit(text=_friendly_ai_failure(plan_result.error), done=True)
        else:
            await bridge.emit(
                text="I couldn't identify a safe, relevant tool action for that request. Try a more specific search or tell me what result you want.",
                done=True,
            )
        return

    displayed_steps = []
    for step in valid_steps:
        if step["tool"] in {"create_pdf", "create_file", "create_html_artifact"}:
            displayed_steps.append({
                "id": f"prepare_{step['id']}", "action": "prepare_document_content", "tool": None,
                "purpose": "Write the requested content from the current request and chat context.",
                "input_from": ["active_chat_context"], "output_key": f"{step['id']}_content", "status": "pending",
            })
        displayed_steps.append({
            "id": step["id"], "action": step["action"], "tool": step["tool"],
            "purpose": step["purpose"], "input_from": step["input_from"],
            "output_key": step["output_key"], "status": "pending",
        })
        if step["tool"] in {"create_pdf", "create_file", "create_zip", "create_html_artifact"}:
            displayed_steps.append({
                "id": f"verify_{step['id']}", "action": "verify_artifact", "tool": "inspect_file",
                "purpose": "Check that the saved file exists and matches its format.",
                "input_from": [step["id"]], "output_key": f"verify_{step['id']}_result", "status": "pending",
            })
    if pdf_query:
        displayed_steps.extend([
            {
                "id": "prepare_research_pdf", "action": "synthesize_research_document", "tool": None,
                "purpose": "Write the document from topic-matched source evidence.",
                "input_from": [step["id"] for step in valid_steps if step["tool"] in {"web_search", "read_website"}],
                "output_key": "research_pdf_content", "status": "pending",
            },
            {
                "id": "create_research_pdf", "action": "create_pdf", "tool": "create_pdf",
                "purpose": "Create the source-backed PDF.", "input_from": ["research_pdf_content"],
                "output_key": "created_pdf", "status": "pending",
            },
            {
                "id": "verify_research_pdf", "action": "verify_artifact", "tool": "inspect_file",
                "purpose": "Read the saved PDF back and check its format and content.",
                "input_from": ["created_pdf"], "output_key": "verified_pdf", "status": "pending",
            },
        ])
    await bridge.send({"tool": {
        "id": uuid.uuid4().hex[:8], "name": "execution_plan", "state": "ok",
        "summary": normalized_plan.get("task_summary") or "I’ll work through the request",
        "args": {
            "steps": [
                {"action": step["action"], "purpose": step["purpose"]}
                for step in displayed_steps
            ],
        },
    }})

    step_outputs: Dict[str, Any] = {}

    async def execute_step(index: int, step: Dict[str, Any]):
        dependencies = {
            'Exception': Exception,
            'Format': Format,
            'Mode': Mode,
            'OSError': OSError,
            'OUTPUT_DIR': OUTPUT_DIR,
            'Path': Path,
            'SELF_TRACKING_TOOLS': SELF_TRACKING_TOOLS,
            'TOOL_TIMEOUT_SECONDS': TOOL_TIMEOUT_SECONDS,
            'ValueError': ValueError,
            '_TURN_ATTACHMENTS': _TURN_ATTACHMENTS,
            '_TURN_ID': _TURN_ID,
            '_TURN_SESSION_ID': _TURN_SESSION_ID,
            '_call_registry_async': _call_registry_async,
            '_compact_tool_observation': _compact_tool_observation,
            '_extract_mcp_text': _extract_mcp_text,
            '_generate_artifact_source': _generate_artifact_source,
            '_generate_document_content': _generate_document_content,
            '_looks_like_generation_refusal': _looks_like_generation_refusal,
            '_music_playback_event': _music_playback_event,
            '_music_tracks': _music_tracks,
            '_music_wire_event': _music_wire_event,
            '_parse_tool_payload': _parse_tool_payload,
            '_remove_unverified_output': _remove_unverified_output,
            '_verify_created_file': _verify_created_file,
            'agent_request': agent_request,
            'asyncio': asyncio,
            'available_tools': available_tools,
            'bridge': bridge,
            'clean_code_fence': clean_code_fence,
            'completed': completed,
            'contains_internal_tool_markup': contains_internal_tool_markup,
            'context_details': context_details,
            'dict': dict,
            'getattr': getattr,
            'is_tool_name_command': is_tool_name_command,
            'isinstance': isinstance,
            'json': json,
            'len': len,
            'list': list,
            'logger': logger,
            'needs_workspace_reference_for_artifact': needs_workspace_reference_for_artifact,
            'pdf_image_query': pdf_image_query,
            're': re,
            'resolve_step_inputs': resolve_step_inputs,
            'schema_by_name': schema_by_name,
            'step_outputs': step_outputs,
            'str': str,
            'tool_to_server': tool_to_server,
            'tool_to_session': tool_to_session,
            'type': type,
            'unique_steps': unique_steps,
            'urlsplit': urlsplit,
            'uuid': uuid,
            'validate_generated_file': validate_generated_file,
            'validate_html_artifact': validate_html_artifact,
            'validate_tool_arguments': validate_tool_arguments,
        }
        return await _execute_agent_step(index, step, dependencies=dependencies)

    unique_steps: List[Tuple[int, Dict[str, Any]]] = []
    seen_calls: set[str] = set()
    for index, step in enumerate(valid_steps, start=1):
        call_key = json.dumps([step["tool"], step["arguments"]], sort_keys=True, ensure_ascii=False, default=str)
        if call_key not in seen_calls:
            seen_calls.add(call_key)
            unique_steps.append((index, step))

    completed: Dict[int, Dict[str, Any]] = {}
    parallel_batch: List[Tuple[int, Dict[str, Any]]] = []
    remaining_steps: List[Tuple[int, Dict[str, Any]]] = []
    progress_announced = False
    parallel_servers: set[str] = set()
    for indexed_step in unique_steps:
        server = tool_to_server[indexed_step[1]["tool"]]
        if server not in parallel_servers:
            parallel_servers.add(server)
            parallel_batch.append(indexed_step)
        else:
            remaining_steps.append(indexed_step)

    has_step_dependencies = any(
        step.get("input_from") or resolve_step_inputs(step.get("arguments", {}), {}) != step.get("arguments", {})
        for _, step in unique_steps
    )
    if has_step_dependencies:
        remaining_steps = unique_steps
        parallel_batch = []
    elif len(parallel_batch) > 1:
        progress_steps = [step for _, step in parallel_batch[:2]]
        progress_text = _step_progress(progress_steps[0], 1, len(unique_steps))
        if len(progress_steps) == 2:
            second_purpose = str(progress_steps[1].get("purpose") or "the related check").strip().rstrip(".")
            progress_text = f"I’m starting two checks: {str(progress_steps[0].get('purpose') or 'the first check').rstrip('.')} and {second_purpose}. I’ll compare their results before I continue."
        await bridge.emit(text=progress_text, done=False)
        progress_announced = True
        await bridge.emit(status=f"Running {len(parallel_batch)} independent steps in parallel…", icon="Layers")
        results = await asyncio.gather(
            *(execute_step(index, step) for index, step in parallel_batch),
            return_exceptions=True,
        )
        for indexed_step, result in zip(parallel_batch, results):
            index, step = indexed_step
            if isinstance(result, BaseException):
                if isinstance(result, asyncio.CancelledError):
                    raise result
                completed[index] = _compact_tool_observation(
                    step["tool"], f"{type(result).__name__}: {result}", step["purpose"], ok=False
                )
            else:
                completed[result[0]] = result[1]
    elif parallel_batch:
        remaining_steps = parallel_batch + remaining_steps

    for index, step in remaining_steps:
        if bridge.cancelled:
            break
        previous_failed = any(not item.get("ok") for item in completed.values())
        if not progress_announced:
            await bridge.emit(text=_step_progress(step, index, len(unique_steps), previous_failed), done=False)
            progress_announced = True
        await bridge.emit(status=f"Step {index} of {len(unique_steps)}: {step['purpose']}", icon="Layers")
        try:
            result_index, observation = await execute_step(index, step)
            completed[result_index] = observation
        except asyncio.CancelledError:
            raise
        except Exception as error:
            completed[index] = _compact_tool_observation(
                step["tool"], f"{type(error).__name__}: {error}", step["purpose"], ok=False
            )

    observations = [completed[index] for index, _ in unique_steps if index in completed]
    archive_extraction_succeeded = bool(
        archive_extract_path
        and any(
            item.get("tool") == "docker_session_exec"
            and item.get("purpose") == "Make archive files available at confirmed workspace paths before source inspection."
            and item.get("ok") is True
            for item in observations
        )
    )

    if session_files and not plan_result.ok and not bridge.cancelled:
        workspace_checks = [item for item in observations if item.get("tool") == "docker_session_exec"]
        workspace_verified = any(item.get("ok") for item in workspace_checks)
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
                "critic_review": {"passed": False, "reason": "The model planner was unavailable; no semantic file analysis was produced."},
            },
        )
        filenames = ", ".join(f"`/workspace/{Path(name).name}`" for name in session_files[:5])
        if workspace_verified:
            response = f"I confirmed the current upload(s) in Hina's workspace: {filenames}. The file inventory is visible in Tool Activity, but I couldn't analyze the contents because {_friendly_ai_failure(plan_result.error)}"
        else:
            response = f"The upload(s) are staged at {filenames}, but the workspace inspection did not complete. I couldn't analyze them because {_friendly_ai_failure(plan_result.error)}"
        await bridge.emit(text=response, done=True)
        return

    if (
        is_memory_request(raw_user_text)
        and not is_explicit_history_request(raw_user_text)
        and not explicit_external_search
        and "search_saved_memories" in available_tools
        and "search_past_chats" in available_tools
    ):
        saved_lookup = next((item for item in observations if item.get("tool") == "search_saved_memories"), None)
        if saved_lookup and saved_lookup.get("ok") and not saved_lookup.get("matches"):
            await bridge.emit(status="Checking earlier conversations for the missing fact…", icon="MessageCircle")
            _, history_lookup = await execute_step(
                len(unique_steps) + 1,
                {
                    "id": "memory_history_fallback",
                    "action": "Check earlier conversations",
                    "purpose": "Search past conversations because no saved fact matched.",
                    "tool": "search_past_chats",
                    "arguments": {"query": _clean_memory_keywords(raw_user_text), "limit": 5},
                    "input_from": [],
                    "output_key": "memory_history_result",
                },
            )
            observations.append(history_lookup)

    recovered = await recover_tool_results({**dependencies, **locals()})
    pdf_failure = recovered["pdf_failure"]
    search_retry_failure = recovered["search_retry_failure"]
    docker_session = recovered["docker_session"]
    ledger = recovered["ledger"]
    await continue_workspace_debug({**dependencies, **locals()})
    await review_and_finish_turn({**dependencies, **locals()})
    return