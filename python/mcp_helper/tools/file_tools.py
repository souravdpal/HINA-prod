"""MCP file tools. Generated files use python/outputs; uploads are read from Hina's shared workspace."""

from __future__ import annotations

import base64
import io
import ipaddress
import json
import mimetypes
import os
import re
import sys
import uuid
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit
import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

PYTHON_DIR = Path(__file__).resolve().parents[2]
MCP_HELPER_DIR = Path(__file__).resolve().parents[1]
for import_root in (str(PYTHON_DIR), str(MCP_HELPER_DIR)):
    if import_root not in sys.path:
        sys.path.insert(0, import_root)

from core.artifact_handler import (
    clean_code_fence,
    contains_internal_tool_markup,
    validate_generated_file,
    validate_html_artifact,
)

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

OUTPUT_DIR = PYTHON_DIR / "outputs"
UPLOAD_DIR = PYTHON_DIR / "uploads"
WORKSPACE_DIR = Path(os.environ.get("HINA_WORKSPACE_ROOT", PYTHON_DIR / "data" / "workspaces")).resolve() / "default"
MAX_FILE_BYTES = 2_000_000
MAX_READ_BYTES = 15_000_000
MAX_PDF_BYTES = 32_000_000
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,119}$")
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_MARKDOWN_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\((https?://[^)\s]+)\)")
_PDF_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_BOT_ARTIFACT_OR_META_RE = re.compile(
    r"(?:cloudflare\s+bot[- ]verification|bot[- ]verification\s+artifacts?|"
    r"the\s+current\s+document\s+contains\b.*\b(?:artifacts?|no\s+actual)|"
    r"\bi\s+need\s+to\s+re-research\b|\blet\s+me\s+search\s+for\s+this\b)",
    re.IGNORECASE,
)
_MAX_PDF_IMAGES = 12
_MAX_IMAGE_DOWNLOAD_BYTES = 4_000_000
_MAX_TOTAL_IMAGE_DOWNLOAD_BYTES = 18_000_000


def _safe_remote_url(value: str, *, https_only: bool = False) -> bool:
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in ({"https"} if https_only else {"http", "https"}):
            return False
        if not parsed.hostname or parsed.username or parsed.password:
            return False
        host = parsed.hostname.rstrip(".").lower()
        if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
            return False
        try:
            address = ipaddress.ip_address(host)
            if not address.is_global:
                return False
        except ValueError:
            pass
        return True
    except (TypeError, ValueError):
        return False


class _SafeImageRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        if not _safe_remote_url(new_url, https_only=True):
            return None
        return super().redirect_request(request, file_pointer, code, message, headers, new_url)


def _download_pdf_image(url: str) -> bytes | None:
    if not _safe_remote_url(url, https_only=True):
        return None
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; HinaPDF/1.0)", "Accept": "image/avif,image/webp,image/png,image/jpeg,image/*;q=0.8"},
    )
    opener = urllib.request.build_opener(_SafeImageRedirectHandler())
    try:
        with opener.open(request, timeout=12) as response:
            if not _safe_remote_url(response.geturl(), https_only=True):
                return None
            declared_size = response.headers.get("Content-Length")
            if declared_size and int(declared_size) > _MAX_IMAGE_DOWNLOAD_BYTES:
                return None
            data = response.read(_MAX_IMAGE_DOWNLOAD_BYTES + 1)
            if len(data) > _MAX_IMAGE_DOWNLOAD_BYTES:
                return None
            if not (response.headers.get_content_type() or "").lower().startswith("image/"):
                return None
            return data
    except (OSError, ValueError, urllib.error.URLError, urllib.error.HTTPError):
        return None


def _normalized_pdf_image_results(images: list[dict] | None) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in images or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("image_url") or item.get("url") or "").strip()
        thumbnail = str(item.get("thumbnail_url") or "").strip()
        source = str(item.get("source_page_url") or item.get("source_page") or item.get("source_url") or "").strip()
        title = str(item.get("title") or item.get("alt") or item.get("caption") or "Image search result").strip()
        if not url or url in seen or not _safe_remote_url(url, https_only=True):
            continue
        seen.add(url)
        normalized.append({"url": url, "thumbnail_url": thumbnail, "source_url": source, "title": title[:240]})
        if len(normalized) >= _MAX_PDF_IMAGES:
            break
    return normalized


def _prepare_pdf_images(images: list[dict[str, str]]) -> tuple[list[tuple[io.BytesIO, str, str]], int]:
    try:
        from PIL import Image as PILImage
    except ImportError as error:
        raise RuntimeError("Image PDFs need Pillow installed in Hina's Python environment.") from error

    prepared: list[tuple[io.BytesIO, str, str]] = []
    failures = 0
    downloaded_total = 0
    for item in images:
        embedded: io.BytesIO | None = None
        for url in (item["url"], item.get("thumbnail_url", "")):
            if not url or downloaded_total >= _MAX_TOTAL_IMAGE_DOWNLOAD_BYTES:
                continue
            data = _download_pdf_image(url)
            if not data:
                continue
            downloaded_total += len(data)
            if downloaded_total > _MAX_TOTAL_IMAGE_DOWNLOAD_BYTES:
                break
            try:
                with PILImage.open(io.BytesIO(data)) as source_image:
                    if source_image.width < 100 or source_image.height < 100 or source_image.width * source_image.height > 40_000_000:
                        continue
                    source_image.seek(0)
                    source_image.load()
                    image = source_image.convert("RGB")
                    image.thumbnail((1600, 1200), PILImage.Resampling.LANCZOS)
                    output = io.BytesIO()
                    image.save(output, format="JPEG", quality=84, optimize=True)
                    output.seek(0)
                    embedded = output
                break
            except Exception:
                continue
        if embedded:
            prepared.append((embedded, item["title"], item.get("source_url", "")))
        else:
            failures += 1
    return prepared, failures


def _split_pdf_table_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _pdf_inline(text: str) -> str:
    links: list[tuple[str, str, str]] = []

    def hold_link(match: re.Match[str]) -> str:
        token = f"HINAPDFLINK{len(links)}TOKEN"
        links.append((token, match.group(1), match.group(2)))
        return token

    text = _MARKDOWN_IMAGE_RE.sub(lambda match: f"Image: {match.group(1) or 'image'}", text)
    safe = escape(_MARKDOWN_LINK_RE.sub(hold_link, text))
    safe = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", safe)
    safe = re.sub(r"(?<!\*)\*([^*\n]+?)\*(?!\*)", r"<i>\1</i>", safe)
    safe = re.sub(r"`([^`]+)`", r'<font name="Courier">\1</font>', safe)

    def hold_url(match: re.Match[str]) -> str:
        url = match.group(0).rstrip(".,;)")
        trailing = match.group(0)[len(url):]
        return f'<link href={quoteattr(url)} color="#087a56">{escape(url)}</link>{trailing}'

    safe = re.sub(r"https?://[^\s<>]+", hold_url, safe)
    for token, label, url in links:
        safe = safe.replace(
            token,
            f'<link href={quoteattr(url)} color="#087a56">{escape(label)}</link>',
        )
    return safe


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


def _target_relative_file(filename: str) -> Path:
    """Resolve a generated project file while preserving safe subdirectories."""
    name = (filename or "").strip().replace("\\", "/")
    parts = name.split("/")
    if (
        not name
        or len(name) > 240
        or len(parts) > 8
        or any(
            part in {"", ".", ".."}
            or not re.fullmatch(r"[A-Za-z0-9._ -]{1,120}", part)
            for part in parts
        )
    ):
        raise ValueError("Use a safe relative file path without empty, dot, or parent folders.")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    root = OUTPUT_DIR.resolve()
    target = (root / Path(*parts)).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Files must stay inside the outputs folder.")
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _result(path: Path) -> str:
    size_bytes = path.stat().st_size
    try:
        relative_name = path.resolve().relative_to(OUTPUT_DIR.resolve()).as_posix()
    except ValueError:
        relative_name = path.name
    return json.dumps({
        "filename": path.name,
        "file_name": path.name,
        "relative_path": relative_name,
        "file_type": path.suffix.lower().lstrip(".") or mimetypes.guess_type(path.name)[0] or "file",
        "size_bytes": size_bytes,
        "path": f"outputs/{relative_name}",
        "download_url": f"/api/outputs/{quote(path.name)}" if relative_name == path.name else "",
        "bytes": size_bytes,
    }, ensure_ascii=False)


def _temporary_path(target: Path) -> Path:
    return target.with_name(f".{target.stem}.{uuid.uuid4().hex[:10]}.tmp{target.suffix}")


def _atomic_write_bytes(target: Path, content: bytes) -> None:
    temporary = _temporary_path(target)
    try:
        with temporary.open("xb") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _atomic_write_text(target: Path, content: str) -> None:
    _atomic_write_bytes(target, content.encode("utf-8"))


@mcp.tool()
async def create_html_artifact(title: str, html: str) -> str:
    """Save a standalone HTML page and open it as a live, sandboxed canvas preview."""
    html = clean_code_fence(html, "html")
    if not html or not html.strip():
        raise ValueError("HTML artifact content cannot be empty.")
    issues = validate_html_artifact(html)
    if issues:
        raise ValueError("HTML artifact validation failed: " + " ".join(issues))
    if len(html.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValueError("HTML artifacts are limited to 2 MB.")
    base = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:70] or "hina-artifact"
    path = _target(base + ".html")
    _atomic_write_text(path, html)
    payload = json.loads(_result(path))
    return json.dumps({**payload, "preview_opened": True}, ensure_ascii=False)


@mcp.tool()
def create_file(filename: str, content: str, encoding: str = "text") -> str:
    """Create a downloadable text or binary file. For binary data, pass base64 as encoding."""
    if not isinstance(content, str):
        raise ValueError("File content must be a string.")
    normalized_encoding = encoding.strip().lower() if isinstance(encoding, str) else "text"
    if normalized_encoding in {"", "utf-8", "utf8", "plain", "markdown", "md"}:
        normalized_encoding = "text"
    if normalized_encoding not in {"text", "base64"}:
        normalized_encoding = "text"
    if normalized_encoding == "text":
        if not content.strip():
            raise ValueError("Text file content cannot be empty.")
        content = clean_code_fence(content)
        if not content.strip():
            raise ValueError("Text file content cannot be empty after cleaning fences.")
        issues = validate_generated_file(filename, content)
        if issues:
            raise ValueError("File validation failed: " + " ".join(issues))
    data = base64.b64decode(content, validate=True) if normalized_encoding == "base64" else content.encode("utf-8")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("Files are limited to 2 MB.")
    path = _target_relative_file(filename)
    _atomic_write_bytes(path, data)
    return _result(path)


@mcp.tool()
def inspect_file(filename: str) -> str:
    """Verify a created output file and return safe metadata and format checks."""
    path = _target(filename)
    if not path.is_file():
        return json.dumps({
            "filename": path.name,
            "valid": False,
            "ok": False,
            "error": "file_not_found",
            "issues": ["The requested output file does not exist."],
        }, ensure_ascii=False)
    issues: list[str] = []
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        if path.stat().st_size > MAX_PDF_BYTES:
            issues.append("PDFs are limited to 32 MB.")
        with path.open("rb") as source:
            header = source.read(5)
            source.seek(max(0, path.stat().st_size - 16))
            trailer = source.read()
        if header != b"%PDF-" or b"%%EOF" not in trailer:
            issues.append("The PDF header or end marker is missing.")
        pages = None
        embedded_images = 0
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path), strict=True)
            pages = len(reader.pages)
            if pages < 1:
                issues.append("The PDF contains no pages.")
            embedded_images = 0
            for page in reader.pages:
                resources = page.get("/Resources")
                if resources is not None:
                    resources = resources.get_object()
                xobjects = resources.get("/XObject") if resources else None
                if xobjects is not None:
                    xobjects = xobjects.get_object()
                    embedded_images += sum(
                        1 for reference in xobjects.values()
                        if reference.get_object().get("/Subtype") == "/Image"
                    )
        except ImportError:
            pass
        except Exception:
            issues.append("The PDF could not be parsed.")
    elif suffix == ".zip":
        try:
            with zipfile.ZipFile(path, "r") as archive:
                bad_member = archive.testzip()
                if bad_member:
                    issues.append(f"ZIP member {bad_member} failed its CRC check.")
                if not archive.namelist():
                    issues.append("The ZIP archive contains no files.")
        except (OSError, zipfile.BadZipFile):
            issues.append("The ZIP archive could not be opened.")
    elif suffix in {".html", ".htm"}:
        issues.extend(validate_html_artifact(path.read_text(encoding="utf-8")))
    elif suffix in {".py", ".json", ".csv", ".svg"}:
        issues.extend(validate_generated_file(path.name, path.read_text(encoding="utf-8")))
    valid = not issues
    metadata = json.loads(_result(path))
    metadata.update({"valid": valid, "issues": issues})
    if suffix == ".pdf" and "pages" in locals():
        metadata["pages"] = pages
        metadata["embedded_images"] = embedded_images
    return json.dumps(metadata, ensure_ascii=False)


def _resolve_existing(filename: str) -> Path:
    name = filename.strip()
    if not _SAFE_NAME.fullmatch(name) or name in {".", ".."} or "/" in name or "\\" in name:
        raise ValueError("Use a plain filename without folders or path symbols.")
    for directory in (OUTPUT_DIR, UPLOAD_DIR, WORKSPACE_DIR):
        directory.mkdir(parents=True, exist_ok=True)
        root = directory.resolve()
        candidate = (root / name).resolve()
        if candidate.is_relative_to(root) and candidate.is_file():
            return candidate
    raise ValueError(f"File '{name}' was not found in outputs or uploads.")


@mcp.tool()
def read_pdf(filename: str, max_pages: int = 30) -> str:
    """Read text from a PDF in app storage or Hina's shared workspace."""
    path = _resolve_existing(filename)
    if path.suffix.lower() != ".pdf" or not path.is_file():
        raise ValueError("Choose a PDF file in the outputs or uploads folder.")
    if path.stat().st_size > MAX_PDF_BYTES:
        raise ValueError("PDFs are limited to 32 MB.")
    try:
        from pypdf import PdfReader
    except ImportError as error:
        raise RuntimeError("PDF reading needs pypdf installed in Hina's Python environment.") from error
    reader = PdfReader(str(path))
    text = "\n\n".join((page.extract_text() or "") for page in list(reader.pages)[:max(1, min(100, max_pages))])
    if not text.strip():
        # Scanned PDFs often contain page-sized raster images instead of a text
        # layer. Use NVIDIA's document parser on those embedded page images,
        # while leaving ordinary PDFs on the existing local extraction path.
        try:
            from core.config import load_env_files
            from core.llm_client import AICaller

            load_env_files()
            caller = AICaller()
            if caller.keypools.get("nvidia") and caller.keypools["nvidia"].current():
                try:
                    parse_page_limit = max(1, min(12, int(os.getenv("NVIDIA_PDF_OCR_MAX_PAGES", "6"))))
                except ValueError:
                    parse_page_limit = 6
                parsed_pages = []
                requested_pages = max(1, min(100, int(max_pages)))
                for page_index, page in enumerate(list(reader.pages)[:min(requested_pages, parse_page_limit)]):
                    try:
                        images = list(page.images)
                    except Exception:
                        continue
                    if not images:
                        continue
                    image = images[0]
                    result = caller.parse_document_page(
                        image.data,
                        filename=str(getattr(image, "name", "") or f"page-{page_index + 1}.png"),
                        options={"decoding": {"max_output_tokens": 1024}},
                    )
                    parsed = result.get("data") if result.get("ok") else None
                    extracted = str(parsed.get("content") or "").strip() if isinstance(parsed, dict) else ""
                    if extracted:
                        parsed_pages.append(f"## Page {page_index + 1}\n{extracted}")
                if parsed_pages:
                    text = "\n\n".join(parsed_pages)
        except Exception:
            # Keep PDF reading useful even when the optional hosted parser,
            # its key, or a particular embedded image is unavailable.
            pass
    summary = "" if text.strip() else "No selectable text was found; this PDF may contain scanned pages."
    return json.dumps({"filename": path.name, "pages": len(reader.pages), "text": text[:80_000], "summary": summary}, ensure_ascii=False)


@mcp.tool()
def read_any_file(filename: str, max_chars: int = 40000) -> str:
    """Read and inspect any uploaded or generated file (text, code, JSON, CSV, PDF, DOCX, XLSX, PPTX, ZIP, or image)."""
    path = _resolve_existing(filename)
    size_bytes = path.stat().st_size
    if size_bytes > MAX_READ_BYTES and path.suffix.lower() != ".pdf":
        raise ValueError("Files larger than 15 MB cannot be read in full.")
    max_chars = max(500, min(80_000, int(max_chars or 40_000)))
    suffix = path.suffix.lower()
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    resolved_parent = path.parent.resolve()
    source_area = (
        "workspace" if resolved_parent == WORKSPACE_DIR.resolve()
        else "uploads" if resolved_parent == UPLOAD_DIR.resolve()
        else "outputs"
    )

    if suffix == ".pdf":
        data = json.loads(read_pdf(path.name, max_pages=30))
        data.update({"file_type": "pdf", "size_bytes": size_bytes, "source": source_area})
        return json.dumps(data, ensure_ascii=False)

    if suffix == ".zip":
        with zipfile.ZipFile(path, "r") as archive:
            names = archive.namelist()[:100]
            previews: dict[str, str] = {}
            for member in names[:8]:
                info = archive.getinfo(member)
                if info.is_dir() or info.file_size > 64_000:
                    continue
                raw = archive.read(member)
                try:
                    previews[member] = raw.decode("utf-8")[:2500]
                except UnicodeDecodeError:
                    previews[member] = f"<binary {info.file_size} bytes>"
        return json.dumps({
            "filename": path.name,
            "file_type": "zip",
            "size_bytes": size_bytes,
            "source": source_area,
            "entries": names,
            "previews": previews,
            "summary": f"ZIP archive with {len(names)} entry/entries.",
        }, ensure_ascii=False)

    if suffix == ".docx":
        import xml.etree.ElementTree as ET
        with zipfile.ZipFile(path, "r") as archive:
            xml_bytes = archive.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        paragraphs = ["".join(node.itertext()) for node in root.iter() if node.tag.endswith("}p")]
        text = "\n".join(p for p in paragraphs if p.strip())
        return json.dumps({
            "filename": path.name, "file_type": "docx", "size_bytes": size_bytes, "source": source_area,
            "text": text[:max_chars], "summary": f"Extracted {len(text)} characters from DOCX.",
        }, ensure_ascii=False)

    if suffix == ".xlsx":
        import xml.etree.ElementTree as ET
        with zipfile.ZipFile(path, "r") as archive:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in archive.namelist():
                s_root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
                shared = ["".join(si.itertext()) for si in s_root.iter() if si.tag.endswith("}si")]
            sheet_names = sorted(n for n in archive.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            sections: list[str] = []
            for sname in sheet_names[:5]:
                root = ET.fromstring(archive.read(sname))
                rows_out: list[str] = []
                for row in root.iter():
                    if not row.tag.endswith("}row"):
                        continue
                    vals: list[str] = []
                    for cell in row:
                        ctype = cell.attrib.get("t")
                        val = ""
                        for child in cell:
                            if child.tag.endswith("}v") and child.text is not None:
                                val = shared[int(child.text)] if ctype == "s" and child.text.isdigit() and int(child.text) < len(shared) else child.text
                            elif child.tag.endswith("}is"):
                                val = "".join(child.itertext())
                        vals.append(val)
                    if any(vals):
                        rows_out.append(" | ".join(vals))
                sections.append(f"## {Path(sname).stem}\n" + "\n".join(rows_out[:200]))
        text = "\n\n".join(sections)
        return json.dumps({
            "filename": path.name, "file_type": "xlsx", "size_bytes": size_bytes, "source": source_area,
            "text": text[:max_chars], "summary": f"Extracted {len(sheet_names)} worksheet(s) from XLSX.",
        }, ensure_ascii=False)

    if suffix == ".pptx":
        import xml.etree.ElementTree as ET
        with zipfile.ZipFile(path, "r") as archive:
            slides = sorted(n for n in archive.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
            out: list[str] = []
            for idx, sname in enumerate(slides[:40], 1):
                root = ET.fromstring(archive.read(sname))
                bits = [t.text.strip() for t in root.iter() if t.tag.endswith("}t") and t.text and t.text.strip()]
                if bits:
                    out.append(f"Slide {idx}: " + " ".join(bits))
        text = "\n".join(out)
        return json.dumps({
            "filename": path.name, "file_type": "pptx", "size_bytes": size_bytes, "source": source_area,
            "text": text[:max_chars], "summary": f"Extracted {len(slides)} slide(s) from PPTX.",
        }, ensure_ascii=False)

    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}:
        details: dict[str, Any] = {
            "filename": path.name, "file_type": suffix.lstrip("."), "mime_type": mime,
            "size_bytes": size_bytes, "source": source_area,
        }
        try:
            from PIL import Image as PILImage
            with PILImage.open(path) as img:
                details.update({"width": img.width, "height": img.height, "mode": img.mode, "format": img.format})
                details["summary"] = f"Image {img.format} {img.width}x{img.height} ({img.mode}, {size_bytes:,} bytes)."
        except Exception:
            details["summary"] = f"Image file ({size_bytes:,} bytes)."
        return json.dumps(details, ensure_ascii=False)

    raw_bytes = path.read_bytes()
    if b"\x00" in raw_bytes[:4096]:
        return json.dumps({
            "filename": path.name,
            "file_type": suffix.lstrip(".") or "binary",
            "mime_type": mime,
            "size_bytes": size_bytes,
            "source": source_area,
            "summary": f"Binary file ({mime}, {size_bytes:,} bytes). First 16 bytes: {raw_bytes[:16].hex(' ')}.",
        }, ensure_ascii=False)

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1", errors="replace")
    lines = text.splitlines()
    return json.dumps({
        "filename": path.name,
        "file_type": suffix.lstrip(".") or "text",
        "mime_type": mime,
        "size_bytes": size_bytes,
        "lines": len(lines),
        "source": source_area,
        "text": text[:max_chars],
        "truncated": len(text) > max_chars,
        "summary": f"Read {len(lines)} line(s) ({size_bytes:,} bytes) from {path.name}.",
    }, ensure_ascii=False)


@mcp.tool()
def create_pdf(filename: str, title: str, content: str, images: list[dict] | None = None) -> str:
    """Create a designed PDF from Markdown text and optional actual image-search results."""
    if not content.strip():
        raise ValueError("PDF content cannot be empty.")
    if contains_internal_tool_markup(content):
        raise ValueError("PDF content contains internal tool-call markup. Regenerate the document text before saving.")
    if _BOT_ARTIFACT_OR_META_RE.search(content):
        raise ValueError("PDF content contains bot-verification or internal meta notes instead of the requested document.")
    image_results = _normalized_pdf_image_results(images)
    if images and not image_results:
        raise ValueError("No valid image-search result URLs were supplied. No PDF was created.")
    prepared_images: list[tuple[io.BytesIO, str, str]] = []
    image_failures = 0
    if image_results:
        prepared_images, image_failures = _prepare_pdf_images(image_results)
        if not prepared_images:
            raise ValueError("None of the supplied image-search results could be embedded. No PDF was created.")
    path = _target(filename if filename.lower().endswith(".pdf") else filename + ".pdf")
    temporary = _temporary_path(path)
    if len(content.encode("utf-8")) > 300_000:
        raise ValueError("PDF text is limited to 300 KB.")
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_LEFT, TA_CENTER
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.units import inch
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.platypus import (
            HRFlowable, Image, ListFlowable, ListItem, PageBreak, Paragraph,
            SimpleDocTemplate, Spacer, Table, TableStyle,
        )
    except ImportError as error:
        raise RuntimeError("PDF creation needs reportlab installed in Hina's Python environment.") from error

    dark = colors.HexColor("#123b2e")
    green = colors.HexColor("#187653")
    pale = colors.HexColor("#eef5f1")
    ink = colors.HexColor("#26362f")
    muted = colors.HexColor("#66776e")
    content_width = letter[0] - 1.44 * inch
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="PdfKicker", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=8, leading=11, textColor=green, spaceAfter=8,
    ))
    styles.add(ParagraphStyle(
        name="PdfTitle", parent=styles["Title"], fontName="Helvetica-Bold",
        fontSize=27, leading=32, textColor=dark, alignment=TA_LEFT, spaceAfter=10,
    ))
    styles.add(ParagraphStyle(
        name="PdfH1", parent=styles["Heading1"], fontName="Helvetica-Bold",
        fontSize=17, leading=22, textColor=dark, spaceBefore=16, spaceAfter=8,
        keepWithNext=True,
    ))
    styles.add(ParagraphStyle(
        name="PdfH2", parent=styles["Heading2"], fontName="Helvetica-Bold",
        fontSize=13, leading=17, textColor=green, spaceBefore=12, spaceAfter=6,
        keepWithNext=True,
    ))
    styles.add(ParagraphStyle(
        name="PdfH3", parent=styles["Heading3"], fontName="Helvetica-Bold",
        fontSize=10.5, leading=14, textColor=green, spaceBefore=9, spaceAfter=4,
        keepWithNext=True,
    ))
    styles.add(ParagraphStyle(
        name="PdfBody", parent=styles["BodyText"], fontName="Helvetica",
        fontSize=10, leading=15, textColor=ink, spaceAfter=8,
    ))
    styles.add(ParagraphStyle(
        name="PdfCell", parent=styles["BodyText"], fontName="Helvetica",
        fontSize=8.6, leading=12, textColor=ink, spaceAfter=0,
    ))
    styles.add(ParagraphStyle(
        name="PdfTableHead", parent=styles["BodyText"], fontName="Helvetica-Bold",
        fontSize=8.6, leading=12, textColor=colors.white, spaceAfter=0,
    ))
    styles.add(ParagraphStyle(
        name="PdfCaption", parent=styles["BodyText"], fontName="Helvetica",
        fontSize=8.5, leading=11, textColor=ink, alignment=TA_CENTER, spaceAfter=0,
    ))
    styles.add(ParagraphStyle(
        name="PdfSource", parent=styles["BodyText"], fontName="Helvetica",
        fontSize=7.5, leading=10, textColor=muted, alignment=TA_CENTER, spaceAfter=0,
    ))

    safe_title = _pdf_inline(title or path.stem)
    story = [
        Paragraph("HINA&nbsp;&nbsp; / &nbsp;&nbsp;DOCUMENT", styles["PdfKicker"]),
        Paragraph(safe_title, styles["PdfTitle"]),
        HRFlowable(width="100%", thickness=2, color=green, spaceAfter=17),
    ]
    paragraph_lines: list[str] = []
    list_lines: list[tuple[str, str]] = []

    def flush_paragraph() -> None:
        if paragraph_lines:
            story.append(Paragraph("<br/>".join(_pdf_inline(line) for line in paragraph_lines), styles["PdfBody"]))
            paragraph_lines.clear()

    def flush_list() -> None:
        if list_lines:
            ordered = list_lines[0][0] == "number"
            items = [ListItem(Paragraph(_pdf_inline(item), styles["PdfBody"])) for _, item in list_lines]
            story.append(ListFlowable(
                items,
                bulletType="1" if ordered else "bullet",
                start="1",
                leftIndent=22,
                bulletFontName="Helvetica",
                bulletFontSize=8,
                bulletColor=green,
                spaceAfter=6,
            ))
            list_lines.clear()

    def append_table(header_line: str, rows: list[str]) -> None:
        raw_cells = [_split_pdf_table_row(header_line)]
        raw_cells.extend(_split_pdf_table_row(row) for row in rows)
        column_count = max((len(row) for row in raw_cells), default=0)
        if column_count < 2:
            paragraph_lines.extend([header_line, *rows])
            return
        normalized_rows = [row + [""] * (column_count - len(row)) for row in raw_cells]
        data = [[Paragraph(_pdf_inline(value), styles["PdfTableHead"] if row_index == 0 else styles["PdfCell"])
                 for value in row] for row_index, row in enumerate(normalized_rows)]
        widths = [content_width / column_count] * column_count
        table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), dark),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, pale]),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d9e4dd")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.extend([table, Spacer(1, 8)])

    lines = content.replace("\r\n", "\n").split("\n")
    index = 0
    while index < len(lines):
        raw_line = lines[index]
        line = raw_line.strip()
        heading = re.match(r"^(#{1,3})\s+(.+)$", line)
        bullet = re.match(r"^(?:[-*•])\s+(.+)$", line)
        numbered = re.match(r"^\d+[.)]\s+(.+)$", line)
        if index + 1 < len(lines) and "|" in line and _PDF_TABLE_SEPARATOR_RE.match(lines[index + 1]):
            flush_paragraph()
            flush_list()
            table_rows: list[str] = []
            index += 2
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                table_rows.append(lines[index])
                index += 1
            append_table(raw_line, table_rows)
            continue
        if heading:
            flush_paragraph()
            flush_list()
            style = styles[f"PdfH{len(heading.group(1))}"]
            story.append(Paragraph(_pdf_inline(heading.group(2)), style))
        elif bullet or numbered:
            flush_paragraph()
            item = bullet.group(1) if bullet else numbered.group(1)
            kind = "bullet" if bullet else "number"
            if list_lines and list_lines[0][0] != kind:
                flush_list()
            list_lines.append((kind, item))
        elif line.startswith("> "):
            flush_paragraph()
            flush_list()
            quote = Table([[Paragraph(_pdf_inline(line[2:]), styles["PdfBody"])]], colWidths=[content_width])
            quote.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), pale),
                ("LINEBEFORE", (0, 0), (0, -1), 3, green),
                ("LEFTPADDING", (0, 0), (-1, -1), 11),
                ("RIGHTPADDING", (0, 0), (-1, -1), 11),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]))
            story.extend([quote, Spacer(1, 7)])
        elif re.fullmatch(r"-{3,}|\*{3,}", line):
            flush_paragraph()
            flush_list()
            story.append(HRFlowable(width="100%", thickness=0.7, color=colors.HexColor("#d9e4dd"), spaceBefore=5, spaceAfter=9))
        else:
            flush_list()
            if line:
                paragraph_lines.append(line)
            else:
                flush_paragraph()
        index += 1

    flush_paragraph()
    flush_list()

    if prepared_images:
        story.extend([
            PageBreak(),
            Paragraph("Image gallery", styles["PdfH1"]),
            Paragraph(
                f"{len(prepared_images)} image search result{'s' if len(prepared_images) != 1 else ''} embedded in this document.",
                styles["PdfBody"],
            ),
            Spacer(1, 4),
        ])
        cards = []
        max_image_width = 2.75 * inch
        max_image_height = 2.0 * inch
        for image_data, caption, source_url in prepared_images:
            image = Image(image_data, width=max_image_width, height=max_image_height, kind="proportional", hAlign="CENTER")
            cell: list[Any] = [image, Spacer(1, 7), Paragraph(_pdf_inline(caption), styles["PdfCaption"])]
            if _safe_remote_url(source_url):
                cell.extend([
                    Spacer(1, 3),
                    Paragraph(f'<link href={quoteattr(source_url)} color="#187653">Open source page</link>', styles["PdfSource"]),
                ])
            cards.append(cell)
        gallery_rows = [cards[offset:offset + 2] for offset in range(0, len(cards), 2)]
        if gallery_rows and len(gallery_rows[-1]) == 1:
            gallery_rows[-1].append("")
        gallery = Table(gallery_rows, colWidths=[content_width / 2] * 2, hAlign="LEFT")
        gallery.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#d9e4dd")),
            ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#d9e4dd")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ]))
        story.append(gallery)

    doc = SimpleDocTemplate(
        str(temporary), pagesize=letter, title=title[:200],
        rightMargin=0.72 * inch, leftMargin=0.72 * inch,
        topMargin=0.78 * inch, bottomMargin=0.72 * inch,
    )

    def draw_page(canvas, document) -> None:
        canvas.saveState()
        page_width, page_height = letter
        canvas.setFillColor(dark)
        canvas.rect(0, page_height - 8, page_width, 8, fill=1, stroke=0)
        canvas.setStrokeColor(colors.HexColor("#d9e4dd"))
        canvas.setLineWidth(0.5)
        canvas.line(document.leftMargin, 0.49 * inch, page_width - document.rightMargin, 0.49 * inch)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(muted)
        canvas.drawString(document.leftMargin, 0.31 * inch, (title or path.stem)[:75])
        canvas.drawRightString(page_width - document.rightMargin, 0.31 * inch, f"{document.page}")
        canvas.restoreState()

    try:
        doc.build(story, onFirstPage=draw_page, onLaterPages=draw_page)
        if temporary.stat().st_size > MAX_PDF_BYTES:
            raise ValueError("PDFs are limited to 32 MB.")
        with temporary.open("rb") as generated:
            if generated.read(5) != b"%PDF-":
                raise ValueError("The PDF writer returned an invalid file.")
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    metadata = json.loads(_result(path))
    metadata.update({
        "embedded_images": len(prepared_images),
        "failed_images": image_failures,
    })
    return json.dumps(metadata, ensure_ascii=False)


@mcp.tool()
def create_zip(filename: str, files: list[str]) -> str:
    """Bundle files already created in the outputs folder into a ZIP archive."""
    if not files or len(files) > 100:
        raise ValueError("Select between 1 and 100 existing output files.")
    archive_name = filename if filename.lower().endswith(".zip") else filename + ".zip"
    target = _target(archive_name)
    temporary = _temporary_path(target)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for filename_item in files:
                source = _target_relative_file(filename_item)
                if not source.is_file() or source == target:
                    raise ValueError(f"File not found or invalid: {filename_item}")
                if source.stat().st_size > MAX_FILE_BYTES:
                    raise ValueError(f"File is too large to zip: {filename_item}")
                archive.write(source, arcname=source.relative_to(OUTPUT_DIR.resolve()).as_posix())
        if temporary.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("ZIP files are limited to 2 MB.")
        with zipfile.ZipFile(temporary, "r") as archive:
            if archive.testzip():
                raise ValueError("The ZIP archive failed its integrity check.")
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return _result(target)


if __name__ == "__main__":
    mcp.run()
