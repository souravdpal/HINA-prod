import { readdir, readFile, realpath, stat, unlink } from "node:fs/promises";
import { extname, resolve } from "node:path";
import { NextResponse } from "next/server";

const OUTPUT_DIR = resolve(process.cwd(), "../python/outputs");
const UPLOAD_DIR = resolve(process.cwd(), "../python/uploads");
const WORKSPACE_DIR = resolve(process.env.HINA_WORKSPACE_ROOT || resolve(process.cwd(), "../python/data/workspaces"), "default");
const SAFE_NAME = /^[a-z0-9][a-z0-9._ -]{0,119}$/i;

export interface CloudFileItem {
  name: string;
  area: "outputs" | "uploads" | "workspace";
  ext: string;
  category: "artifact" | "document" | "code" | "media" | "archive" | "other";
  sizeBytes: number;
  modifiedAt: string;
  downloadUrl: string;
  previewable: boolean;
}

function classifyExt(ext: string): CloudFileItem["category"] {
  if ([".html", ".htm", ".svg"].includes(ext)) return "artifact";
  if ([".md", ".txt", ".pdf", ".docx", ".csv", ".xlsx", ".pptx"].includes(ext)) return "document";
  if ([".py", ".js", ".jsx", ".ts", ".tsx", ".css", ".json", ".sql", ".sh", ".yaml", ".yml", ".xml"].includes(ext)) return "code";
  if ([".png", ".jpg", ".jpeg", ".webp", ".gif"].includes(ext)) return "media";
  if ([".zip"].includes(ext)) return "archive";
  return "other";
}

function isPreviewable(ext: string): boolean {
  return [
    ".html", ".htm", ".md", ".txt", ".json", ".csv", ".py", ".js", ".jsx", ".ts", ".tsx",
    ".css", ".sql", ".sh", ".yaml", ".yml", ".xml", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf",
  ].includes(ext);
}

async function scanDir(dir: string, area: "outputs" | "uploads" | "workspace"): Promise<CloudFileItem[]> {
  try {
    const entries = await readdir(dir, { withFileTypes: true });
    const items: CloudFileItem[] = [];
    for (const entry of entries) {
      if (!entry.isFile() || entry.name.startsWith(".") || !SAFE_NAME.test(entry.name)) continue;
      const fullPath = resolve(dir, entry.name);
      const info = await stat(fullPath);
      const ext = extname(entry.name).toLowerCase();
      items.push({
        name: entry.name,
        area,
        ext: ext.replace(/^\./, "") || "file",
        category: classifyExt(ext),
        sizeBytes: info.size,
        modifiedAt: info.mtime.toISOString(),
        downloadUrl: `/api/outputs/${encodeURIComponent(entry.name)}${area === "workspace" ? "?area=workspace" : ""}`,
        previewable: isPreviewable(ext),
      });
    }
    return items;
  } catch {
    return [];
  }
}

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const previewName = searchParams.get("preview");
  if (previewName) {
    if (!SAFE_NAME.test(previewName)) {
      return NextResponse.json({ error: "Invalid filename." }, { status: 400 });
    }
    for (const dir of [OUTPUT_DIR, UPLOAD_DIR, WORKSPACE_DIR]) {
      try {
        const root = await realpath(/* turbopackIgnore: true */ dir);
        const filePath = await realpath(resolve(root, previewName));
        if (!filePath.startsWith(`${root}/`)) continue;
        const text = await readFile(filePath, "utf-8");
        return NextResponse.json({ name: previewName, content: text.slice(0, 200_000) });
      } catch {
        continue;
      }
    }
    return NextResponse.json({ error: "File not found." }, { status: 404 });
  }

  const [outputs, uploads, workspace] = await Promise.all([
    scanDir(OUTPUT_DIR, "outputs"),
    scanDir(UPLOAD_DIR, "uploads"),
    scanDir(WORKSPACE_DIR, "workspace"),
  ]);
  const files = [...outputs, ...uploads, ...workspace].sort(
    (a, b) => new Date(b.modifiedAt).getTime() - new Date(a.modifiedAt).getTime(),
  );
  return NextResponse.json({ files });
}

export async function DELETE(request: Request) {
  const { searchParams } = new URL(request.url);
  const name = searchParams.get("name") || "";
  const requestedArea = searchParams.get("area");
  const area = requestedArea === "uploads" || requestedArea === "workspace" ? requestedArea : "outputs";
  if (!SAFE_NAME.test(name)) {
    return NextResponse.json({ error: "Invalid filename." }, { status: 400 });
  }
  const baseDir = area === "uploads" ? UPLOAD_DIR : area === "workspace" ? WORKSPACE_DIR : OUTPUT_DIR;
  try {
    const root = await realpath(baseDir);
    const filePath = await realpath(resolve(root, name));
    if (!filePath.startsWith(`${root}/`)) {
      return NextResponse.json({ error: "Forbidden." }, { status: 403 });
    }
    await unlink(filePath);
    return NextResponse.json({ ok: true });
  } catch {
    return NextResponse.json({ error: "File not found." }, { status: 404 });
  }
}
