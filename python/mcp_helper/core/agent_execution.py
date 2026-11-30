"""Execute one planner-approved action and record its verified result."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

from .image_support import image_search_timeout_seconds

async def execute_agent_step(index: int, step: Dict[str, Any], *, dependencies: Mapping[str, Any]) -> Tuple[int, Dict[str, Any]]:
    Exception = dependencies['Exception']
    Format = dependencies['Format']
    Mode = dependencies['Mode']
    OSError = dependencies['OSError']
    OUTPUT_DIR = dependencies['OUTPUT_DIR']
    Path = dependencies['Path']
    SELF_TRACKING_TOOLS = dependencies['SELF_TRACKING_TOOLS']
    TOOL_TIMEOUT_SECONDS = dependencies['TOOL_TIMEOUT_SECONDS']
    ValueError = dependencies['ValueError']
    _TURN_ATTACHMENTS = dependencies['_TURN_ATTACHMENTS']
    _TURN_ID = dependencies['_TURN_ID']
    _TURN_SESSION_ID = dependencies['_TURN_SESSION_ID']
    _call_registry_async = dependencies['_call_registry_async']
    _compact_tool_observation = dependencies['_compact_tool_observation']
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
    agent_request = dependencies['agent_request']
    asyncio = dependencies['asyncio']
    available_tools = dependencies['available_tools']
    bridge = dependencies['bridge']
    clean_code_fence = dependencies['clean_code_fence']
    completed = dependencies['completed']
    contains_internal_tool_markup = dependencies['contains_internal_tool_markup']
    context_details = dependencies['context_details']
    dict = dependencies['dict']
    getattr = dependencies['getattr']
    is_tool_name_command = dependencies['is_tool_name_command']
    isinstance = dependencies['isinstance']
    json = dependencies['json']
    len = dependencies['len']
    list = dependencies['list']
    logger = dependencies['logger']
    needs_workspace_reference_for_artifact = dependencies['needs_workspace_reference_for_artifact']
    pdf_image_query = dependencies['pdf_image_query']
    re = dependencies['re']
    resolve_step_inputs = dependencies['resolve_step_inputs']
    schema_by_name = dependencies['schema_by_name']
    step_outputs = dependencies['step_outputs']
    str = dependencies['str']
    tool_to_server = dependencies['tool_to_server']
    tool_to_session = dependencies['tool_to_session']
    type = dependencies['type']
    unique_steps = dependencies['unique_steps']
    urlsplit = dependencies['urlsplit']
    uuid = dependencies['uuid']
    validate_generated_file = dependencies['validate_generated_file']
    validate_html_artifact = dependencies['validate_html_artifact']
    validate_tool_arguments = dependencies['validate_tool_arguments']
    name = step["tool"]
    args = resolve_step_inputs(step["arguments"], step_outputs)
    if not isinstance(args, dict):
        return index, {"tool": name, "purpose": step["purpose"], "ok": False, "error": "Step inputs did not resolve to an object."}
    purpose = step["purpose"]
    server_name = tool_to_server[name]
    call_id = uuid.uuid4().hex[:8]
    self_tracking = name in SELF_TRACKING_TOOLS and server_name in {"web-research", "docker-sandbox"}
    args = dict(args)
    if step.get("input_from"):
        upstream_failed = [
            completed[idx] for idx, prior_step in unique_steps
            if prior_step.get("id") in step.get("input_from", [])
            and idx in completed and not completed[idx].get("ok")
        ]
        if upstream_failed:
            reason = "Skipped this step because a required earlier step did not pass verification."
            await bridge.send({"tool": {"id": call_id, "name": name, "state": "error", "summary": reason}})
            return index, {"tool": name, "purpose": purpose, "ok": False, "error": reason}
    content_key = "html" if name == "create_html_artifact" else "content"
    filename = str(args.get("filename") or "")
    if name == "create_pdf" and pdf_image_query and (
        not isinstance(args.get("images"), list) or not args["images"]
    ):
        reason = "Image search returned no usable results, so I did not create a text-only PDF."
        await bridge.send({"tool": {"id": call_id, "name": name, "state": "error", "summary": reason[:160]}})
        return index, {"tool": name, "purpose": purpose, "ok": False, "error": reason}
    if name in {"docker_run_test", "docker_session_exec", "docker_stage_files", "docker_export_file", "docker_destroy_session"}:
        if not args.get("session_id") and _TURN_SESSION_ID.get():
            args["session_id"] = _TURN_SESSION_ID.get()
        if not args.get("turn_id") and _TURN_ID.get():
            args["turn_id"] = _TURN_ID.get()
    if name in {"docker_run_test", "docker_session_exec", "docker_stage_files"}:
        already_staged = {Path(item).name for item in _TURN_ATTACHMENTS.get()}
        if Path(str(args.get("filename") or "")).name in already_staged:
            args.pop("filename", None)
        raw_files = args.get("files")
        if isinstance(raw_files, str):
            stripped = raw_files.strip()
            if not stripped:
                args.pop("files", None)
            else:
                try:
                    parsed_files = json.loads(stripped) if stripped.startswith(("{", "[")) else None
                except json.JSONDecodeError:
                    parsed_files = None
                if isinstance(parsed_files, list):
                    remaining_files = [item for item in parsed_files if Path(str(item)).name not in already_staged]
                    if remaining_files:
                        args["files"] = remaining_files
                    else:
                        args.pop("files", None)
                elif isinstance(parsed_files, dict):
                    remaining_files = {key: value for key, value in parsed_files.items() if Path(str(key)).name not in already_staged}
                    if remaining_files:
                        args["files"] = remaining_files
                    else:
                        args.pop("files", None)
                elif Path(stripped).name in already_staged:
                    args.pop("files", None)
        elif isinstance(raw_files, list):
            remaining_files = [item for item in raw_files if Path(str(item)).name not in already_staged]
            if remaining_files:
                args["files"] = remaining_files
            else:
                args.pop("files", None)
        elif isinstance(raw_files, dict):
            remaining_files = {key: value for key, value in raw_files.items() if Path(str(key)).name not in already_staged}
            if remaining_files:
                args["files"] = remaining_files
            else:
                args.pop("files", None)
        elif raw_files is not None:
            args.pop("files", None)
    schema_props = (schema_by_name[name].get("parameters") or {}).get("properties")
    if isinstance(schema_props, dict) and schema_props:
        args = {k: v for k, v in args.items() if k in schema_props}
    if name == "create_pdf" and not isinstance(args.get("images"), list):
        args.pop("images", None)
    problems = validate_tool_arguments(schema_by_name[name].get("parameters"), args)
    if problems:
        return index, {"tool": name, "purpose": purpose, "ok": False, "error": "; ".join(problems[:3])}

    if name == "docker_session_exec" and is_tool_name_command(args.get("command"), available_tools):
        invalid_command = str(args.get("command") or "").strip()
        reason = (
            f"'{invalid_command}' is the workspace tool name, not a shell command. "
            "The command field must contain an actual command such as ls, find, grep, sed, or python3."
        )
        raw_output = json.dumps({
            "ok": False,
            "workspace": "Hina shared workspace",
            "cwd": "/workspace",
            "command": invalid_command,
            "exit_code": 2,
            "stdout": "",
            "stderr": reason,
        }, ensure_ascii=False)
        observation = _compact_tool_observation(name, raw_output, purpose, ok=False)
        logger.warning("Rejected workspace tool name used as shell input; scheduling a workspace listing instead")
        return index, observation

    if name == "create_pdf":
        raw_title = str(args.get("title") or "").strip()
        context_topic = str(context_details.get("topic") or "").strip()
        if not raw_title or raw_title.casefold() in {"conversation notes", "requested document", "document"}:
            raw_title = context_topic or "Conversation Notes"
        title = raw_title[:120]
        if not filename or (context_topic and Path(filename).stem.casefold() in {"conversation-notes", "document", "hina-document"}):
            slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:48] or "conversation-notes"
            filename = f"{slug}.pdf"
        if not filename.lower().endswith(".pdf"):
            filename += ".pdf"
        await bridge.emit(status=f"Writing PDF content for {title[:80]}…", icon="FileText")
        if pdf_image_query:
            image_results = args.get("images")
            if not isinstance(image_results, list) or not image_results:
                reason = "Image search returned no usable results, so I did not create a text-only PDF."
                await bridge.send({"tool": {"id": call_id, "name": name, "state": "error", "summary": reason[:160]}})
                return index, {"tool": name, "purpose": purpose, "ok": False, "error": reason}
            args["images"] = image_results[:20]
            document = (
                "# Image gallery\n\n"
                f"This document presents image search results for **{pdf_image_query}**. "
                "Each gallery card contains an embedded image and its available search title and source page.\n\n"
                "The images and captions are included from the returned search results."
            )
            document_error = ""
        else:
            document, document_error = await _generate_document_content(agent_request, title)
        if document_error:
            observation = {"tool": name, "purpose": purpose, "ok": False, "error": document_error[:280]}
            if not self_tracking:
                await bridge.send({"tool": {"id": call_id, "name": name, "state": "error", "summary": document_error[:160]}})
            return index, observation
        args.update({"filename": filename, "title": title, "content": document})

    code_suffixes = {".html", ".htm", ".py", ".sh", ".bash", ".js", ".jsx", ".ts", ".tsx", ".css", ".json", ".csv", ".svg", ".sql", ".xml", ".yaml", ".yml"}
    generate_source = name == "create_html_artifact" or (
        name == "create_file"
        and args.get("encoding", "text") == "text"
        and Path(filename).suffix.casefold() in code_suffixes
    )
    if generate_source:
        output_name = filename or (str(args.get("title") or "artifact") + ".html")
        reference_context = ""
        if step.get("input_from"):
            referenced_outputs = {
                ref: step_outputs[ref]
                for ref in step["input_from"]
                if ref in step_outputs
            }
            if referenced_outputs:
                reference_context = json.dumps(referenced_outputs, ensure_ascii=False, default=str)[:30_000]
        if (
            name == "create_html_artifact"
            and needs_workspace_reference_for_artifact(agent_request)
            and reference_context
            and "--- FILE " not in reference_context
        ):
            observation = {
                "tool": name,
                "purpose": purpose,
                "ok": False,
                "error": "I couldn't find a matching workspace configuration file with readable contents. Which file should I use before creating the form?",
            }
            await bridge.send({"tool": {"id": call_id, "name": name, "state": "error", "summary": observation["error"]}})
            return index, observation
        source, generation_error = await _generate_artifact_source(
            agent_request,
            output_name,
            str(args.get(content_key) or ""),
            reference_context=reference_context,
        )
        if generation_error:
            observation = {"tool": name, "purpose": purpose, "ok": False, "error": generation_error[:280]}
            if not self_tracking:
                await bridge.send({"tool": {"id": call_id, "name": name, "state": "error", "summary": generation_error[:160]}})
            return index, observation
        args[content_key] = source
    elif name == "create_file" and args.get("encoding", "text") == "text":
        title = Path(filename or "notes.txt").stem.replace("-", " ").replace("_", " ")
        if Path(filename).suffix.casefold() == ".csv":
            document, document_error = await _generate_artifact_source(agent_request, filename or "data.csv", str(args.get("content") or ""))
        else:
            document, document_error = await _generate_document_content(agent_request, title or "Requested File")
        if document_error:
            observation = {"tool": name, "purpose": purpose, "ok": False, "error": document_error[:280]}
            await bridge.send({"tool": {"id": call_id, "name": name, "state": "error", "summary": document_error[:160]}})
            return index, observation
        args["content"] = document
    event_args = dict(args)
    if name == "read_website":
        host = urlsplit(str(args.get("url") or "")).hostname or "website"
        event_args = {"source": host, "purpose": purpose}
    if isinstance(event_args.get(content_key), str):
        event_args[content_key] = f"{len(event_args[content_key]):,} characters"
    if name == "create_pdf" and isinstance(event_args.get("images"), list):
        event_args["images"] = f"{len(event_args['images'])} image search result(s)"
    if not self_tracking:
        await bridge.send({"tool": {"id": call_id, "name": name, "state": "running", "args": event_args}})
    should_validate = name == "create_html_artifact" or (
        name == "create_file" and args.get("encoding", "text") == "text"
        and Path(filename).suffix.casefold() in {".html", ".htm", ".py", ".sh", ".bash", ".json", ".csv", ".svg"}
    )
    if should_validate and isinstance(args.get(content_key), str):
        source = str(args[content_key])
        problems = validate_html_artifact(source) if name == "create_html_artifact" else validate_generated_file(filename, source)
        if problems:
            repair = await _call_registry_async(
                prompt=(
                    "Repair the supplied generated file so it is complete, readable, and valid. "
                    "Remove all assistant narration, repeated plans, and status sentences from source files. "
                    "Return only the entire corrected file content, with no explanation or Markdown fence. "
                    "For HTML, include <!doctype html>, complete head and body sections, closed tags, and readable indentation."
                ),
                query=json.dumps({"filename": filename or "artifact.html", "validation_issues": problems, "source": source}, ensure_ascii=False),
                mode=Mode.CODE,
                fmt=Format.TEXT,
                max_tokens=16384,
            )
            repaired = clean_code_fence(repair.text) if repair.ok else ""
            if contains_internal_tool_markup(repaired) or _looks_like_generation_refusal(repaired):
                repaired = ""
            remaining = validate_html_artifact(repaired) if name == "create_html_artifact" else validate_generated_file(filename, repaired)
            if not repair.ok or remaining:
                reason = "; ".join(remaining or problems)
                raw_output = json.dumps({"error": f"Generated file did not pass validation: {reason}"}, ensure_ascii=False)
                observation = _compact_tool_observation(name, raw_output, purpose, ok=False)
                if not self_tracking:
                    await bridge.send({"tool": {"id": call_id, "name": name, "state": "error", "summary": observation.get("error", "File validation failed.")}})
                return index, observation
            args[content_key] = repaired
    timeout_seconds = (
        image_search_timeout_seconds(args.get("max_results", 20), TOOL_TIMEOUT_SECONDS.get(name, 35))
        if name == "search_images" else TOOL_TIMEOUT_SECONDS.get(name, 35)
    )
    try:
        result = await asyncio.wait_for(
            tool_to_session[name].call_tool(name, args),
            timeout=timeout_seconds,
        )
        raw_output = _extract_mcp_text(result)
        tool_ok = not getattr(result, "isError", False)
    except asyncio.CancelledError:
        raise
    except Exception as tool_error:
        timeout = timeout_seconds
        raw_output = (
            f"The action timed out after {timeout} seconds."
            if isinstance(tool_error, asyncio.TimeoutError)
            else f"{type(tool_error).__name__}: {tool_error}"
        )
        tool_ok = False

    parsed_output = _parse_tool_payload(raw_output)
    observation = _compact_tool_observation(name, raw_output, purpose, ok=tool_ok, user_request=agent_request)
    if observation.get("ok") and name in {"create_pdf", "create_file", "create_zip", "create_html_artifact", "docker_export_file"}:
        created_name = ""
        if isinstance(parsed_output, dict):
            created_name = str(parsed_output.get("filename") or "")
        if not created_name:
            created_name = filename or str(args.get("filename") or "")
        if name == "docker_export_file":
            # Exported workspace files can be binary formats (for example .npy)
            # that the document-oriented inspect_file tool cannot validate. The
            # export tool has already copied the artifact; verify that exact copy
            # exists inside the public outputs directory instead of rejecting and
            # deleting it because a document verifier is unavailable.
            try:
                output_root = OUTPUT_DIR.resolve()
                exported_path = (output_root / created_name).resolve()
                exported_path.relative_to(output_root)
                exists = exported_path.is_file()
            except (OSError, ValueError):
                exists = False
            verification = {
                "ok": exists,
                "reason": "Download is ready." if exists else "The exported file was not found in the downloads folder.",
            }
        else:
            verifier_session = tool_to_session.get("inspect_file")
            verification = await _verify_created_file(
                verifier_session, created_name, agent_request,
                expected_images=1 if name == "create_pdf" and pdf_image_query else 0,
            )
        if not verification.get("ok") and name == "create_pdf" and verification.get("repair_note"):
            repaired_content, repair_error = await _generate_document_content(
                agent_request, str(args.get("title") or "Conversation Notes"),
                repair_note=str(verification.get("repair_note") or ""),
            )
            if repaired_content and not repair_error:
                await bridge.emit(status="Repairing the PDF once, then checking it again…", icon="FileText")
                args["content"] = repaired_content
                try:
                    repaired_result = await asyncio.wait_for(
                        tool_to_session[name].call_tool(name, args), timeout=TOOL_TIMEOUT_SECONDS.get(name, 35),
                    )
                    repaired_raw = _extract_mcp_text(repaired_result)
                    if not getattr(repaired_result, "isError", False):
                        parsed_output = _parse_tool_payload(repaired_raw)
                        raw_output = repaired_raw
                        created_name = str(parsed_output.get("filename") or created_name) if isinstance(parsed_output, dict) else created_name
                        observation = _compact_tool_observation(name, raw_output, purpose, ok=True)
                        verification = await _verify_created_file(
                            verifier_session, created_name, agent_request,
                            expected_images=1 if name == "create_pdf" and pdf_image_query else 0,
                        )
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Bounded PDF repair failed")
        if not verification.get("ok"):
            _remove_unverified_output(created_name)
            observation["ok"] = False
            observation["error"] = str(verification.get("reason") or "The created file did not pass verification.")[:280]
        else:
            observation["verification"] = str(verification.get("reason") or "Passed")[:200]
            if name == "create_html_artifact" and isinstance(args.get("html"), str):
                await bridge.emit(artifact={
                    "id": f"html-{uuid.uuid4().hex[:10]}",
                    "title": str(args.get("title") or "HTML artifact")[:120],
                    "kind": "html",
                    "language": "html",
                    "content": str(args["html"]),
                })
    if step.get("id"):
        step_outputs[str(step["id"])] = parsed_output if parsed_output not in (None, "") else observation
    if step.get("output_key"):
        step_outputs[str(step["output_key"])] = parsed_output if parsed_output not in (None, "") else observation
    if name == "play_music":
        tracks = _music_tracks(raw_output)
        if tracks:
            observation["summary"] = f"Playing {tracks[0]['title']} · {len(tracks) - 1} related tracks cached"
    if not self_tracking:
        status = "ok" if observation.get("ok") else "error"
        summary = str(observation.get("error") or observation.get("tool_summary") or observation.get("summary") or status).splitlines()[0][:160]
        await bridge.send({"tool": {"id": call_id, "name": name, "state": status, "summary": summary}})
    if server_name == "music":
        playback_event = _music_playback_event(name, args, raw_output)
        if playback_event:
            await bridge.send(_music_wire_event(playback_event))
    return index, observation
