"use client";
import { useMemo, useState, type ReactNode } from "react";
import { Check, ChevronDown, ChevronUp, Copy, ExternalLink, WrapText } from "lucide-react";
import { useCanvas } from "../canvas-context";

const KEYWORDS = new Set([
  "import", "from", "export", "default", "const", "let", "var", "function", "return", "if", "else",
  "elif", "for", "while", "in", "of", "switch", "case", "break", "continue", "try", "catch", "except",
  "finally", "raise", "throw", "new", "class", "extends", "implements", "interface", "type", "enum",
  "async", "await", "yield", "def", "lambda", "with", "as", "pass", "None", "True", "False", "true",
  "false", "null", "undefined", "void", "typeof", "instanceof", "struct", "fn", "pub", "impl", "use",
  "match", "select", "where", "and", "or", "not", "is", "echo", "exit", "local",
]);

const TYPES = new Set([
  "string", "number", "boolean", "object", "any", "unknown", "never", "int", "float", "str", "bool",
  "list", "dict", "set", "tuple", "Promise", "Record", "Array", "Map", "Set", "ReactNode", "Response",
  "Request", "NextResponse", "Path", "Optional", "Union", "Any", "Dict", "List", "Tuple",
]);

const TOKEN_RE =
  /(\/\/[^\n]*|#[^\n]*|\/\*[\s\S]*?\*\/|"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|<\/?[A-Za-z][A-Za-z0-9:-]*|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b(?=\s*\()|\b[A-Za-z_][A-Za-z0-9_]*\b|[{}()[\].,:;+-/*=<>!&|?]+)/g;

function highlightLine(line: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let last = 0;
  let key = 0;
  TOKEN_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = TOKEN_RE.exec(line)) !== null) {
    if (match.index > last) {
      nodes.push(line.slice(last, match.index));
    }
    const tok = match[0];
    let cls = "";
    if (tok.startsWith("//") || tok.startsWith("#") || tok.startsWith("/*")) {
      cls = "tok-com";
    } else if (tok.startsWith('"') || tok.startsWith("'") || tok.startsWith("`")) {
      cls = "tok-str";
    } else if (tok.startsWith("<")) {
      cls = "tok-tag";
    } else if (/^\d/.test(tok)) {
      cls = "tok-num";
    } else if (KEYWORDS.has(tok)) {
      cls = "tok-kw";
    } else if (TYPES.has(tok)) {
      cls = "tok-type";
    } else if (/^[A-Za-z_]/.test(tok) && line[match.index + tok.length] === "(") {
      cls = "tok-fn";
    } else if (/^[{}()[\].,:;+\-/*=<>!&|?]+$/.test(tok)) {
      cls = "tok-op";
    }
    nodes.push(cls ? <span key={key++} className={cls}>{tok}</span> : tok);
    last = match.index + tok.length;
  }
  if (last < line.length) {
    nodes.push(line.slice(last));
  }
  return nodes.length ? nodes : [" "];
}

export function CodeBlock({ lang, code }: { lang?: string; code: string }) {
  const [copied, setCopied] = useState(false);
  const [wrap, setWrap] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const canvas = useCanvasSafe();

  const normalizedLang = (lang || "text").trim().toLowerCase();
  const lines = useMemo(() => code.replace(/\r\n/g, "\n").split("\n"), [code]);
  const isLong = lines.length > 18;
  const visibleLines = collapsed ? lines.slice(0, 10) : lines;
  const highlighted = useMemo(
    () => visibleLines.map((line) => highlightLine(line)),
    [visibleLines],
  );

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    } catch {
      /* ignore */
    }
  };

  const openInCanvas = () => {
    if (!canvas) return;
    const isHtml = normalizedLang === "html" || normalizedLang === "htm" || /^\s*<!doctype\s+html/i.test(code);
    const isMd = normalizedLang === "md" || normalizedLang === "markdown";
    canvas.open({
      id: `code-${Date.now()}`,
      title: isHtml ? "HTML Preview" : `${normalizedLang.toUpperCase()} Snippet`,
      kind: isHtml ? "html" : isMd ? "markdown" : "code",
      language: normalizedLang,
      content: code,
    });
  };

  return (
    <div className="code" data-wrap={wrap} data-collapsed={collapsed}>
      <div className="code-head">
        <div className="code-head-left">
          <span className="code-dots" aria-hidden>
            <i />
            <i />
            <i />
          </span>
          <span className="code-lang-badge">{normalizedLang}</span>
          <span className="code-line-count">{lines.length} {lines.length === 1 ? "line" : "lines"}</span>
        </div>
        <div className="code-head-actions">
          <button
            type="button"
            onClick={() => setWrap((w) => !w)}
            aria-pressed={wrap}
            title={wrap ? "Disable line wrap" : "Wrap lines"}
          >
            <WrapText size={13} />
            <span>{wrap ? "Wrapped" : "Wrap"}</span>
          </button>
          {canvas && (
            <button type="button" onClick={openInCanvas} title="Open in interactive Canvas">
              <ExternalLink size={13} />
              <span>Canvas</span>
            </button>
          )}
          {isLong && (
            <button type="button" onClick={() => setCollapsed((c) => !c)} title={collapsed ? "Expand code" : "Collapse code"}>
              {collapsed ? <ChevronDown size={13} /> : <ChevronUp size={13} />}
              <span>{collapsed ? "Expand" : "Collapse"}</span>
            </button>
          )}
          <button type="button" onClick={copy} aria-label="Copy code" className="code-copy-btn" data-copied={copied}>
            {copied ? <Check size={13} /> : <Copy size={13} />}
            <span>{copied ? "Copied" : "Copy"}</span>
          </button>
        </div>
      </div>
      <div className="code-body">
        <pre>
          <code>
            {highlighted.map((tokens, idx) => (
              <span key={idx} className="code-line">
                <span className="code-ln" aria-hidden>{idx + 1}</span>
                <span className="code-lc">{tokens}</span>
              </span>
            ))}
          </code>
        </pre>
        {collapsed && (
          <button type="button" className="code-expand-bar" onClick={() => setCollapsed(false)}>
            Show remaining {lines.length - 10} lines
          </button>
        )}
      </div>
    </div>
  );
}

function useCanvasSafe() {
  try {
    return useCanvas();
  } catch {
    return null;
  }
}