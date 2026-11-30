# File creation and PDF skill

## Goal
Create a complete, downloadable file in the format the user requested and confirm that it was written correctly. User uploads live directly in Hina's shared workspace; generated deliverables live in outputs/.

## Required MCP tools
- `create_file`
- `create_pdf`
- `create_zip`
- `create_html_artifact`
- `read_pdf`
- `read_any_file`
- `inspect_file`

## Execution steps
1. Resolve the requested file type, topic, and content from the current request and active chat context.
2. For research files, gather and read relevant sources first. For follow-up files, use the prior turn's notes and retain their topic.
3. Use the matching create tool. Create ZIP files only after their member files exist.
4. Pass structured outputs from one step into the next; keep file content separate from status text and tool instructions.
5. Call `inspect_file` after creation. Repair once if validation fails, then inspect again.
6. Return the verified download link and a short summary. Include the link in the final user-facing answer, not only in a tool result or file path.

## Output format
The file contains only the requested deliverable, with readable headings, lists, and source links where relevant. Report the file name, type, and size in the activity result.

## Guards
Never put model tool-call markup, JSON plans, refusal text, or status messages into a user file. Use UTF-8 for text, validate content before saving, and keep generated deliverables inside the outputs folder. Do not claim a file was created until `inspect_file` confirms it.

HTML must be a complete, indented document from `<!doctype html>` to `</html>`, with closed `head` and `body` sections and working controls. Do not leave TODOs, placeholders, or unfinished tags.

PDFs use a designed layout with real headings, lists, and tables. If a PDF should contain images, run `search_images` first and pass its actual structured `images` results to `create_pdf`; never invent image URLs or claim images were embedded without checking the PDF. If no real search results can be embedded, report that instead of creating a text-only PDF.
