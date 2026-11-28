import fs from "node:fs";
import path from "node:path";
import { NextResponse } from "next/server";

interface ServerConfig {
  enabled?: boolean;
  ui?: {
    label?: string;
    description?: string;
    hint?: string;
    directMode?: string;
    tools?: string[];
  };
}

function resolveConfigPath(): string | undefined {
  const cwd = process.cwd();
  const candidates = [
    process.env.HINA_MCP_CONFIG,
    path.resolve(cwd, "python/mcp_helper/mcp_servers.json"),
    path.resolve(cwd, "../python/mcp_helper/mcp_servers.json"),
    path.resolve(cwd, "mcp_servers.json"),
  ].filter((candidate): candidate is string => Boolean(candidate));
  return candidates.find((candidate) => fs.existsSync(candidate));
}

export async function GET() {
  try {
    const configPath = resolveConfigPath();
    if (!configPath) throw new Error("MCP server configuration was not found.");

    const parsed: unknown = JSON.parse(fs.readFileSync(configPath, "utf8"));
    const root = typeof parsed === "object" && parsed !== null
      ? parsed as { mcpServers?: Record<string, ServerConfig> }
      : {};
    const servers = Object.entries(root.mcpServers ?? {}).map(([name, config]) => ({
      name,
      label: config.ui?.label ?? name,
      description: config.ui?.description ?? "",
      hint: config.ui?.hint ?? "",
      enabled: config.enabled !== false,
      direct: Boolean(config.ui?.directMode),
      tools: Array.isArray(config.ui?.tools) ? config.ui.tools.filter((tool): tool is string => typeof tool === "string") : [],
    }));

    return NextResponse.json({ servers });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not load MCP servers.";
    return NextResponse.json({ servers: [], error: message }, { status: 500 });
  }
}
