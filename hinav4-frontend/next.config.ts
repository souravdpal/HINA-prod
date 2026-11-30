import type { NextConfig } from "next";

const chatOriginHost = process.env.NEXT_PUBLIC_CHAT_WS_URL
  ? new URL(process.env.NEXT_PUBLIC_CHAT_WS_URL).hostname
  : undefined;

const nextConfig: NextConfig = {
  turbopack: {
    root: process.cwd(),
  },
  allowedDevOrigins: [
    "192.168.1.104",
    "mowing-resistant-pamphlet.ngrok-free.dev",
    ...(chatOriginHost ? [chatOriginHost] : []),
  ],
  devIndicators: false,
  experimental: {
    agentFeedback: true,
    useTypeScriptCli: false,
  },
  cacheComponents: true,
  partialPrefetching: true,
  async headers() {
    return [
      {
        source: "/api/:path*", // Apply to all API routes
        headers: [
          { key: "Access-Control-Allow-Origin", value: "https://mowing-resistant-pamphlet.ngrok-free.dev" },
          { key: "Access-Control-Allow-Methods", value: "GET, POST, PUT, DELETE, OPTIONS" },
          { key: "Access-Control-Allow-Headers", value: "Content-Type, Authorization" },
        ],
      },
    ];
  },
};

export default nextConfig;
