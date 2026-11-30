"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Cloud,
  Code2,
  Download,
  Eye,
  FileArchive,
  FileCode2,
  FileText,
  Image as ImageIcon,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { CodeBlock } from "../../features/chat/rich/CodeBlock";
import "../../features/chat/styles/chat.css";

interface CloudFile {
  name: string;
  area: "outputs" | "uploads" | "workspace";
  ext: string;
  category: "artifact" | "document" | "code" | "media" | "archive" | "other";
  sizeBytes: number;
  modifiedAt: string;
  downloadUrl: string;
  previewable: boolean;
}

const CATEGORIES = [
  { id: "all", label: "All files" },
  { id: "artifact", label: "Artifacts & HTML" },
  { id: "document", label: "Documents & Notes" },
  { id: "code", label: "Code" },
  { id: "media", label: "Media" },
] as const;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function fileIcon(category: CloudFile["category"]) {
  switch (category) {
    case "artifact":
      return <Sparkles size={18} />;
    case "code":
      return <FileCode2 size={18} />;
    case "media":
      return <ImageIcon size={18} />;
    case "archive":
      return <FileArchive size={18} />;
    default:
      return <FileText size={18} />;
  }
}

export default function CloudPage() {
  const [files, setFiles] = useState<CloudFile[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState<string>("all");
  const [previewFile, setPreviewFile] = useState<CloudFile | null>(null);
  const [previewText, setPreviewText] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);

  const loadFiles = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await fetch("/api/cloud", { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as { files?: CloudFile[] };
      setFiles(Array.isArray(data.files) ? data.files : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load cloud files.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => { void loadFiles(); });
    return () => window.cancelAnimationFrame(frame);
  }, [loadFiles]);

  const openPreview = async (file: CloudFile) => {
    setPreviewFile(file);
    setPreviewText("");
    if (file.category === "media" || file.ext === "pdf") return;
    setPreviewLoading(true);
    try {
      const res = await fetch(`/api/cloud?preview=${encodeURIComponent(file.name)}`, { cache: "no-store" });
      const data = (await res.json()) as { content?: string };
      setPreviewText(data.content ?? "");
    } catch {
      setPreviewText("Could not load file preview.");
    } finally {
      setPreviewLoading(false);
    }
  };

  const deleteFile = async (file: CloudFile) => {
    try {
      const res = await fetch(
        `/api/cloud?name=${encodeURIComponent(file.name)}&area=${encodeURIComponent(file.area)}`,
        { method: "DELETE" },
      );
      if (res.ok) {
        setFiles((prev) => prev.filter((item) => !(item.name === file.name && item.area === file.area)));
        if (previewFile?.name === file.name) setPreviewFile(null);
      }
    } catch {
      /* ignore */
    }
  };

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    return files.filter((f) => {
      if (category !== "all" && f.category !== category) return false;
      if (q && !f.name.toLowerCase().includes(q) && !f.ext.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [files, category, search]);

  return (
    <div className="cloud-root">
      <header className="cloud-header">
        <div className="cloud-header-left">
          <Link href="/chat" className="cloud-back-btn">
            <ArrowLeft size={16} />
            <span>Back to Chat</span>
          </Link>
          <div className="cloud-title-group">
            <span className="cloud-logo-badge"><Cloud size={18} /></span>
            <div>
              <h1>Hina Cloud</h1>
              <p>All generated artifacts, notes, code, and uploaded files</p>
            </div>
          </div>
        </div>
        <div className="cloud-header-actions">
          <div className="cloud-search-box">
            <Search size={14} />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.currentTarget.value)}
              placeholder="Filter files by name or extension…"
            />
          </div>
          <button type="button" className="cloud-refresh-btn" onClick={() => void loadFiles()} title="Refresh">
            <RefreshCw size={15} className={loading ? "spin" : ""} />
            <span>Refresh</span>
          </button>
        </div>
      </header>

      <nav className="cloud-tabs" aria-label="File categories">
        {CATEGORIES.map((tab) => (
          <button
            key={tab.id}
            type="button"
            data-active={category === tab.id}
            onClick={() => setCategory(tab.id)}
          >
            {tab.label}
          </button>
        ))}
        <span className="cloud-count">{visible.length} {visible.length === 1 ? "file" : "files"}</span>
      </nav>

      <main className="cloud-main">
        {error && <div className="cloud-error">{error}</div>}
        {!loading && visible.length === 0 ? (
          <div className="cloud-empty">
            <Cloud size={36} />
            <h2>No files in this view</h2>
            <p>Artifacts, markdown notes, PDFs, and uploaded files from your Hina chats appear here automatically.</p>
          </div>
        ) : (
          <div className="cloud-grid">
            {visible.map((file) => (
              <article key={`${file.area}:${file.name}`} className="cloud-card" data-category={file.category}>
                <div className="cloud-card-top">
                  <span className="cloud-card-icon">{fileIcon(file.category)}</span>
                  <div className="cloud-card-meta">
                    <strong title={file.name}>{file.name}</strong>
                    <span>
                      .{file.ext} · {formatBytes(file.sizeBytes)} · {new Date(file.modifiedAt).toLocaleString()}
                    </span>
                  </div>
                  <span className="cloud-area-badge" data-area={file.area}>
                    {file.area === "workspace" || file.area === "uploads" ? "Sent" : file.category === "artifact" ? "Artifact" : "Output"}
                  </span>
                </div>
                <div className="cloud-card-actions">
                  {file.previewable && (
                    <button type="button" onClick={() => void openPreview(file)}>
                      {file.category === "code" ? <Code2 size={14} /> : <Eye size={14} />}
                      <span>Preview</span>
                    </button>
                  )}
                  <a href={file.downloadUrl} download={file.name}>
                    <Download size={14} />
                    <span>Download</span>
                  </a>
                  <button
                    type="button"
                    className="cloud-delete-btn"
                    onClick={() => void deleteFile(file)}
                    title="Delete file"
                    aria-label={`Delete ${file.name}`}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </main>

      {previewFile && (
        <div className="cloud-modal" role="dialog" aria-modal="true" aria-label={previewFile.name}>
          <button type="button" className="cloud-modal-backdrop" onClick={() => setPreviewFile(null)} aria-label="Close preview" />
          <div className="cloud-modal-panel">
            <header>
              <strong>{previewFile.name}</strong>
              <div className="cloud-modal-actions">
                <a href={previewFile.downloadUrl} download={previewFile.name}>
                  <Download size={14} />
                  <span>Download</span>
                </a>
                <button type="button" onClick={() => setPreviewFile(null)} aria-label="Close">
                  <X size={16} />
                </button>
              </div>
            </header>
            <div className="cloud-modal-body">
              {previewLoading ? (
                <div className="cloud-preview-loading">Loading preview…</div>
              ) : previewFile.category === "media" ? (
                <img src={previewFile.downloadUrl} alt={previewFile.name} className="cloud-preview-img" />
              ) : previewFile.ext === "html" || previewFile.ext === "htm" ? (
                <iframe
                  title={previewFile.name}
                  sandbox="allow-scripts"
                  srcDoc={previewText}
                  className="cloud-preview-iframe"
                />
              ) : previewFile.ext === "pdf" ? (
                <div className="cloud-preview-loading">
                  PDF preview is available via download.{" "}
                  <a href={previewFile.downloadUrl} download={previewFile.name}>Download {previewFile.name}</a>
                </div>
              ) : (
                <CodeBlock lang={previewFile.ext} code={previewText} />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
