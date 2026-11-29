import { readFile, realpath } from "node:fs/promises";
import { resolve } from "node:path";
import { NextResponse } from "next/server";

const outputDirectory = resolve(process.cwd(), "../python/outputs");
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
    const root = await realpath(outputDirectory);
    const filePath = await realpath(resolve(root, filename));
    if (!filePath.startsWith(`${root}/`)) {
      return NextResponse.json({ error: "File not found." }, { status: 404 });
    }
    const content = await readFile(filePath);
    const extension = filename.slice(filename.lastIndexOf(".")).toLowerCase();
    const contentType = contentTypes[extension] ?? "application/octet-stream";
    const inlineImage = new URL(_request.url).searchParams.get("inline") === "1" && contentType.startsWith("image/");
    return new Response(content, {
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
