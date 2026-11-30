import asyncio
from contextvars import ContextVar
import json
import re
import shlex
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import core.model_host as model_host
import core.agent_entry as agent_entry
import docker_mcp
import tools.file_tools as file_tools
from core.agent_loop import PLAN_SCHEMA, resolve_step_inputs, validate_agent_plan
from core.context_engine import resolve_contextual_followup
from core.evidence import _deterministic_research_answer, _evaluate_observations
from core.history import search_history, store_turn
from core.mcp_manager import build_capability_manifest, get_capabilities_summary
from core.planning import (
    _fallback_plan,
    _likely_mcp_servers,
    is_project_build_request,
    needs_workspace_reference_for_artifact,
    workspace_reference_read_command,
)
from core.skill_loader import load_skill, render_skill_playbooks
from core.task_verification import (
    classify_tool_failure,
    deterministic_workspace_recovery_command,
    disclose_incomplete_review,
    is_tool_name_command,
    requirements_for_scope,
    validate_completion_review,
)
from core.llm_client import Format, ModelSpec, Mode, ModelRegistry, Tier
from core.web_evidence import build_search_payload
from search_mcp import _search_time_range
from core.tool_protocol import (
    _clean_model_answer,
    _compact_tool_observation,
    _extract_tool_call,
    _normalize_images,
)
from subhelper import search_providers
from subhelper.scraper import SourceItem


