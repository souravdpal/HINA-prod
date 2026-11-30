import type { ArtifactKind } from "./protocol";

/**
 * MODEL FEATURE MAKER
 * One JSON-serialisable object that decides what the UI detects and how.
 * Edit here, or live in the UI (Settings icon -> toggles / raw JSON).
 * Icon names refer to the registry in ./icons.ts.
 */
export interface ModelConfig {
  name: string;
  protocol: {
    socketUrl: string;
    doneKey: string;          // frame key that ends a turn (value must be true)
    stallMs: number;          // no frames for this long while running -> "stalled" hint
    reconnectMs: number;
    plainTextFallback: boolean; // non-JSON frames are shown as text instead of dropped
  };
  /** which structured event types render at all */
  features: {
    status: boolean; toolCalls: boolean; tables: boolean; images: boolean;
    links: boolean; artifacts: boolean; canvas: boolean; errors: boolean;
  };
  /** what to detect inside streamed text */
  markdown: {
    headings: boolean; bold: boolean; italic: boolean; highlight: boolean; inlineCode: boolean;
    codeBlocks: boolean; lists: boolean; quotes: boolean; callouts: boolean;
    tables: boolean; images: boolean; links: boolean; bareUrls: boolean;
  };
  toolCalls: { collapseWhenDone: boolean; showArgs: boolean };
  canvas: { autoOpen: boolean };
  tools: Record<string, { label: string; icon: string }>;
  toolFallback: { label: string; icon: string };
  /** regex tested against the full URL, first match wins */
  linkIcons: Array<{ match: string; icon: string }>;
  linkDefaultIcon: string;
  /** > [!NOTE] style blocks */
  callouts: Record<string, { label: string; icon: string; tone: "info" | "tip" | "warn" | "danger" }>;
  /** ```info-string fences that open in the canvas instead of inline code */
  fences: Array<{ match: string; kind: ArtifactKind }>;
}

export function normalizeSocketUrl(url: string): string {
  return url.replace(/^ws:\/\/localhost(?=[:/]|$)/i, "ws://127.0.0.1");
}

export const defaultConfig: ModelConfig = {
  name: "Hina.v4",
  protocol: {
    socketUrl: normalizeSocketUrl(process.env.NEXT_PUBLIC_CHAT_WS_URL ?? "ws://127.0.0.1:8787"),
    doneKey: "done",
    stallMs: 30000,
    reconnectMs: 2000,
    plainTextFallback: true,
  },
  features: { status: true, toolCalls: true, tables: true, images: true, links: true, artifacts: true, canvas: true, errors: true },
  markdown: {
    headings: true, bold: true, italic: true, highlight: true, inlineCode: true, codeBlocks: true,
    lists: true, quotes: true, callouts: true, tables: true, images: true, links: true, bareUrls: true,
  },
  toolCalls: { collapseWhenDone: true, showArgs: true },
  canvas: { autoOpen: true },
  tools: {
    read_skill: { label: "Skill Guide", icon: "FileText" },
    bind_mcp_tools: { label: "Tool Access", icon: "Wrench" },
    tool_catalog: { label: "Available Tools", icon: "Wrench" },
    execution_plan: { label: "Execution Plan", icon: "Wrench" },
    inspect_file: { label: "File Check", icon: "FileText" },
    docker_session_exec: { label: "Workspace Command", icon: "Terminal" },
    docker_stage_files: { label: "Workspace Files", icon: "FileText" },
    docker_export_file: { label: "Workspace Export", icon: "Package" },
    docker_destroy_session: { label: "Clear Workspace", icon: "Eraser" },
    docker_run_test: { label: "Workspace Check", icon: "CheckCircle2" },
    read_pdf: { label: "PDF Reader", icon: "FileText" },
    create_pdf: { label: "PDF Creator", icon: "FileText" },
    create_file: { label: "File Creator", icon: "FileText" },
    create_zip: { label: "ZIP Creator", icon: "FileText" },
    create_html_artifact: { label: "HTML Artifact", icon: "FileText" },
    save_text_file: { label: "Text File", icon: "FileText" },
    web_search: { label: "Web Search", icon: "Globe" },
    read_file: { label: "File Reader", icon: "FileText" },
    run_code: { label: "Code Runner", icon: "Terminal" },
    query_database: { label: "Database Query", icon: "Database" },
    calculator: { label: "Calculator", icon: "Calculator" },
    generate_image: { label: "Image Generation", icon: "ImageIcon" },
    search_images: { label: "Image Search", icon: "ImageIcon" },
    play_music: { label: "Music Player", icon: "Music2" },
    pause_music: { label: "Playback Control", icon: "Music2" },
    stop_music: { label: "Playback Control", icon: "Music2" },
  },
  toolFallback: { label: "Tool Activity", icon: "Wrench" },
  linkIcons: [
    { match: "github\\.com", icon: "Code2" },
    { match: "youtu(\\.be|be\\.com)", icon: "Video" },
    { match: "\\.pdf(\\?|$)", icon: "FileText" },
    { match: "^mailto:", icon: "Mail" },
  ],
  linkDefaultIcon: "Link2",
  callouts: {
    NOTE: { label: "Note", icon: "Info", tone: "info" },
    TIP: { label: "Tip", icon: "Lightbulb", tone: "tip" },
    WARNING: { label: "Warning", icon: "AlertTriangle", tone: "warn" },
    DANGER: { label: "Danger", icon: "ShieldAlert", tone: "danger" },
  },
  fences: [
    { match: "^(canvas|preview|html-preview)\\b", kind: "html" },
    { match: "^artifact\\b", kind: "code" },
    { match: "^doc\\b", kind: "markdown" },
  ],
};
