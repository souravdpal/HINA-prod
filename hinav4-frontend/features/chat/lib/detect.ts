import type { ModelConfig } from "../model.config";

export function matchFence(info: string, config: ModelConfig) {
  for (const r of config.fences) {
    try { if (new RegExp(r.match, "i").test(info)) return r; } catch { /* bad regex in config */ }
  }
  return undefined;
}

/** "artifact:My title" or "artifact My title" -> "My title" */
export function fenceTitle(info: string): string {
  const m = info.match(/^[^:\s]+[:\s]+(.+)$/);
  return m ? m[1].trim() : "Untitled";
}

export function pickLinkIcon(url: string, config: ModelConfig): string {
  for (const r of config.linkIcons) {
    try { if (new RegExp(r.match, "i").test(url)) return r.icon; } catch { /* ignore */ }
  }
  return config.linkDefaultIcon;
}

export function prettyUrl(url: string): string {
  try {
    const u = new URL(url);
    const path = u.pathname === "/" ? "" : u.pathname;
    return (u.hostname.replace(/^www\./, "") + path).replace(/\/$/, "");
  } catch { return url; }
}
