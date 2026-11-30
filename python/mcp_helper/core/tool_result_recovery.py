"""Focused execution phase extracted from the planner-driven agent workflow."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping

async def recover_tool_results(state: Mapping[str, Any]) -> Dict[str, Any]:
    """Run this workflow phase with the turn-scoped runtime collaborators."""
    Format = state['Format']
    JSONSanitizer = state['JSONSanitizer']
    MAX_PLANNED_TOOL_CALLS = state['MAX_PLANNED_TOOL_CALLS']
    Mode = state['Mode']
    _call_registry_async = state['_call_registry_async']
    _create_research_pdf = state['_create_research_pdf']
    _docker_ledger = state['_docker_ledger']
    _pdf_research_matches = state['_pdf_research_matches']
    _relevant_pdf_links = state['_relevant_pdf_links']
    agent_request = state['agent_request']
    bridge = state['bridge']
    classify_tool_failure = state['classify_tool_failure']
    context_details = state['context_details']
    context_discussion_query = state['context_discussion_query']
    discussion_query = state['discussion_query']
    execute_step = state['execute_step']
    is_web_search_followup = state['is_web_search_followup']
    json = state['json']
    observations = state['observations']
    pdf_query = state['pdf_query']
    re = state['re']
    research_pdf_search_query = state['research_pdf_search_query']
    schema_by_name = state['schema_by_name']
    tool_to_session = state['tool_to_session']
    unique_steps = state['unique_steps']
    user_text = state['user_text']
    web_search_quality = state['web_search_quality']
    failed_steps = [
        obs for obs in observations
        if not obs.get("ok")
        and not obs.get("ignored")
        and obs.get("tool") not in {"docker_session_exec", "docker_run_test", "create_pdf"}
    ]
    if failed_steps and not bridge.cancelled:
        first_fail = failed_steps[0]
        ftool = first_fail.get("tool")
        failed_arguments = first_fail.get("arguments")
        if not isinstance(failed_arguments, dict):
            matching_step = next(
                (
                    step for _, step in unique_steps
                    if step.get("tool") == ftool
                    and str(step.get("purpose") or "") == str(first_fail.get("purpose") or "")
                ),
                None,
            )
            failed_arguments = dict((matching_step or {}).get("arguments") or {})
        failure_class = classify_tool_failure(first_fail)
        retryable_failure = failure_class == "invalid_arguments"
        if isinstance(ftool, str) and ftool in tool_to_session and retryable_failure:
            retry_res = await _call_registry_async(
                prompt=(
                    "A tool step failed. Use the actual error to classify it and choose corrected arguments only if the failure "
                    "is caused by invalid arguments that can be corrected from the tool schema. Do not guess a replacement path "
                    "without observed workspace evidence or repeat the same operation or arguments. "
                    "If the failure needs a missing utility, permission change, wait, or unavailable service, return skip=true "
                    'so the controller can use another route. Return ONLY JSON: {"skip": bool, "arguments": object}.'
                ),
                query=json.dumps({
                    "user_request": agent_request[:2000],
                    "tool": ftool,
                    "failure_class": failure_class,
                    "error": str(first_fail.get("error") or first_fail.get("summary") or "")[:600],
                    "failed_arguments": failed_arguments,
                    "schema": schema_by_name.get(ftool, {}).get("parameters", {}),
                }, ensure_ascii=False, default=str),
                mode=Mode.COMMAND,
                fmt=Format.JSON,
                json_schema_hint={
                    "type": "object",
                    "properties": {"skip": {"type": "boolean"}, "arguments": {"type": "object"}},
                    "required": ["skip", "arguments"],
                },
                max_tokens=500,
            )
            retry_plan = retry_res.data if retry_res.ok and isinstance(retry_res.data, dict) else (
                JSONSanitizer.extract_and_parse(retry_res.text) if retry_res.ok else None
            )
            corrected_arguments = retry_plan.get("arguments") if isinstance(retry_plan, dict) else None
            if (
                isinstance(retry_plan, dict)
                and not retry_plan.get("skip")
                and isinstance(corrected_arguments, dict)
                and corrected_arguments != failed_arguments
            ):
                await bridge.emit(status=f"Correcting the {failure_class.replace('_', ' ')} issue…", icon="Wrench")
                _, retry_obs = await execute_step(
                    len(unique_steps) + len(observations) + 1,
                    {
                        "id": f"retry_{ftool}",
                        "action": ftool,
                        "purpose": f"Retry {ftool} once with corrected arguments after a {failure_class.replace('_', ' ')} error.",
                        "tool": ftool,
                        "arguments": corrected_arguments,
                        "input_from": [],
                        "output_key": f"retry_{ftool}_result",
                    },
                )
                if retry_obs.get("ok"):
                    first_fail["ignored"] = True
                observations.append(retry_obs)

    web_result = next(
        (item for item in reversed(observations) if item.get("tool") == "web_search" and item.get("ok") and not item.get("ignored")),
        None,
    )
    search_retry_failure = ""
    if web_result and not pdf_query and not bridge.cancelled and "web_search" in tool_to_session:
        context_topic = str(context_details.get("topic") or "").strip()
        contextual_web_followup = context_details.get("source") == "recent_turn" and is_web_search_followup(user_text)
        if discussion_query:
            search_topic = discussion_query
        elif contextual_web_followup:
            search_topic = context_discussion_query or context_topic
        else:
            search_topic = str(web_result.get("query") or user_text).strip()
        search_intent = user_text
        if contextual_web_followup:
            search_intent = f"{user_text} {context_details.get('previous_user_request', '')}"
        first_quality = web_search_quality(search_topic, web_result, search_intent)
        if not first_quality.get("useful"):
            retry_query = discussion_query or search_topic
            if not retry_query and context_topic:
                retry_query = context_topic
            retry_query = re.sub(r"\s+", " ", str(retry_query)).strip()[:240]
            if retry_query and retry_query == str(web_result.get("query") or "").strip():
                qualifier = "player reactions discussion reviews" if re.search(
                    r"\b(?:thought|think|opinion|opinions|reception|reaction|reviews?)\b", user_text, re.I
                ) else "reliable sources detailed reporting"
                retry_query = f"{retry_query} {qualifier}"[:300]
            if retry_query:
                await bridge.emit(status="Those results missed the topic; searching the resolved subject…", icon="Globe")
                _, retry_observation = await execute_step(
                    len(unique_steps) + 1,
                    {
                        "purpose": "Search the resolved subject again because the first results were not sufficiently relevant.",
                        "tool": "web_search",
                        "arguments": {"query": retry_query, "max_sources": 8, "max_images": 0, "fast": False},
                    },
                )
                retry_quality = web_search_quality(search_topic, retry_observation, search_intent)
                if not retry_observation.get("ok") or not retry_quality.get("useful"):
                    retry_observation["ignored"] = True
                    observations.append(retry_observation)
                    second_qualifier = (
                        "community reviews discussion"
                        if re.search(r"\b(?:thought|think|opinion|opinions|reception|reaction|reviews?)\b", search_intent, re.I)
                        else "official documentation primary sources"
                    )
                    second_query = f"{retry_query} {second_qualifier}"[:320]
                    await bridge.emit(status="The second search was still thin; checking another source angle…", icon="Globe")
                    _, second_observation = await execute_step(
                        len(unique_steps) + 2,
                        {
                            "purpose": "Use a different source angle after the focused retry still lacked enough topic-matched evidence.",
                            "tool": "web_search",
                            "arguments": {"query": second_query, "max_sources": 8, "max_images": 0, "fast": False},
                        },
                    )
                    second_quality = web_search_quality(search_topic, second_observation, search_intent)
                    if second_observation.get("ok") and second_quality.get("useful"):
                        retry_observation = second_observation
                        retry_quality = second_quality
                    else:
                        second_observation["ignored"] = True
                        observations.append(second_observation)
                        web_result["ignored"] = True
                        search_retry_failure = "I couldn't find enough on-topic sources after two focused retries."
                        web_result = None
                if web_result is not None and retry_observation.get("ok") and retry_quality.get("useful"):
                    old_urls = {
                        str(link.get("url") or "").rstrip("/") for link in web_result.get("links", [])
                        if isinstance(link, dict)
                    }
                    new_urls = {
                        str(link.get("url") or "").rstrip("/") for link in retry_observation.get("links", [])
                        if isinstance(link, dict)
                    }
                    web_result["ignored"] = True
                    for prior in observations:
                        if prior.get("tool") == "read_website" and str(prior.get("url") or "").rstrip("/") in old_urls - new_urls:
                            prior["ignored"] = True
                    observations.append(retry_observation)
                    web_result = retry_observation
            else:
                web_result["ignored"] = True
                search_retry_failure = "The search results did not contain enough on-topic evidence to answer reliably."
                web_result = None
    if (
        pdf_query
        and not bridge.cancelled
        and "web_search" in tool_to_session
        and not _pdf_research_matches(pdf_query, web_result or {})
    ):
        retry_query = research_pdf_search_query(pdf_query)
        if re.search(r"\broadmap\b", pdf_query, re.I):
            retry_query += " university syllabus official course sequence"
        else:
            retry_query += " research reports announcements"
        await bridge.emit(status="The first results missed the topic; trying a more focused search…", icon="Globe")
        _, retry_observation = await execute_step(
            len(unique_steps) + 1,
            {
                "purpose": "Retry with a topic-focused query because the first results did not match the requested PDF topic.",
                "tool": "web_search",
                "arguments": {"query": retry_query, "max_sources": 8, "max_images": 0, "fast": False},
            },
        )
        observations.append(retry_observation)
        web_result = retry_observation
    if (
        pdf_query
        and not bridge.cancelled
        and "read_website" in tool_to_session
        and web_result
        and web_result.get("ok")
    ):
        read_urls = {
            str(item.get("url") or "").rstrip("/")
            for item in observations
            if item.get("tool") == "read_website" and item.get("ok")
        }
        for link in _relevant_pdf_links(pdf_query, web_result)[:2]:
            url = str(link.get("url") or "").strip()
            if not url or url.rstrip("/") in read_urls:
                continue
            await bridge.emit(status=f"Reading a relevant source: {str(link.get('title') or 'article')[:70]}…", icon="Globe")
            _, source_observation = await execute_step(
                len(unique_steps) + len(observations) + 1,
                {
                    "purpose": "Read a search result that matched the requested PDF topic.",
                    "tool": "read_website",
                    "arguments": {"url": url, "max_chars": 6500},
                },
            )
            observations.append(source_observation)
            if source_observation.get("ok"):
                read_urls.add(url.rstrip("/"))
    if (
        not bridge.cancelled
        and len(unique_steps) < MAX_PLANNED_TOOL_CALLS
        and "read_website" in tool_to_session
        and web_result
        and web_result.get("ok")
        and web_result.get("links")
    ):
        already_read = {
            str(item.get("url") or "").rstrip("/")
            for item in observations if item.get("tool") == "read_website" and item.get("ok")
        }
        remaining_reads = max(0, min(2, MAX_PLANNED_TOOL_CALLS - len(unique_steps) - len(already_read)))
        sources = [
            item for item in web_result["links"]
            if isinstance(item, dict) and str(item.get("url") or "").startswith(("https://", "http://"))
            and str(item.get("url") or "").rstrip("/") not in already_read
        ][:remaining_reads]
        for source in sources:
            await bridge.emit(status=f"Reading a strong source page: {str(source.get('title') or 'source')[:70]}…", icon="Globe")
            _, source_observation = await execute_step(
                len(unique_steps) + len(observations) + 1,
                {
                    "purpose": "Read a strong search result page to verify details beyond its search snippet.",
                    "tool": "read_website",
                    "arguments": {"url": source["url"], "max_chars": 7000},
                },
            )
            observations.append(source_observation)
            if source_observation.get("ok"):
                already_read.add(str(source.get("url") or "").rstrip("/"))

    pdf_failure = ""
    if pdf_query and not bridge.cancelled:
        pdf_observation = await _create_research_pdf(
            pdf_query,
            user_text,
            observations,
            tool_to_session.get("create_pdf"),
        )
        observations.append(pdf_observation)
        if not pdf_observation.get("ok"):
            pdf_failure = str(pdf_observation.get("error") or "The requested PDF could not be created.")

    docker_session = tool_to_session.get("docker_session_exec") or tool_to_session.get("docker_run_test")
    ledger = _docker_ledger(observations)
    return {
        "docker_session": docker_session,
        "ledger": ledger,
        "pdf_failure": pdf_failure,
        "search_retry_failure": search_retry_failure,
    }
