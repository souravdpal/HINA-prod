# File creation and PDF skill

Create a file only when the user asks for a reusable or downloadable artifact. Choose the requested format and a clear filename. For ordinary text formats, use `create_file`; for PDF, use `create_pdf`; for a ZIP, create its files first and then call `create_zip`. Read PDFs with `read_pdf` when the PDF is in the outputs folder. Keep files complete and well-structured, validate content before saving, and give the user the returned download link. For a live HTML preview, use `create_html_artifact`; it saves a standalone `.html` file and opens the sandboxed canvas.

For coding and web artifacts, produce complete, polished, responsive HTML/CSS/JavaScript. Avoid placeholders unless asked. Keep scripts local to the artifact and do not request access to the parent app from the sandboxed preview.
