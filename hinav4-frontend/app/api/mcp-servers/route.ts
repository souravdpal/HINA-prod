import { execFile } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { promisify } from "node:util";
import { NextResponse } from "next/server";

const execFileAsync = promisify(execFile);

function resolveYtListerPath(): string | null {
  const cwd = process.cwd();
  const candidates = [
    process.env.HINA_YT_LISTER_PATH,
    path.resolve(cwd, "python/subhelper/yt_lister.py"),
    path.resolve(cwd, "python/yt_lister.py"),
    path.resolve(cwd, "../python/subhelper/yt_lister.py"),
    path.resolve(cwd, "../python/yt_lister.py"),
    path.resolve(cwd, "subhelper/yt_lister.py"),
    path.resolve(cwd, "yt_lister.py"),
  ].filter((p): p is string => Boolean(p));

  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      return candidate;
    }
  }
  return null;
}

function resolvePythonBin(scriptPath: string): string {
  if (process.env.HINA_PYTHON_BIN) return process.env.HINA_PYTHON_BIN;
  const scriptDir = path.dirname(scriptPath);
  const venvCandidates = [
    path.resolve(scriptDir, ".venv/bin/python"),
    path.resolve(scriptDir, "../.venv/bin/python"),
    path.resolve(scriptDir, "../../.venv/bin/python"),
    path.resolve(scriptDir, "venv/bin/python"),
    path.resolve(scriptDir, "../venv/bin/python"),
    path.resolve(scriptDir, "../../venv/bin/python"),
    path.resolve(process.cwd(), ".venv/bin/python"),
    path.resolve(process.cwd(), "../.venv/bin/python"),
  ];
  for (const bin of venvCandidates) {
    if (fs.existsSync(bin)) return bin;
  }
  return "python3";
}

async function runYtLister(args: string[]) {
  const scriptPath = resolveYtListerPath();
  if (!scriptPath) {
    return NextResponse.json(
      { tracks: [], hasMore: false, error: "yt_lister.py was not found. Set HINA_YT_LISTER_PATH in .env." },
      { status: 500 },
    );
  }

  const pythonBin = resolvePythonBin(scriptPath);
  try {
    const { stdout } = await execFileAsync(pythonBin, [scriptPath, ...args], {
      cwd: path.dirname(scriptPath),
      timeout: 15000,
      maxBuffer: 2 * 1024 * 1024,
    });
    const parsed = JSON.parse(stdout || "{}");
    return NextResponse.json(parsed);
  } catch (error) {
    const err = error as Error & { stderr?: string };
    const stderrLine = typeof err.stderr === "string"
      ? err.stderr.trim().split("\n").slice(-2).join(" | ")
      : "";
    const message = stderrLine || err.message || "Failed to run yt_lister.py";
    return NextResponse.json(
      { tracks: [], hasMore: false, error: message.slice(0, 220) },
      { status: 500 },
    );
  }
}

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const mode = searchParams.get("mode") === "recommendations" ? "recommendations" : "search";
  const query = searchParams.get("q") ?? searchParams.get("query") ?? "";
  const offset = String(Math.max(0, Number(searchParams.get("offset") ?? 0) || 0));
  const limit = String(Math.max(1, Math.min(30, Number(searchParams.get("limit") ?? 15) || 15)));
  const currentTitle = searchParams.get("currentTitle") ?? "";
  const currentArtist = searchParams.get("currentArtist") ?? "";

  if (mode === "recommendations") {
    return runYtLister([
      "recommendations",
      "--offset", offset,
      "--limit", limit,
      "--current-title", currentTitle,
      "--current-artist", currentArtist,
    ]);
  }
  return runYtLister(["search", "--query", query, "--offset", offset, "--limit", limit]);
}

export async function POST(request: Request) {
  const body = (await request.json().catch(() => ({}))) as Record<string, unknown>;
  const mode = body.mode === "recommendations" ? "recommendations" : "search";
  const query = typeof body.query === "string" ? body.query : "";
  const offset = String(Math.max(0, Number(body.offset ?? 0) || 0));
  const limit = String(Math.max(1, Math.min(30, Number(body.limit ?? 15) || 15)));
  const currentTitle = typeof body.currentTitle === "string" ? body.currentTitle : "";
  const currentArtist = typeof body.currentArtist === "string" ? body.currentArtist : "";

  if (mode === "recommendations") {
    return runYtLister([
      "recommendations",
      "--offset", offset,
      "--limit", limit,
      "--current-title", currentTitle,
      "--current-artist", currentArtist,
    ]);
  }
  return runYtLister(["search", "--query", query, "--offset", offset, "--limit", limit]);
}