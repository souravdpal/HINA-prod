import { readFile, realpath } from "node:fs/promises";
import { resolve } from "node:path";
import { NextResponse } from "next/server";

const outputDirectory = resolve(process.cwd(), "../python/outputs");
const workspaceDirectory = resolve(
  process.env.HINA_WORKSPACE_ROOT || resolve(process.cwd(), "../python/data/workspaces"),
  "default",
);
const safeFilename = /^[a-z0-9][a-z0-9._ -]{0,119}$/i;
const contentTypes: Record<string, string> = {
  ".txt": "text/plain; charset=utf-8", ".md": "text/markdown; charset=utf-8",
  ".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8",
  ".json": "application/json; charset=utf-8", ".csv": "text/csv; charset=utf-8",
  ".pdf": "application/pdf", ".zip": "application/zip",
  ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
};

export async function GET(
  _request: Request,
  { params }: { params: Promise<{ filename: string }> },
) {
  const { filename } = await params;
  if (!safeFilename.test(filename)) {
    return NextResponse.json({ error: "File not found." }, { status: 404 });
  }

  try {
    const area = new URL(_request.url).searchParams.get("area");
    // Workspace commands commonly write generated artifacts into /workspace/outputs.
    // Accept those artifacts from the same download endpoint, including legacy links
    // that do not include `?area=workspace`.
    const workspaceOutputs = resolve(workspaceDirectory, "outputs");
    const roots = area === "workspace"
      ? [workspaceOutputs, workspaceDirectory, outputDirectory]
      : [outputDirectory, workspaceOutputs, workspaceDirectory];
    let content: Buffer | undefined;
    for (const directory of roots) {
      try {
        const root = await realpath(directory);
        const filePath = await realpath(resolve(root, filename));
        if (!filePath.startsWith(`${root}/`)) continue;
        content = await readFile(filePath);
        break;
      } catch {
        continue;
      }
    }
    if (!content) return NextResponse.json({ error: "File not found." }, { status: 404 });
    const extension = filename.slice(filename.lastIndexOf(".")).toLowerCase();
    const contentType = contentTypes[extension] ?? "application/octet-stream";
    const inlineImage = new URL(_request.url).searchParams.get("inline") === "1" && contentType.startsWith("image/");
    return new Response(new Uint8Array(content), {
      headers: {
        "Content-Type": contentType,
        "Content-Disposition": `${inlineImage ? "inline" : "attachment"}; filename="${filename}"`,
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch {
    return NextResponse.json({ error: "File not found." }, { status: 404 });
  }
}
