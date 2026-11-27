import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { NextResponse } from "next/server";

interface McpServerConfig {
  enabled?: boolean;
  ui?: {
    label?: string;
    description?: string;
    directMode?: string;
    hint?: string;
  };
}

const directServerModes: Record<string, string> = {
  "web-research": "search",
  music: "music",
  "image-search": "images",
};

export async function GET() {
  const configPath = resolve(process.cwd(), "../python/mcp_helper/mcp_servers.json");
  const rawConfig = JSON.parse(await readFile(configPath, "utf-8")) as {
    mcpServers?: Record<string, McpServerConfig>;
  };

  const servers = Object.entries(rawConfig.mcpServers ?? {}).map(([name, config]) => {
    const expectedMode = directServerModes[name];
    const enabled = config.enabled !== false;
    return {
      name,
      label: config.ui?.label ?? name,
      description: config.ui?.description ?? "MCP server",
      hint: config.ui?.hint ?? "",
      enabled,
      direct: enabled && expectedMode !== undefined && config.ui?.directMode === expectedMode,
    };
  });

  return NextResponse.json({ servers }, { headers: { "Cache-Control": "no-store" } });
}
