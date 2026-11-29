"""Lightweight checks for generated source files before they reach disk or canvas."""

from __future__ import annotations

import ast
import csv
import io
import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

_INTERNAL_TOOL_MARKUP_RE = re.compile(
    r"<tool_call\b|</?function=|</?parameter=|\{\s*\"tool_call\"\s*:|<\|[a-z][a-z0-9_]*\|>",
    re.IGNORECASE,
)
_GENERATION_REFUSAL_RE = re.compile(
    r"\b(?:i\s+)?(?:cannot|can't|am unable to|could not|couldn't)\s+(?:create|provide|write|prepare|generate)\b|"
    r"(?:not enough|insufficient)\s+(?:relevant\s+)?(?:evidence|information|sources)|no source-backed content",
    re.IGNORECASE,
)
_CODE_OR_HTML_HINT_RE = re.compile(
    r"(?i)<!doctype\s+html\b|<html\b|<head\b|<body\b|<form\b|<script\b|<style\b|\bdef\s+\w+\s*\(|\bclass\s+\w+|\bimport\s+\w+|\bexport\s+(?:default|function|const)\b"
)
_UNFINISHED_STUB_RE = re.compile(
    r"(?i)(?:\.\.\.\s*(?:rest|remaining|other)\s+of\s+(?:the\s+)?(?:code|file)|<!--\s*(?:todo|placeholder)\b|\bTODO:\s*(?:implement|add|replace|finish))"
)
_SOURCE_NARRATION_RE = re.compile(
    r"(?im)^\s*(?:i(?:['’](?:ll|m|ve|d)|\s+(?:will|need to|should|can|want to|have to|am going to))|"
    r"let me|let['’]s|first,?\s+i\b|now\s+i\b|here(?:'s| is the)\b)"
)


def contains_internal_tool_markup(source: str) -> bool:
    """Detect model control syntax that must never be saved or shown as a document."""
    return bool(_INTERNAL_TOOL_MARKUP_RE.search(source or ""))


def looks_like_generation_refusal(source: str) -> bool:
    """Detect refusal prose without flagging error-handling strings inside real code or HTML."""
    text = (source or "").strip()
    if not text:
        return False
    if _CODE_OR_HTML_HINT_RE.search(text) and len(text) >= 180:
        return False
    return bool(_GENERATION_REFUSAL_RE.search(text))


class _StructureParser(HTMLParser):
    _TRACKED = {
        "html", "head", "body", "main", "header", "footer", "nav", "section",
        "article", "div", "form", "button", "script", "style", "ul", "ol",
        "li", "table", "thead", "tbody", "tr", "th", "td",
    }
    _VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in self._TRACKED and tag not in self._VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        return

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag not in self._TRACKED or tag in self._VOID:
            return
        if tag not in self.stack:
            self.errors.append(f"Closing </{tag}> has no matching opening tag.")
            return
        index = len(self.stack) - 1 - self.stack[::-1].index(tag)
        if index != len(self.stack) - 1:
            self.errors.append(f"Tag <{self.stack[-1]}> was not closed before </{tag}>.")
        del self.stack[index:]


def clean_code_fence(source: str, language: str | None = None) -> str:
    """Remove one surrounding Markdown fence without changing source inside it."""
    value = source.strip()
    match = re.fullmatch(r"```(?:[\w+-]+)?\s*\n?(.*?)\n?```", value, re.DOTALL)
    if match:
        value = match.group(1)
    return value.strip() + "\n"


def validate_html_artifact(source: str) -> list[str]:
    issues: list[str] = []
    if not isinstance(source, str) or not source.strip():
        return ["HTML content is empty."]
    if contains_internal_tool_markup(source):
        issues.append("HTML contains internal tool-call markup.")
    if looks_like_generation_refusal(source):
        issues.append("HTML contains a refusal or status message instead of the requested artifact.")
    if len(source.encode("utf-8")) > 2_000_000:
        return ["HTML artifacts are limited to 2 MB."]
    html = source.strip()
    for needle, message in (
        (r"(?i)<!doctype\s+html\s*>", "Include a complete <!doctype html> document."),
        (r"(?i)<html\b", "Include an opening <html> tag."),
        (r"(?i)</html\s*>", "Close the document with </html>."),
        (r"(?i)<head\b", "Include a <head> section."),
        (r"(?i)<body\b", "Include a <body> section."),
        (r"(?i)</body\s*>", "Close the document with </body>."),
    ):
        if not re.search(needle, html):
            issues.append(message)
    if _UNFINISHED_STUB_RE.search(html):
        issues.append("Replace unfinished TODO or stub markers with the complete implementation.")
    if len(html) > 1000 and html.count("\n") < 4:
        issues.append("Format HTML, CSS, and JavaScript across readable indented lines; the file is minified.")
    parser = _StructureParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception as error:  # HTMLParser reports malformed markup inconsistently.
        issues.append(f"The HTML structure could not be parsed: {error}")
    issues.extend(parser.errors[:6])
    remaining = [tag for tag in parser.stack if tag in {"html", "head", "body", "main", "script", "style", "form", "section", "div"}]
    if remaining:
        issues.append("Close the remaining HTML tags: " + ", ".join(f"</{tag}>" for tag in remaining[-6:]) + ".")
    return list(dict.fromkeys(issues))


def validate_generated_file(filename: str, content: str) -> list[str]:
    suffix = Path(filename).suffix.casefold()
    source = clean_code_fence(content)
    if contains_internal_tool_markup(source):
        return ["The content contains internal tool-call markup; regenerate the file body before saving."]
    if looks_like_generation_refusal(source):
        return ["The content is a refusal or status message, not the requested file body."]
    if _SOURCE_NARRATION_RE.search(source):
        return ["The content includes assistant progress narration instead of only the requested source code."]
    if suffix in {".html", ".htm"}:
        return validate_html_artifact(source)
    if suffix == ".py":
        try:
            ast.parse(source, filename=filename)
        except SyntaxError as error:
            return [f"Python syntax error at line {error.lineno}: {error.msg}."]
        return []
    if suffix in {".sh", ".bash"}:
        shell = shutil.which("bash") or shutil.which("sh")
        if shell:
            try:
                parsed = subprocess.run(
                    [shell, "-n"], input=source, capture_output=True, text=True, timeout=4, check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                return [f"Shell syntax could not be checked safely: {type(error).__name__}."]
            if parsed.returncode:
                detail = (parsed.stderr or parsed.stdout or "invalid shell syntax").strip().splitlines()
                return [f"Shell syntax error: {detail[0][:180] if detail else 'invalid shell syntax'}."]
        elif not source.startswith("#!"):
            return ["Shell scripts must start with a valid shebang so their interpreter is explicit."]
    if suffix == ".json":
        try:
            json.loads(source)
        except json.JSONDecodeError as error:
            return [f"JSON syntax error at line {error.lineno}, column {error.colno}: {error.msg}."]
    if suffix == ".csv":
        try:
            rows = list(csv.reader(io.StringIO(source)))
        except csv.Error as error:
            return [f"CSV syntax error: {error}."]
        if not rows or not any(cell.strip() for cell in rows[0]):
            return ["CSV must include a non-empty header row."]
        width = len(rows[0])
        if any(len(row) != width for row in rows[1:] if row):
            return ["CSV rows must have the same number of columns as the header."]
    if suffix == ".svg":
        try:
            root = ET.fromstring(source)
        except ET.ParseError as error:
            return [f"SVG syntax error: {error}."]
        if root.tag.rsplit("}", 1)[-1].lower() != "svg":
            return ["SVG files must have an <svg> root element."]
    return []
