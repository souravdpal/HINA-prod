import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { randomUUID } from "node:crypto";

const outputDirectory = path.resolve(process.cwd(), "../python/outputs");
const MAX_UPLOAD_BYTES = 10_000_000;
const IMAGE_EXTS = new Set([".png", ".jpg", ".jpeg", ".webp"]);
const ALLOWED_EXTS = new Set([
  ".pdf", ".md", ".txt", ".csv", ".json", ".py", ".js", ".jsx", ".ts", ".tsx",
  ".html", ".htm", ".css", ".sh", ".bash", ".zsh", ".go", ".rs", ".c", ".cpp",
  ".h", ".hpp", ".java", ".sql", ".yaml", ".yml", ".xml", ".toml", ".ini", ".png", ".jpg", ".jpeg", ".webp",
  ".docx", ".xlsx", ".pptx", ".zip", ".log",
]);

export async function POST(request: Request) {
  const form = await request.formData().catch(() => null);
  const file = form?.get("file");
  if (!(file instanceof File)) {
    return Response.json({ error: "Choose a file to upload." }, { status: 400 });
  }
  const ext = path.extname(file.name).toLowerCase();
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

  if (IMAGE_EXTS.has(ext)) {
    const validImage = ext === ".png"
      ? bytes.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]))
      : ext === ".webp"
        ? bytes.subarray(0, 4).toString("ascii") === "RIFF" && bytes.subarray(8, 12).toString("ascii") === "WEBP"
        : bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff;
    if (!validImage) return Response.json({ error: "The selected file does not match its image type." }, { status: 400 });
  } else if (file.type.startsWith("image/")) {
    return Response.json({ error: "Use PNG, JPEG, or WEBP images." }, { status: 400 });
  }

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
