import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import core.model_host as model_host
import tools.file_tools as file_tools
from core.agent_loop import resolve_step_inputs, validate_agent_plan
from core.context_engine import resolve_contextual_followup
from core.evidence import _deterministic_research_answer
from core.history import search_history, store_turn
from core.mcp_manager import build_capability_manifest, get_capabilities_summary
from core.skill_loader import load_skill, render_skill_playbooks
from core.web_evidence import build_search_payload
from search_mcp import _search_time_range
from core.tool_protocol import (
    _clean_model_answer,
    _compact_tool_observation,
    _extract_tool_call,
    _normalize_images,
)


class AgentArchitectureTests(unittest.TestCase):
    def test_tool_protocol_keeps_image_results_structured_and_bounded(self):
        images = _normalize_images([
            {"url": f"https://images.example/{index}.jpg", "alt": f"Result {index}"}
            for index in range(24)
        ])
        self.assertEqual(len(images), 20)
        self.assertEqual(images[0]["alt"], "Result 0")

        observation = _compact_tool_observation(
            "search_images",
            json.dumps({"images": images, "count": len(images)}),
            "Find pictures",
        )
        self.assertEqual(len(observation["images"]), 20)
        self.assertIn("20 image results", observation["summary"])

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


if __name__ == "__main__":
    unittest.main()
