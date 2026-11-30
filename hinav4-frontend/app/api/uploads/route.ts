import { mkdir, readFile, realpath, writeFile } from "node:fs/promises";
import path from "node:path";
import { createHash } from "node:crypto";

const workspaceDirectory = path.resolve(
  process.env.HINA_WORKSPACE_ROOT || path.resolve(process.cwd(), "../python/data/workspaces"),
  "default",
);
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
  const bytes = Buffer.from(await file.arrayBuffer());
  const digest = createHash("sha256").update(bytes).digest("hex").slice(0, 12);
  const filename = `${base}-${digest}${ext}`;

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

  await mkdir(workspaceDirectory, { recursive: true, mode: 0o700 });
  const [resolvedRoot, resolvedWorkspace] = await Promise.all([
    realpath(path.dirname(workspaceDirectory)),
    realpath(workspaceDirectory),
  ]);
  if (path.dirname(resolvedWorkspace) !== resolvedRoot) {
    return Response.json({ error: "Hina's workspace path is not a safe directory." }, { status: 500 });
  }
  const destination = path.join(resolvedWorkspace, filename);
  try {
    await writeFile(destination, bytes, { flag: "wx", mode: 0o600 });
  } catch (error) {
    if (!(error instanceof Error) || !("code" in error) || error.code !== "EEXIST") throw error;
    // A stable name means a repeated upload of the same file reuses the
    // already staged content instead of creating another workplace copy.
    const existing = await readFile(destination).catch(() => null);
    if (!existing?.equals(bytes)) {
      return Response.json({ error: "A file with the same content name already exists but differs." }, { status: 409 });
    }
  }
  return Response.json({ filename });
}
