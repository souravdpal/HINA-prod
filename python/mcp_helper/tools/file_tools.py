"""MCP file tools. All reads and writes are confined to python/outputs."""

from __future__ import annotations

import base64
import json
import re
import sys
import uuid
from urllib.parse import quote
import zipfile
from pathlib import Path

PYTHON_DIR = Path(__file__).resolve().parents[2]
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

OUTPUT_DIR = PYTHON_DIR / "outputs"
MAX_FILE_BYTES = 2_000_000
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,119}$")

mcp = MCPServer("Hina Files")


def _target(filename: str) -> Path:
    name = filename.strip()
    if not _SAFE_NAME.fullmatch(name) or name in {".", ".."} or "/" in name or "\\" in name:
        raise ValueError("Use a plain filename without folders or path symbols.")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    root = OUTPUT_DIR.resolve()
    target = (root / name).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Files must stay inside the outputs folder.")
    return target


def _result(path: Path) -> str:
    return json.dumps({
        "filename": path.name,
        "download_url": f"/api/outputs/{quote(path.name)}",
        "bytes": path.stat().st_size,
    }, ensure_ascii=False)


@mcp.tool()
async def create_html_artifact(title: str, html: str) -> str:
    """Save a standalone HTML page and open it as a live, sandboxed canvas preview."""
    if len(html.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValueError("HTML artifacts are limited to 2 MB.")
    base = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:70] or "hina-artifact"
    path = _target(base + ".html")
    path.write_text(html, encoding="utf-8")
    from subhelper.hina_ui import get_bridge
    await get_bridge().emit(artifact={
        "id": f"html-{uuid.uuid4().hex[:10]}",
        "title": title[:120] or "HTML artifact",
        "kind": "html",
        "language": "html",
        "content": html,
    })
    payload = json.loads(_result(path))
    return json.dumps({**payload, "preview_opened": True}, ensure_ascii=False)


@mcp.tool()
def create_file(filename: str, content: str, encoding: str = "text") -> str:
    """Create a downloadable text or binary file. For binary data, pass base64 as encoding."""
    if encoding not in {"text", "base64"}:
        raise ValueError("encoding must be text or base64")
    data = base64.b64decode(content, validate=True) if encoding == "base64" else content.encode("utf-8")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("Files are limited to 2 MB.")
    path = _target(filename)
    path.write_bytes(data)
    return _result(path)


@mcp.tool()
def read_pdf(filename: str, max_pages: int = 30) -> str:
    """Read text from a PDF previously placed in the outputs folder."""
    path = _target(filename)
    if path.suffix.lower() != ".pdf" or not path.is_file():
        raise ValueError("Choose a PDF file in the outputs folder.")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("PDFs are limited to 2 MB.")
    try:
        from pypdf import PdfReader
    except ImportError as error:
        raise RuntimeError("PDF reading needs pypdf installed in Hina's Python environment.") from error
    reader = PdfReader(str(path))
    text = "\n\n".join((page.extract_text() or "") for page in list(reader.pages)[:max(1, min(100, max_pages))])
    summary = "" if text.strip() else "No selectable text was found; this PDF may contain scanned pages."
    return json.dumps({"filename": path.name, "pages": len(reader.pages), "text": text[:80_000], "summary": summary}, ensure_ascii=False)


@mcp.tool()
def create_pdf(filename: str, title: str, content: str) -> str:
    """Create a text PDF from a title and readable text content."""
    if not content.strip():
        raise ValueError("PDF content cannot be empty.")
    path = _target(filename if filename.lower().endswith(".pdf") else filename + ".pdf")
    if len(content.encode("utf-8")) > 300_000:
        raise ValueError("PDF text is limited to 300 KB.")
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
        from reportlab.lib.units import inch
    except ImportError as error:
        raise RuntimeError("PDF creation needs reportlab installed in Hina's Python environment.") from error
    styles = getSampleStyleSheet()
    story = [Paragraph(title or path.stem, styles["Title"]), Spacer(1, 0.25 * inch)]
    for paragraph in content.split("\n\n"):
        safe = paragraph.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")
        story.extend([Paragraph(safe, styles["BodyText"]), Spacer(1, 0.12 * inch)])
    SimpleDocTemplate(str(path), pagesize=letter, title=title[:200]).build(story)
    return _result(path)


@mcp.tool()
def create_zip(filename: str, files: list[str]) -> str:
    """Bundle files already created in the outputs folder into a ZIP archive."""
    if not files or len(files) > 100:
        raise ValueError("Select between 1 and 100 existing output files.")
    archive_name = filename if filename.lower().endswith(".zip") else filename + ".zip"
    target = _target(archive_name)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for filename_item in files:
            source = _target(filename_item)
            if not source.is_file() or source == target:
                raise ValueError(f"File not found or invalid: {filename_item}")
            if source.stat().st_size > MAX_FILE_BYTES:
                raise ValueError(f"File is too large to zip: {filename_item}")
            archive.write(source, arcname=source.name)
    if target.stat().st_size > MAX_FILE_BYTES:
        target.unlink(missing_ok=True)
        raise ValueError("ZIP files are limited to 2 MB.")
    return _result(target)


if __name__ == "__main__":
    mcp.run()
