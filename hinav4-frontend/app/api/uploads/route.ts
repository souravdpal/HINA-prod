import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { randomUUID } from "node:crypto";

const outputDirectory = path.resolve(process.cwd(), "../python/outputs");
const MAX_PDF_BYTES = 2_000_000;

export async function POST(request: Request) {
  const form = await request.formData().catch(() => null);
  const file = form?.get("file");
  if (!(file instanceof File) || !file.name.toLowerCase().endsWith(".pdf")) {
    return Response.json({ error: "Choose a PDF file." }, { status: 400 });
  }
  if (file.size < 1 || file.size > MAX_PDF_BYTES) {
    return Response.json({ error: "PDF files must be smaller than 2 MB." }, { status: 413 });
  }
  const base = path.basename(file.name, path.extname(file.name))
    .normalize("NFKD").replace(/[^a-zA-Z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 72) || "uploaded-pdf";
  const filename = `${base}-${randomUUID().slice(0, 8)}.pdf`;
  const bytes = Buffer.from(await file.arrayBuffer());
  if (bytes.subarray(0, 5).toString("ascii") !== "%PDF-") {
    return Response.json({ error: "The selected file does not look like a PDF." }, { status: 400 });
  }
  await mkdir(outputDirectory, { recursive: true });
  await writeFile(path.join(outputDirectory, filename), bytes, { flag: "wx" });
  return Response.json({ filename });
}
