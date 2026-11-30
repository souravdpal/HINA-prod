"""Focused Hina workflow handlers with injectable runtime dependencies."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

async def _synthesize_and_emit(
    user_request: str,
    observations: List[Dict[str, Any]],
    *,
    context: Optional[Dict[str, Any]] = None,
    file_query: Optional[str] = None,
    file_ext: str = ".txt",
    file_stem: Optional[str] = None,
    task_scope: Optional[Dict[str, Any]] = None,
    completion_review: Optional[Dict[str, Any]] = None,
    failure_detail: Optional[str] = None,
    search_retry_failure: Optional[str] = None,
    uninvoked_tools: Optional[List[str]] = None,
    dependencies: Mapping[str, Any],
) -> None:
    Format = dependencies['Format']
    Mode = dependencies['Mode']
    _DATA_ANALYSIS_REQUEST_RE = dependencies['_DATA_ANALYSIS_REQUEST_RE']
    _TURN_ATTACHMENTS = dependencies['_TURN_ATTACHMENTS']
    _call_registry_async = dependencies['_call_registry_async']
    _clean_model_answer = dependencies['_clean_model_answer']
    _deterministic_research_answer = dependencies['_deterministic_research_answer']
    _docker_ledger = dependencies['_docker_ledger']
    _evaluate_observations = dependencies['_evaluate_observations']
    _friendly_ai_failure = dependencies['_friendly_ai_failure']
    _is_file_tool_request = dependencies['_is_file_tool_request']
    _log_ai_failure = dependencies['_log_ai_failure']
    _normalize_links = dependencies['_normalize_links']
    _observation_assets = dependencies['_observation_assets']
    _review_answer_against_evidence = dependencies['_review_answer_against_evidence']
    _save_text_file = dependencies['_save_text_file']
    _synthesis_prompt = dependencies['_synthesis_prompt']
    asyncio = dependencies['asyncio']
    bridge = dependencies['bridge']
    disclose_incomplete_review = dependencies['disclose_incomplete_review']
    infer_image_query = dependencies['infer_image_query']
    infer_pdf_image_query = dependencies['infer_pdf_image_query']
    is_explicit_history_request = dependencies['is_explicit_history_request']
    is_memory_request = dependencies['is_memory_request']
    json = dependencies['json']
    logger = dependencies['logger']
    quote = dependencies['quote']
    re = dependencies['re']
    uuid = dependencies['uuid']
    observations = [item for item in observations if not item.get("ignored")]
    created_files = []
    seen_files: set[str] = set()
    for item in observations:
        if not item.get("ok") or item.get("tool") not in {"create_file", "create_pdf", "create_zip", "create_html_artifact", "docker_export_file"}:
            continue
        metadata = item.get("file") if isinstance(item.get("file"), dict) else {}
        filename = str(metadata.get("file_name") or "")
        if not filename:
            filename = next((
                str(link.get("title") or "").removeprefix("Download ")
                for link in item.get("links", [])
                if isinstance(link, dict) and str(link.get("url") or "").startswith("/api/outputs/")
            ), "")
        if filename and filename in seen_files:
            continue
        if filename:
            seen_files.add(filename)
        created_files.append(item)
    if created_files and not _DATA_ANALYSIS_REQUEST_RE.search(user_request):
        downloads: list[str] = []
        for item in created_files:
            filename = ""
            download_url = ""
            metadata = item.get("file") if isinstance(item.get("file"), dict) else {}
            filename = str(metadata.get("file_name") or "")
            download_url = str(metadata.get("download_url") or "")
            for link in item.get("links", []):
                if isinstance(link, dict) and str(link.get("url", "")).startswith("/api/outputs/"):
                    filename = filename or str(link.get("title", "")).removeprefix("Download ")
                    download_url = str(link["url"])
                    break
            if not download_url and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,119}", filename):
                download_url = f"/api/outputs/{quote(filename)}"
            if download_url:
                download_title = f"Download {filename or 'file'}"
                downloads.append(f"- [{download_title}]({download_url})")
        is_html = any(item.get("tool") == "create_html_artifact" for item in created_files)
        answer = "Created the requested file" + ("s" if len(created_files) > 1 else "") + "."
        if is_html:
            answer += " The HTML page is open in the live preview."
        for item in created_files:
            count = item.get("embedded_images")
            if item.get("tool") == "create_pdf" and isinstance(count, int) and count > 0:
                answer += f" The PDF includes {count} embedded image{'s' if count != 1 else ''}."
                failed_images = item.get("failed_images")
                if isinstance(failed_images, int) and failed_images > 0:
                    answer += f" {failed_images} other search result{'s' if failed_images != 1 else ''} could not be loaded."
        if downloads:
            answer += "\n\n" + "\n".join(downloads)
        else:
            answer += " The file was verified, but I couldn't prepare its download link."
        if completion_review and completion_review.get("passed") is not True:
            answer = disclose_incomplete_review(answer, completion_review)
        await bridge.emit(text=answer, done=True)
        return
    image_pdf_requested = infer_pdf_image_query(user_request) is not None
    if image_pdf_requested:
        _, image_results = _observation_assets(observations)
        creation_failure = next(
            (str(item.get("error") or "The PDF could not be created.") for item in reversed(observations)
             if item.get("tool") == "create_pdf" and not item.get("ok")),
            failure_detail or "The PDF could not be created.",
        )
        answer = f"I couldn't deliver the requested image PDF: {creation_failure}"
        if image_results:
            answer += " I did find image results, shown below."
            await bridge.emit(text=answer, images=image_results, done=True)
        else:
            await bridge.emit(text=answer, done=True)
        return
    if file_query and file_ext == ".md":
        user_request += (
            " Write the answer as concise, well-structured Markdown notes: a title, short sections with"
            " bullet points, and a Sources list."
        )
    links, images = _observation_assets(observations)
    image_tool_was_used = any(item.get("tool") in {"search_images", "scrape_images_from_url"} for item in observations)
    other_tools_used = any(item.get("tool") not in {"search_images", "scrape_images_from_url", None} for item in observations)
    if (infer_image_query(user_request) or image_tool_was_used) and not image_pdf_requested and not other_tools_used:
        if images:
            count_match = re.search(
                r"\b([\d,]+)\s+(?:images?|pics?|pictures?|photos?|photographs?)\b",
                user_request,
                re.IGNORECASE,
            )
            try:
                requested_count = int(count_match.group(1).replace(",", "")) if count_match else None
            except (ValueError, OverflowError):
                requested_count = None
            image_obs = [
                item for item in observations
                if not item.get("ignored") and item.get("tool") in {"search_images", "scrape_images_from_url"} and item.get("ok")
            ]
            if len(image_obs) > 1:
                labels = [
                    str(item.get("query") or item.get("purpose") or f"Search {idx}").strip()
                    for idx, item in enumerate(image_obs, 1)
                ]
                summary_text = (
                    f"I found {len(images):,} of {requested_count:,} requested images."
                    if requested_count is not None and len(images) < requested_count
                    else "Combined image results for:\n" + "\n".join(f"- **{lbl}**" for lbl in labels)
                )
                await bridge.emit(text=summary_text, images=images, done=True)
            else:
                if requested_count is not None and len(images) < requested_count:
                    await bridge.emit(
                        text=f"I found {len(images):,} of {requested_count:,} requested images.",
                        images=images,
                        done=True,
                    )
                else:
                    await bridge.emit(images=images, done=True)
        else:
            await bridge.emit(text="No image results were returned.", done=True)
        return
    context_for_answer = {
        key: str(value)[:1800]
        for key, value in (context or {}).items()
        if key in {"topic", "previous_user_request", "previous_answer", "target_format"}
    }
    evaluation_request = "\n".join(
        part for part in [
            user_request,
            str(context_for_answer.get("previous_user_request") or ""),
        ] if part
    )
    ledger = _docker_ledger(observations)
    evidence = {
        "observations": observations[-8:],
        "docker_ledger": ledger[-10:],
        "task_scope": task_scope or {},
        "completion_review": completion_review or {},
        "docker_final_ok": bool(ledger) and ledger[-1].get("ok") is True,
        "evaluation": _evaluate_observations(evaluation_request, observations),
        "uninvoked_tools": uninvoked_tools or [],
        "planning_note": failure_detail or "",
        "chat_context": context_for_answer,
    }
    if is_memory_request(user_request) and not re.search(
        r"\b(?:search\s+(?:online|the\s+web)|web\s+search|research\s+online|look\s+up\s+online)\b",
        user_request,
        re.I,
    ):
        memory_observations = [
            item for item in observations
            if item.get("tool") in {"search_saved_memories", "search_past_chats"}
        ]
        failed = [item for item in memory_observations if not item.get("ok")]
        matches = [
            {key: value for key, value in match.items() if key in {"fact", "user_statement", "direct_user_statement", "assistant_reply", "date", "score"}}
            for item in memory_observations
            for match in (item.get("matches") if isinstance(item.get("matches"), list) else [])
            if isinstance(match, dict) and isinstance(match.get("score"), (int, float)) and match["score"] >= 0.25
        ]
        if not is_explicit_history_request(user_request) and any(match.get("direct_user_statement") for match in matches):
            matches = [match for match in matches if match.get("direct_user_statement")][:3]
        if failed and not matches:
            await bridge.emit(text="I couldn't access saved memories or past conversations to answer that just now.", done=True)
            return
        if not matches:
            await bridge.emit(text="I couldn't find that in saved memories or earlier conversations.", done=True)
            return
        memory_result = await _call_registry_async(
            prompt=(
                "Answer the user's question using only the supplied memory matches. Give the fact or preference directly in one or two sentences. "
                "Never narrate searching, mention a database or retrieval process, list unrelated memories, or repeat URLs and source lists from an old assistant reply. "
                "Include a conversation date only when the user explicitly asks when it was said. If matches conflict, say so briefly and give the conflicting statements."
            ),
            query=json.dumps({"question": user_request[:800], "memory_matches": matches[:6]}, ensure_ascii=False),
            mode=Mode.HUMAN,
            fmt=Format.TEXT,
            max_tokens=240,
        )
        memory_answer = _clean_model_answer(memory_result.text) if memory_result.ok else ""
        if not memory_answer:
            memory_answer = "I found a relevant past statement, but couldn't reliably extract the answer from it."
        await bridge.emit(text=memory_answer, done=True)
        return
    if search_retry_failure and not links and not images:
        await bridge.emit(text=search_retry_failure, done=True)
        return
    query = json.dumps({"user_request": user_request, "context": context_for_answer, "evidence": evidence}, ensure_ascii=False, default=str)
    answer = ""
    result = None
    if not answer:
        try:
            result = await _call_registry_async(
                prompt=_synthesis_prompt(),
                query=query,
                mode=Mode.SUMMARIZER,
                fmt=Format.TEXT,
                max_tokens=1200,
            )
            _log_ai_failure(result, "response synthesis")
            if result.ok:
                answer = _clean_model_answer(result.text)
        except Exception as synthesis_error:
            logger.warning("Response synthesis raised an error; using evidence fallback: %s", str(synthesis_error)[:220])

    if not answer:
        file_task = bool(_TURN_ATTACHMENTS.get()) or _is_file_tool_request(user_request) or any(
            str(item.get("tool") or "").startswith("docker_")
            for item in observations
        )
        if file_task:
            if result and not result.ok:
                answer = "I couldn't prepare a reliable analysis of the requested file because " + _friendly_ai_failure(result.error)
            else:
                last_workspace = next((
                    item for item in reversed(observations)
                    if item.get("tool") in {"docker_session_exec", "docker_run_test"}
                ), None)
                if last_workspace:
                    output = last_workspace.get("output") if isinstance(last_workspace.get("output"), dict) else {}
                    exit_code = output.get("exit_code")
                    detail = str(output.get("stderr") or last_workspace.get("error") or "").strip()
                    detail = "\n".join(line.strip() for line in detail.splitlines() if line.strip())[:700]
                    if exit_code not in (None, 0):
                        answer = f"The latest workspace command failed with exit code {exit_code}."
                        if detail:
                            answer += f"\n\n{detail}"
                    elif exit_code == 0:
                        answer = "The workspace command completed with exit code 0, but I couldn't prepare a reliable summary of the result. The full output is available in Tool Activity."
                    else:
                        answer = "I couldn't prepare a reliable analysis of the requested file from the available workspace evidence."
                else:
                    answer = "I couldn't prepare a reliable analysis of the requested file from the available evidence."
        elif observations:
            music_summary = next((
                str(item.get("summary")) for item in observations
                if item.get("tool") in {"play_music", "pause_music", "stop_music"} and item.get("summary")
            ), None)
            if music_summary and not links and not images:
                answer = music_summary
            elif links or images:
                answer = _deterministic_research_answer(observations, user_request) or (
                    "I gathered results, but couldn't prepare a reliable summary because the available "
                    "AI models did not return a usable final answer. The source links and images are attached."
                )
            else:
                answer = "I couldn't prepare a reliable summary, and the search returned no usable sources or images."
        else:
            answer = _friendly_ai_failure(result.error if result and not result.ok else "empty synthesis")

    if answer and result and result.ok:
        answer = await _review_answer_against_evidence(
            user_request,
            answer,
            evidence,
            context_for_answer,
            task_scope,
            completion_review,
        )

    output_links = [item for item in links if str(item.get("url") or "").startswith("/api/outputs/")]
    source_links = [item for item in links if not str(item.get("url") or "").startswith("/api/outputs/")]
    if source_links and not re.search(r"^#{1,3}\s+Sources\b", answer, flags=re.IGNORECASE | re.MULTILINE):
        unreferenced_links = [item for item in source_links if item["url"] not in answer]
    else:
        unreferenced_links = []
    if unreferenced_links:
        answer += "\n\n### Sources\n" + "\n".join(
            f"- [{item['title']}]({item['url']})" for item in unreferenced_links[:3]
        )
    unmentioned_outputs = [item for item in output_links if item["url"] not in answer]
    if unmentioned_outputs:
        answer += "\n\n### Files\n" + "\n".join(
            f"- [{item['title']}]({item['url']})" for item in unmentioned_outputs[:6]
        )

    if file_query and not source_links:
        answer += "\n\nI didn't create a file because the research returned no usable results."
        file_query = None

    if file_query:
        file_content = answer
        if links and not re.search(r"^#{0,3}\s*Sources\b", file_content, flags=re.IGNORECASE | re.MULTILINE):
            if file_ext == ".md":
                file_content += "\n\n## Sources\n" + "\n".join(
                    f"- [{item['title']}]({item['url']})" for item in links[:6]
                )
            else:
                file_content += "\n\nSources\n" + "\n".join(
                    f"- {item['title']}: {item['url']}" for item in links[:6]
                )
        file_id = uuid.uuid4().hex[:8]
        file_title = file_stem or f"Research {file_query[:72]}"
        await bridge.emit(tool={
            "id": file_id,
            "name": "save_text_file",
            "state": "running",
            "args": {"title": file_title, "content": f"{len(file_content)} characters"},
        })
        try:
            save_output = await asyncio.wait_for(
                asyncio.to_thread(_save_text_file, file_title, file_content, file_ext),
                timeout=15,
            )
            saved = json.loads(save_output)
            download_url = saved.get("download_url")
            filename = saved.get("filename")
            if isinstance(download_url, str) and isinstance(filename, str):
                links = _normalize_links([{"url": download_url, "title": f"Download {filename}"}, *links])
                answer += f"\n\n[Download {filename}]({download_url})"
                await bridge.emit(tool={
                    "id": file_id,
                    "name": "save_text_file",
                    "state": "ok",
                    "summary": f"Saved {filename}",
                })
            else:
                raise RuntimeError("The file was saved, but its download link could not be prepared.")
        except Exception as save_error:
            await bridge.emit(tool={
                "id": file_id,
                "name": "save_text_file",
                "state": "error",
                "summary": str(save_error).splitlines()[0][:120],
            })
            answer += f"\n\nI couldn't save the text file: {str(save_error).splitlines()[0]}"

    if completion_review and completion_review.get("passed") is not True:
        answer = disclose_incomplete_review(answer, completion_review)
    download_links = [link for link in links if str(link.get("url", "")).startswith("/api/outputs/")]
    await bridge.emit(
        text=answer,
        links=download_links,
        images=images if images else None,
        done=True,
    )

