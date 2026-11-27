import { readFile, realpath } from "node:fs/promises";
import { resolve } from "node:path";
import { NextResponse } from "next/server";

const outputDirectory = resolve(process.cwd(), "../python/outputs");
const safeFilename = /^[a-z0-9][a-z0-9_-]{0,100}\.txt$/i;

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
    const content = await readFile(filePath, "utf-8");
    return new Response(content, {
      headers: {
        "Content-Type": "text/plain; charset=utf-8",
        "Content-Disposition": `attachment; filename="${filename}"`,
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch {
    return NextResponse.json({ error: "File not found." }, { status: 404 });
  }
}
