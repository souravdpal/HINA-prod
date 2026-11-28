# Chat output skill

## Goal
Send readable status and results to the chat without exposing internal payloads.

## Required MCP tools
- `ui_send`

## Execution steps
1. Send a brief status while work is active.
2. Send completed artifacts, links, images, and tables in their structured fields.
3. Send one final answer with `done=true`.

## Output format
Use Markdown for prose, structured arrays for links and images, and artifact fields for previews.

## Guards
Do not put raw JSON, stack traces, tool-call markup, or long URLs in user-facing prose. Reuse the artifact ID when updating a live preview.