class AgentArchitectureTests(unittest.TestCase):
    def test_provider_outcome_formatter_is_bound_to_caller(self):
        spec = ModelSpec("test-model", "groq", Tier.LOW)
        outcome = model_host.ai_caller._format_outcome(
            spec,
            "planner response",
            {"choices": [{"finish_reason": "stop"}]},
            Format.TEXT,
        )

        self.assertEqual(outcome["status"], "ok")
        self.assertEqual(outcome["text"], "planner response")

    def test_google_ai_mode_source_resolution_uses_shared_http_session(self):
        session = SimpleNamespace(get=Mock(return_value=SimpleNamespace(url="https://example.com/article")))
        source = SourceItem(
            title="Article",
            url="https://www.google.com/goto?url=https%3A%2F%2Fexample.com%2Farticle",
        )

        with patch.object(search_providers, "SESSION", session):
            resolved = search_providers.GoogleAIModeScraper.resolve_goto_urls([source])

        session.get.assert_called_once()
        self.assertEqual(resolved[0].url, "https://example.com/article")

    def test_prior_file_followup_has_path_binding_before_matching_files(self):
        async def immediate_to_thread(function, *args, **kwargs):
            return function(*args, **kwargs)

        with patch.object(model_host, "recent_turns", return_value=[]), \
             patch.object(model_host, "resolve_contextual_followup", return_value={
                 "matched": True,
                 "request": "Review the earlier workspace file",
                 "context": {"source": "recent_turn", "referenced_files": ["design.json"]},
             }), \
             patch.object(model_host, "_load_turn_state", return_value={}), \
             patch.object(model_host, "_workspace_files_from_state", return_value=["design.json"]), \
             patch.object(model_host, "is_retry_followup", return_value=False), \
             patch.object(model_host, "_is_file_tool_request", return_value=False), \
             patch.object(model_host, "_is_workspace_task_request", return_value=False), \
             patch.object(model_host, "is_workspace_followup", return_value=False), \
             patch.object(model_host, "format_context", return_value=""), \
             patch.object(model_host, "asyncio", SimpleNamespace(to_thread=immediate_to_thread)), \
             patch.object(agent_entry, "_run_agent_turn", new=AsyncMock()) as run_agent:
            awaitable = model_host.run_agent_turn("Please inspect design.json", session_id="path-regression")
            asyncio.run(awaitable)

        run_agent.assert_awaited_once()

    def test_direct_web_and_image_searches_reach_response_synthesis(self):
        async def run_case(server_name, tool_name):
            class FakeSession:
                async def call_tool(self, name, arguments):
                    self.called = (name, arguments)
                    return SimpleNamespace(content=[], isError=False)

            session = FakeSession()
            server_stack = model_host.AsyncExitStack()
            listed = SimpleNamespace(tools=[SimpleNamespace(name=tool_name)])

            async def connect(*_args):
                return None, server_stack, session, listed

            compact = lambda *_args, **_kwargs: {"ok": True, "summary": "Search results were returned."}
            synthesize = AsyncMock()
            with patch.object(model_host, "_connect_mcp_server", new=connect), \
                 patch.object(model_host, "_extract_mcp_text", return_value="provider output"), \
                 patch.object(model_host, "_compact_tool_observation", side_effect=compact), \
                 patch.object(model_host, "_synthesize_and_emit", new=synthesize), \
                 patch.object(model_host, "load_mcp_servers", return_value={server_name: {}}), \
                 patch.object(model_host, "resolve_direct_mcp_call", return_value=(tool_name, {"query": "test query"})), \
                 patch.object(model_host.bridge, "emit", new=AsyncMock()), \
                 patch.object(model_host.bridge, "send", new=AsyncMock()):
                await model_host._run_direct_mcp_turn(
                    server_name,
                    "test query",
                    {server_name: {"enabled": True, "ui": {"directMode": model_host.DIRECT_MCP_MODES[server_name]}}},
                )
            synthesize.assert_awaited_once()

        asyncio.run(run_case("web-research", "web_search"))
        asyncio.run(run_case("image-search", "search_images"))

    def test_tracked_research_tool_uses_injected_mcp_caller(self):
        async def run_case():
            call_tool = AsyncMock(return_value=(True, "search output"))
            with patch.object(model_host, "_call_mcp_tool_direct", new=call_tool), \
                 patch.object(model_host, "_compact_tool_observation", return_value={
                     "ok": True,
                     "summary": "Search completed.",
                 }), \
                 patch.object(model_host.bridge, "emit", new=AsyncMock()):
                result = await model_host._run_tracked_direct_tool(
                    "web-research", "web_search", {"query": "test query"}
                )
            return result, call_tool

        result, call_tool = asyncio.run(run_case())
        self.assertEqual(result, (True, "search output"))
        call_tool.assert_awaited_once_with("web-research", "web_search", {"query": "test query"})

    def test_planner_can_pause_for_one_material_clarification(self):
        normalized, issues = validate_agent_plan(
            {
                "task_summary": "Clarify the target file",
                "clarification_question": "Which configuration file should I update?",
                "scope": {},
                "inferred_context": {},
                "steps": [],
            },
            [],
            user_request="Update the app config",
        )
        self.assertFalse(issues)
        self.assertEqual(normalized["clarification_question"], "Which configuration file should I update?")
        self.assertIn("clarification_question", PLAN_SCHEMA["properties"])

    def test_workspace_backed_artifact_requires_real_file_evidence(self):
        request = "Make a form using the existing MCP server JSON and update its fields."
        self.assertTrue(needs_workspace_reference_for_artifact(request))
        command = shlex.split(workspace_reference_read_command(request))
        self.assertEqual(command[:2], ["python3", "-c"])
        compile(command[2], "workspace-config-inspection", "exec")
        self.assertIn("read_text", command[2])
        self.assertIn("mcp", command[2])

    def test_web_search_uses_full_research_mode_unless_user_asks_for_quick_search(self):
        full = _fallback_plan("search latest solar panel rules", {"web_search"})
        quick = _fallback_plan("quick web search for latest solar panel rules", {"web_search"})
        self.assertFalse(full[0]["arguments"]["fast"])
        self.assertTrue(quick[0]["arguments"]["fast"])

    def test_tool_protocol_keeps_image_results_structured_and_bounded(self):
        images = _normalize_images([
            {"url": f"https://images.example/{index}.jpg", "alt": f"Result {index}"}
            for index in range(24)
        ])
        self.assertEqual(len(images), 24)
        self.assertEqual(images[0]["alt"], "Result 0")

        observation = _compact_tool_observation(
            "search_images",
            json.dumps({"images": images, "count": len(images)}),
            "Find pictures",
        )
        self.assertEqual(len(observation["images"]), 24)
        self.assertIn("24 image results", observation["summary"])

    def test_tool_protocol_parses_calls_but_never_leaks_control_markup(self):
        self.assertEqual(
            _extract_tool_call('{"tool_call":{"name":"web_search","arguments":{"query":"latest models"}}}'),
            ("web_search", {"query": "latest models"}),
        )
        self.assertEqual(_clean_model_answer("<tool_call><function=web_search></function></tool_call>"), "")
        self.assertEqual(_clean_model_answer("A concise, readable answer."), "A concise, readable answer.")

    def test_web_search_keeps_passages_and_source_urls_together(self):
        payload = build_search_payload("Nvidia update", {
            "sources": [{"title": "Company update", "url": "https://news.example/nvidia", "snippet": "[Highlight start]The company announced a new product update for its data center platform.[Highlight end]"}],
            "top_passages": [{"title": "Company update", "url": "https://news.example/nvidia", "text": "The company announced a new product update for its data center platform with availability planned for the next quarter."}],
            "text_data": "/private/search_data/research-hidden.json",
        }, max_images=0)
        self.assertEqual(payload["findings"][0]["url"], "https://news.example/nvidia")
        self.assertNotIn("Highlight start", payload["findings"][0]["text"])
        self.assertNotIn("research-hidden", payload["summary"])
        self.assertEqual(payload["images"], [])
        self.assertEqual(_search_time_range("What is happening to Nvidia now?"), "month")
        self.assertEqual(_search_time_range("What changed today?"), "day")
        self.assertIsNone(_search_time_range("Explain Nvidia's GPU architecture"))

    def test_research_fallback_uses_cited_findings_without_a_summarizer(self):
        answer = _deterministic_research_answer([{
            "tool": "web_search", "ok": True,
            "findings": [
                {"title": "Company statement", "url": "https://news.example/statement", "text": "The company said its planned launch would take place next quarter and described the update as part of its data center program."},
                {"title": "Industry report", "url": "https://report.example/industry", "text": "Analysts described the release as an expansion of the existing accelerator lineup, while noting that pricing was not yet public."},
            ],
            "links": [],
        }])
        self.assertIn("Company statement", answer)
        self.assertIn("https://news.example/statement", answer)
        self.assertIn("https://report.example/industry", answer)
        self.assertIn("not independent verification", answer)

    def test_contextual_pdf_followup_uses_the_latest_turn(self):
        resolved = resolve_contextual_followup(
            "make pdf",
            [{
                "user_text": "Explain rotational mechanics and moment of inertia",
                "assistant_text": "Moment of inertia describes resistance to angular acceleration. It depends on mass distribution.",
                "date": "2026-11-28 13:00",
            }],
        )
        self.assertTrue(resolved["matched"])
        self.assertIn("rotational mechanics", resolved["context"]["topic"].lower())
        self.assertIn("Moment of inertia", resolved["request"])

    def test_memory_search_can_find_older_chats_across_sessions(self):
        with tempfile.TemporaryDirectory(prefix="hina-history-test-") as temp_dir:
            database = Path(temp_dir) / "history.sqlite3"
            with patch("core.history.HISTORY_DB", database):
                store_turn("What date was the robotics showcase?", "It was on 14 March.", "chat-one")
                store_turn("Explain photosynthesis", "Plants convert light into chemical energy.", "chat-two")
                all_chats = search_history("robotics showcase date", session_id=None)
                one_chat_only = search_history("robotics showcase date", session_id="chat-two")
        self.assertEqual(len(all_chats), 1)
        self.assertIn("14 March", all_chats[0]["assistant_text"])
        self.assertEqual(one_chat_only, [])

    def test_skill_binding_and_runtime_capability_summary(self):
        entry = {"skillPath": "skills/files.md", "ui": {"label": "Files and artifacts"}}
        skill = load_skill("file-tools", entry)
        self.assertIsNotNone(skill)
        rendered = render_skill_playbooks([skill], {"file-tools": ["create_pdf", "inspect_file"]})
        self.assertIn("Bound MCP tools: create_pdf, inspect_file", rendered)

        manifest = build_capability_manifest(
            {"file-tools": entry},
            [{"name": "create_pdf", "description": "Create a PDF", "parameters": {"type": "object", "properties": {"title": {"type": "string"}}}}],
            {"create_pdf": "file-tools"},
        )
        self.assertEqual(manifest["servers"][0]["status"], "connected")
        self.assertIn("Create a PDF", get_capabilities_summary(manifest))

    def test_plan_rejects_unknown_tools_and_resolves_typed_data(self):
        lookup_schema = {
            "name": "lookup",
            "parameters": {"type": "object", "properties": {}},
        }
        schema = {
            "name": "create_file",
            "parameters": {
                "type": "object",
                "properties": {"filename": {"type": "string"}, "content": {"type": "string"}},
                "required": ["filename", "content"],
            },
        }
        plan, issues = validate_agent_plan({
            "task_summary": "Create a file",
            "steps": [
                {"id": "search", "action": "search", "tool": "missing_tool", "arguments": {}},
                {"id": "save", "action": "save", "tool": "create_file", "arguments": {
                    "filename": "notes.txt", "content": {"$from": "search", "$path": "summary"},
                }, "input_from": ["search"]},
            ],
        }, [schema], user_request="make notes")
        self.assertTrue(issues)
        self.assertEqual(len(plan["steps"]), 1)
        self.assertIsNone(plan["steps"][0]["tool"])
        self.assertEqual(
            resolve_step_inputs({"content": {"$from": "step_1", "$path": "summary"}}, {"step_1": {"summary": "Notes"}}),
            {"content": "Notes"},
        )
        dataflow, dataflow_issues = validate_agent_plan({
            "task_summary": "Pass a lookup result to a file",
            "steps": [
                {"id": "lookup_step", "action": "lookup", "tool": "lookup", "arguments": {}, "output_key": "lookup_output"},
                {"id": "save_step", "action": "save", "tool": "create_file", "arguments": {
                    "filename": "notes.txt", "content": {"$from": "lookup_step", "$path": "summary"},
                }, "input_from": ["lookup_step"]},
            ],
        }, [lookup_schema, schema], user_request="save it")
        self.assertFalse(dataflow_issues)
        resolved_arguments = resolve_step_inputs(dataflow["steps"][1]["arguments"], {"lookup_step": {"summary": "Verified notes"}})
        self.assertEqual(resolved_arguments["content"], "Verified notes")

    def test_plan_always_has_acceptance_criteria(self):
        plan, _ = validate_agent_plan(
            {"task_summary": "Inspect the uploaded project", "scope": {"acceptance_criteria": []}, "steps": []},
            [],
            user_request="Inspect the uploaded project and explain the entry point",
        )
        self.assertTrue(plan["scope"]["acceptance_criteria"])
        self.assertIn("Inspect the uploaded project", plan["scope"]["acceptance_criteria"][0])

    def test_tool_failure_classification_uses_the_observed_error(self):
        self.assertEqual(
            classify_tool_failure({
                "ok": False,
                "output": {"exit_code": 127, "stderr": "rg: command not found"},
            }),
            "missing_utility",
        )
        self.assertEqual(
            classify_tool_failure({"ok": False, "error": "Permission denied"}),
            "permission_denied",
        )
        self.assertEqual(
            classify_tool_failure({"ok": False, "output": {"stderr": "cat: src/state/reducer.ts: No such file or directory"}}),
            "missing_path",
        )
        self.assertTrue(is_tool_name_command("docker_session_exec", {"docker_session_exec", "docker_stage_files"}))
        self.assertTrue(is_tool_name_command('"docker_session_exec" -x', {"docker_session_exec"}))
        self.assertTrue(is_tool_name_command("docker_session_exec; ls", {"docker_session_exec"}))
        self.assertFalse(is_tool_name_command("find . -maxdepth 3 -type f", {"docker_session_exec"}))
        self.assertEqual(
            classify_tool_failure({
                "ok": False,
                "tool": "docker_session_exec",
                "output": {"command": "docker_session_exec", "exit_code": 127, "stderr": "not found"},
            }),
            "tool_name_as_command",
        )
        self.assertEqual(
            deterministic_workspace_recovery_command("tool_name_as_command"),
            "find . -maxdepth 4 -type f -print",
        )
        self.assertIn("find . -maxdepth 6", deterministic_workspace_recovery_command("missing_path"))
        self.assertIn("find . -maxdepth 6", deterministic_workspace_recovery_command("missing_utility"))
        self.assertIsNone(deterministic_workspace_recovery_command("permission_denied"))

    def test_workspace_paths_allow_nested_files_and_reject_traversal(self):
        self.assertEqual(docker_mcp._safe_workspace_relative_path("/workspace/chat-kit-extracted/chat-kit/README.md"), "chat-kit-extracted/chat-kit/README.md")
        self.assertIsNone(docker_mcp._safe_workspace_relative_path("/workspace/../../etc/passwd"))

    def test_nvidia_fallbacks_only_use_current_general_chat_models(self):
        models = {
            model.id for model in ModelRegistry.candidates(Mode.AGENT)
            if model.provider == "nvidia"
        }
        self.assertEqual(models, {
            "nvidia/nemotron-3.5-lightning-30b-a3b",
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "nvidia/nemotron-3-ultra-550b-a55b",
            "nvidia/nemotron-3.5-bolt-e4b",
        })

    def test_software_build_routes_to_workspace_without_unrequested_web_research(self):
        request = "make a ecommerce site iCart"
        self.assertTrue(is_project_build_request(request))
        self.assertTrue(model_host._is_workspace_task_request(request))
        selected = _likely_mcp_servers(request, ["file-tools", "docker-sandbox", "web-research"])
        self.assertIn("file-tools", selected)
        self.assertIn("docker-sandbox", selected)
        self.assertNotIn("web-research", selected)
        fallback = _fallback_plan(request, {"create_html_artifact", "web_search"})
        self.assertEqual([step["tool"] for step in fallback], ["create_html_artifact"])
        self.assertEqual(
            model_host._workspace_files_from_state({"workspace_files": ["ecommerce-site-icart/index.html"]}),
            ["ecommerce-site-icart/index.html"],
        )

    def test_explicit_project_research_remains_a_research_request(self):
        request = "research online, then build an ecommerce website"
        self.assertFalse(is_project_build_request(request))
        selected = _likely_mcp_servers(request, ["file-tools", "docker-sandbox", "web-research"])
        self.assertIn("web-research", selected)

    def test_project_files_keep_relative_paths_in_outputs_and_zip(self):
        with tempfile.TemporaryDirectory(prefix="hina-project-paths-") as temp_dir:
            output_dir = Path(temp_dir)
            with patch.object(file_tools, "OUTPUT_DIR", output_dir):
                metadata = json.loads(file_tools.create_file(
                    "icart/src/README.md",
                    "# iCart source file\n",
                ))
                archive = json.loads(file_tools.create_zip(
                    "icart.zip",
                    ["icart/src/README.md"],
                ))
                self.assertEqual(metadata["relative_path"], "icart/src/README.md")
                self.assertEqual(metadata["download_url"], "")
                self.assertEqual(archive["filename"], "icart.zip")
                with zipfile.ZipFile(output_dir / "icart.zip") as packaged:
                    self.assertEqual(packaged.namelist(), ["icart/src/README.md"])
                    self.assertIsNone(packaged.testzip())

    def test_recovered_tool_name_misroute_is_not_reported_as_current_failure(self):
        evaluation = _evaluate_observations(
            "Inspect the uploaded project and explain its structure.",
            [
                {
                    "tool": "docker_session_exec",
                    "ok": False,
                    "summary": "docker_session_exec: not found",
                    "output": {"command": "docker_session_exec", "exit_code": 127},
                },
                {
                    "tool": "docker_session_exec",
                    "ok": True,
                    "output": {
                        "command": "find . -maxdepth 4 -type f -print",
                        "exit_code": 0,
                        "stdout": "./project/README.md",
                    },
                },
            ],
        )
        self.assertNotIn("Some actions failed", evaluation)

    def test_completion_review_requires_each_criterion_and_successful_evidence(self):
        requirements = requirements_for_scope({
            "acceptance_criteria": ["Inspect implementation", "Trace data flow"],
        }, "Understand this project")
        review = validate_completion_review(
            requirements,
            {
                "passed": True,
                "criteria_results": [
                    {"id": "R1", "status": "complete", "evidence_indices": [0], "reason": "Source was inspected."},
                    {"id": "R2", "status": "complete", "evidence_indices": [1], "reason": "Call path was traced."},
                ],
            },
            [{"ok": True}, {"ok": True}],
            "The entry point imports and calls the request handler.",
        )
        self.assertTrue(review["passed"])
        missing = validate_completion_review(
            requirements,
            {
                "passed": True,
                "criteria_results": [
                    {"id": "R1", "status": "complete", "evidence_indices": [0], "reason": "Source was inspected."},
                ],
            },
            [{"ok": True}],
            "The entry point is understood.",
        )
        self.assertFalse(missing["passed"])
        self.assertEqual(missing["criteria_results"][1]["status"], "unknown")

    def test_completion_review_rejects_unsupported_citations_and_discloses_gaps(self):
        requirements = requirements_for_scope({"acceptance_criteria": ["Use supported sources"]}, "Explain the finding")
        checked = validate_completion_review(
            requirements,
            {
                "passed": True,
                "criteria_results": [
                    {"id": "R1", "status": "complete", "evidence_indices": [0], "reason": "Source inspected."},
                ],
            },
            [{"ok": True, "links": [{"url": "https://docs.example/official"}]}],
            "The behavior is documented [here](https://unrelated.example/page).",
        )
        self.assertFalse(checked["passed"])
        disclosed = disclose_incomplete_review("The behavior is documented.", checked)
        self.assertIn("I couldn't confirm", disclosed)
        self.assertNotIn("Status:", disclosed)
        criteria_disclosure = disclose_incomplete_review(
            "I only listed files.",
            {
                "passed": False,
                "status": "partial",
                "criteria_results": [{
                    "id": "R1", "status": "unknown",
                    "requirement": "Project architecture overview is provided.",
                }],
                "issues": [],
            },
        )
        self.assertIn("project architecture overview", criteria_disclosure.casefold())
        self.assertNotIn("Unverified:", criteria_disclosure)
        blocked = disclose_incomplete_review(
            "No result.",
            {"passed": False, "status": "blocked", "criteria_results": [], "issues": ["The required service was unavailable."]},
        )
        self.assertIn("I couldn't complete this because", blocked)
        self.assertNotIn("Status:", blocked)


class WebFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_web_findings_return_even_when_no_synthesis_model_is_available(self):
        observation = _compact_tool_observation(
            "web_search",
            json.dumps({
                "summary": "Two matching reports were found.",
                "findings": [{
                    "title": "Research report",
                    "url": "https://research.example/report",
                    "text": "The report describes the company's planned data center release and says availability is expected next quarter.",
                }],
                "links": [{
                    "title": "Research report",
                    "url": "https://research.example/report",
                    "snippet": "The report describes the company's planned data center release and says availability is expected next quarter.",
                }],
            }),
            "Find source-backed updates.",
        )
        emitted = []

        async def capture_emit(**fields):
            emitted.append(fields)
            return True

        with patch.object(model_host, "_call_registry_async", new=AsyncMock(side_effect=AssertionError("unexpected synthesis call"))), \
             patch.object(model_host.bridge, "emit", new=AsyncMock(side_effect=capture_emit)):
            await model_host._synthesize_and_emit("Search for Nvidia data center news", [observation])

        self.assertEqual(len(emitted), 1)
        self.assertIn("Research report", emitted[0]["text"])
        self.assertIn("https://research.example/report", emitted[0]["text"])
        self.assertNotIn("### Sources", emitted[0]["text"])


class PdfFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_plan_create_read_back_and_verify_pdf(self):
        with tempfile.TemporaryDirectory(prefix="hina-agent-test-") as temp_dir:
            output_root = Path(temp_dir)
            prior_output_dir = file_tools.OUTPUT_DIR
            file_tools.OUTPUT_DIR = output_root

            class FakeFileSession:
                async def call_tool(self, name, arguments):
                    if name == "create_pdf":
                        result = file_tools.create_pdf(**arguments)
                    elif name == "inspect_file":
                        result = file_tools.inspect_file(**arguments)
                    elif name == "read_pdf":
                        result = file_tools.read_pdf(**arguments)
                    else:
                        raise AssertionError(f"Unexpected MCP tool: {name}")
                    return SimpleNamespace(content=[SimpleNamespace(text=result)], isError=False)

            document_text = (
                "## Rotational Mechanics\n\n"
                "Moment of inertia measures how mass is distributed around a rotation axis. "
                "A larger value means more torque is needed for the same angular acceleration.\n\n"
                "## Key ideas\n\n"
                "- For point masses, add each mass multiplied by the square of its distance from the axis.\n"
                "- The parallel-axis theorem connects an axis through the centre of mass to a parallel axis.\n"
                "- Use consistent SI units and state the chosen axis before calculating."
            )

            async def fake_model_call(*, prompt, query, mode, fmt, json_schema_hint=None, max_tokens=None):
                if "You are Hina's task planner" in prompt:
                    data = {
                        "task_summary": "Create a study PDF for rotational mechanics",
                        "inferred_context": {"topic": "Rotational Mechanics", "target_format": "pdf", "source": "recent_turn"},
                        "steps": [{
                            "id": "create_pdf_step", "action": "create_pdf", "purpose": "Create the study PDF",
                            "tool": "create_pdf", "arguments": {
                                "filename": "rotational-mechanics.pdf", "title": "Rotational Mechanics", "content": "",
                            }, "input_from": [], "output_key": "created_pdf",
                        }],
                    }
                    return SimpleNamespace(ok=True, data=data, text=json.dumps(data), error=None)
                if "You are Hina's execution verifier" in prompt:
                    payload = json.loads(query)
                    requirement_id = payload["requirements"][0]["id"]
                    proof_index = next(
                        row["index"] for row in reversed(payload["observations"])
                        if row["observation"].get("tool") == "create_pdf"
                        and row["observation"].get("ok")
                        and row["observation"].get("verification")
                    )
                    data = {
                        "passed": True,
                        "reason": "The generated PDF was read back and contains the requested study notes.",
                        "criteria_results": [{
                            "id": requirement_id,
                            "status": "complete",
                            "evidence_indices": [proof_index],
                        "reason": "The verified PDF record includes the successful read-back check.",
                        }],
                        "followup_tool": None,
                        "followup_args": {},
                    }
                    return SimpleNamespace(ok=True, data=data, text=json.dumps(data), error=None)
                if "Check whether the extracted document text" in prompt:
                    data = {"passed": True, "reason": "The notes cover the requested topic.", "repair_note": ""}
                    return SimpleNamespace(ok=True, data=data, text=json.dumps(data), error=None)
                return SimpleNamespace(ok=True, data=None, text=document_text, error=None)

            file_session = FakeFileSession()
            schemas = [
                {"name": "create_pdf", "description": "Create a PDF", "parameters": {
                    "type": "object",
                    "properties": {"filename": {"type": "string"}, "title": {"type": "string"}, "content": {"type": "string"}},
                    "required": ["filename", "title", "content"],
                }},
                {"name": "inspect_file", "description": "Inspect a created file", "parameters": {
                    "type": "object", "properties": {"filename": {"type": "string"}}, "required": ["filename"],
                }},
                {"name": "read_pdf", "description": "Read a PDF", "parameters": {
                    "type": "object", "properties": {"filename": {"type": "string"}, "max_pages": {"type": "integer"}}, "required": ["filename"],
                }},
            ]
            emitted = []
            sent = []

            async def capture_emit(**fields):
                emitted.append(fields)
                return True

            async def capture_send(frame):
                sent.append(frame)
                return True

            tokens = [
                model_host._TURN_RESOLVED_REQUEST.set("Create a PDF from the discussion about rotational mechanics."),
                model_host._TURN_CONTEXT_DETAILS.set({
                    "topic": "Rotational Mechanics", "target_format": "pdf", "source": "recent_turn",
                    "previous_user_request": "Explain rotational mechanics and moment of inertia.",
                    "previous_answer": "Moment of inertia measures resistance to angular acceleration.",
                }),
                model_host._TURN_SKILL_CONTEXT.set(""),
            ]
            try:
                with patch.object(file_tools, "OUTPUT_DIR", output_root), \
                     patch.object(model_host, "_call_registry_async", side_effect=fake_model_call), \
                     patch.object(model_host.bridge, "emit", new=AsyncMock(side_effect=capture_emit)), \
                     patch.object(model_host.bridge, "send", new=AsyncMock(side_effect=capture_send)):
                    await model_host._run_planned_agent_turn(
                        "make pdf",
                        schemas,
                        {"create_pdf": file_session, "inspect_file": file_session, "read_pdf": file_session},
                        {"create_pdf": "file-tools", "inspect_file": "file-tools", "read_pdf": "file-tools"},
                    )
            finally:
                model_host._TURN_SKILL_CONTEXT.reset(tokens[2])
                model_host._TURN_CONTEXT_DETAILS.reset(tokens[1])
                model_host._TURN_RESOLVED_REQUEST.reset(tokens[0])
                file_tools.OUTPUT_DIR = prior_output_dir

            created = output_root / "rotational-mechanics.pdf"
            self.assertTrue(created.is_file())
            self.assertGreater(created.stat().st_size, 300)
            tool_names = [frame["tool"]["name"] for frame in sent if isinstance(frame, dict) and isinstance(frame.get("tool"), dict)]
            self.assertIn("execution_plan", tool_names)
            self.assertIn("inspect_file", tool_names)
            self.assertIn("read_pdf", tool_names)
            self.assertTrue(any(field.get("done") is True for field in emitted))
            self.assertNotIn("Status: partially complete", emitted[-1]["text"])


class AgentEntryDispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_turn_entry_passes_runtime_dependencies_to_dispatcher(self):
        async def inline_to_thread(function, *args, **kwargs):
            return function(*args, **kwargs)

        context_names = (
            "_TURN_ATTACHMENTS", "_TURN_CONTEXT_DETAILS", "_TURN_ID", "_TURN_IMAGE_URLS",
            "_TURN_MEMORY_CONTEXT", "_TURN_RESOLVED_REQUEST", "_TURN_SESSION_FILES",
            "_TURN_SESSION_ID", "_TURN_SKILL_CONTEXT", "_TURN_THINKING", "_TURN_USER_TEXT",
        )
        dependencies = {
            name: ContextVar(name, default=[] if name in {"_TURN_ATTACHMENTS", "_TURN_IMAGE_URLS", "_TURN_SESSION_FILES"} else {})
            for name in context_names
        }
        dependencies.update({
            "_attached_image_urls": lambda _files: [],
            "_is_file_tool_request": lambda _text: False,
            "_is_workspace_task_request": lambda _text: False,
            "_load_turn_state": lambda _session_id: {},
            "_workspace_files_from_state": lambda _state: [],
            "asyncio": SimpleNamespace(to_thread=inline_to_thread),
            "bridge": SimpleNamespace(set_turn=lambda _turn_id: None),
            "format_context": lambda *_args, **_kwargs: "",
            "Path": Path,
            "is_retry_followup": lambda _text: False,
            "is_workspace_followup": lambda _text: False,
            "re": re,
            "recent_turns": lambda *_args: [],
            "resolve_contextual_followup": lambda *_args: {
                "matched": False, "request": "hello", "context": {},
            },
        })

        with patch.object(agent_entry, "_run_agent_turn", new=AsyncMock()) as dispatcher:
            await agent_entry.run_agent_turn("hello", session_id="test-session", dependencies=dependencies)

        dispatcher.assert_awaited_once_with("hello", dependencies=dependencies)


if __name__ == "__main__":
    unittest.main()
