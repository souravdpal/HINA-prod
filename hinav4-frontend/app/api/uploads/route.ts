import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { randomUUID } from "node:crypto";

const outputDirectory = path.resolve(process.cwd(), "../python/outputs");
const MAX_UPLOAD_BYTES = 10_000_000;
const BLOCKED_IMAGE_EXTS = new Set([".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".ico", ".avif", ".tiff"]);
const ALLOWED_EXTS = new Set([
  ".pdf", ".md", ".txt", ".csv", ".json", ".py", ".js", ".jsx", ".ts", ".tsx",
  ".html", ".htm", ".css", ".sh", ".bash", ".zsh", ".go", ".rs", ".c", ".cpp",
  ".h", ".hpp", ".java", ".sql", ".yaml", ".yml", ".xml", ".toml", ".ini",
  ".docx", ".xlsx", ".pptx", ".zip", ".log",
]);

export async function POST(request: Request) {
  const form = await request.formData().catch(() => null);
  const file = form?.get("file");
  if (!(file instanceof File)) {
    return Response.json({ error: "Choose a file to upload." }, { status: 400 });
  }
  const ext = path.extname(file.name).toLowerCase();
  if (BLOCKED_IMAGE_EXTS.has(ext) || file.type.startsWith("image/")) {
    return Response.json({ error: "Image uploads are not enabled here." }, { status: 400 });
  }
  if (!ALLOWED_EXTS.has(ext)) {
    return Response.json({ error: `Unsupported file type: ${ext || "unknown"}` }, { status: 400 });
  }
  if (file.size < 1 || file.size > MAX_UPLOAD_BYTES) {
    return Response.json({ error: "Files must be between 1 byte and 10 MB." }, { status: 413 });
  }

  const base = path.basename(file.name, ext)
    .normalize("NFKD").replace(/[^a-zA-Z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 72) || "uploaded-file";
  const filename = `${base}-${randomUUID().slice(0, 8)}${ext}`;
  const bytes = Buffer.from(await file.arrayBuffer());

  if (ext === ".pdf" && bytes.subarray(0, 5).toString("ascii") !== "%PDF-") {
    return Response.json({ error: "The selected file does not look like a valid PDF." }, { status: 400 });
  }
  if ([".zip", ".docx", ".xlsx", ".pptx"].includes(ext) && bytes.subarray(0, 2).toString("ascii") !== "PK") {
    return Response.json({ error: `The selected ${ext} file does not have a valid archive header.` }, { status: 400 });
  }

  await mkdir(outputDirectory, { recursive: true });
  await writeFile(path.join(outputDirectory, filename), bytes, { flag: "wx" });
  return Response.json({ filename });
}