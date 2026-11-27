import type { ServerEvent } from "./protocol";

const svg = encodeURIComponent(
  `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="260"><rect width="640" height="260" fill="#1b232d"/>` +
  `<path d="M20 210 L120 150 L220 170 L330 90 L440 120 L560 50" stroke="#f0b84a" stroke-width="4" fill="none"/>` +
  `<text x="20" y="40" fill="#8793a3" font-family="sans-serif" font-size="16">Sample chart image</text></svg>`,
);

const page = `<!doctype html><html><body style="font-family:system-ui;background:#101820;color:#fff;display:grid;place-items:center;height:100vh;margin:0">
<button onclick="this.textContent='Clicked at '+new Date().toLocaleTimeString()" style="font-size:18px;padding:12px 20px;border-radius:10px;border:0">Live canvas button</button></body></html>`;

/** Used by the playground in the Feature Maker. Every kind of frame, ending with done:true. */
export const sampleFrames: ServerEvent[] = [
  { type: "status", label: "Understanding the request" },
  { type: "tool_call", callId: "c1", name: "web_search", args: { query: "latest sales numbers" } },
  { type: "tool_result", callId: "c1", ok: true, summary: "3 sources", output: { hits: 3 } },
  { type: "text", delta: "Here is what I found. **Revenue grew**, and ==this is the key number== to watch.\n\n" },
  { type: "text", delta: "* First point from a star list\n* Second point with `inline code`\n\n> [!TIP] Callouts are detected from `> [!TIP]` blocks.\n\n" },
  { type: "text", delta: "| Region | Revenue |\n|---|---|\n| North | $1.2M |\n| South | $0.9M |\n\n" },
  { type: "text", delta: "Read more on [GitHub](https://github.com/vercel/next.js) or https://nextjs.org/docs\n\n" },
  { type: "tool_call", callId: "c2", name: "run_code", args: { language: "python" } },
  { type: "tool_result", callId: "c2", ok: true, summary: "exit 0", output: "done in 0.2s" },
  { type: "image", url: `data:image/svg+xml;utf8,${svg}`, alt: "Sample chart", caption: "Image event" },
  { type: "links", items: [{ url: "https://nextjs.org/docs", title: "Next.js docs", description: "Routing and rendering" }, { url: "https://github.com/vercel/next.js", title: "Next.js on GitHub" }] },
  { type: "artifact", artifactId: "demo", title: "Canvas demo", kind: "html", content: page },
  { type: "text", delta: "All done." },
  { type: "done", done: true },
];
