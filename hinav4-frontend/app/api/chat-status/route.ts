import { connection, NextResponse } from "next/server";

export async function GET() {
  await connection();
  const socketUrl = process.env.NEXT_PUBLIC_CHAT_WS_URL ?? "ws://127.0.0.1:8787";
  try {
    const gatewayUrl = new URL(socketUrl);
    if (process.env.HINA_GATEWAY_HOST) gatewayUrl.hostname = process.env.HINA_GATEWAY_HOST;
    if (process.env.HINA_GATEWAY_PORT) gatewayUrl.port = process.env.HINA_GATEWAY_PORT;
    const isLoopback = ["localhost", "127.0.0.1", "::1", "[::1]"].includes(gatewayUrl.hostname);
    gatewayUrl.protocol = !isLoopback && gatewayUrl.protocol === "wss:" ? "https:" : "http:";
    gatewayUrl.pathname = "/health";
    gatewayUrl.search = "";
    gatewayUrl.hash = "";

    const response = await fetch(gatewayUrl, {
      cache: "no-store",
      signal: AbortSignal.timeout(1200),
    });
    if (!response.ok) throw new Error(`Gateway health check returned ${response.status}.`);

    const health = await response.json() as { agents?: unknown };
    const agentCount = typeof health.agents === "number" && Number.isFinite(health.agents)
      ? Math.max(0, Math.floor(health.agents))
      : null;
    return NextResponse.json({ agentCount }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ agentCount: null }, { headers: { "Cache-Control": "no-store" } });
  }
}