import type { ServerEvent } from "../protocol";

type Obj = Record<string, unknown>;
const str = (v: unknown) => (typeof v === "string" && v.trim() !== "" ? v : undefined);
const obj = (v: unknown): Obj | undefined => (typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Obj) : undefined);
const list = (v: unknown): Obj[] => (Array.isArray(v) ? v.filter((x): x is Obj => obj(x) !== undefined) : []);

/** One "everything" frame -> the typed events the UI already understands. Empty fields are ignored. */
export function expandUnified(f: Obj, doneKey: string): ServerEvent[] {
  const out: ServerEvent[] = [];

  const status = str(f.status);
  if (status) out.push({ type: "status", label: status, icon: str(f.icon) });

  const tool = obj(f.tool);
  const name = str(tool?.name);
  const id = str(tool?.id) ?? name;
  if (tool && id) {
    const state = str(tool.state) ?? "running";
    if (state === "running") {
      out.push({ type: "tool_call", callId: id, name: name ?? "tool", args: obj(tool.args) });
    } else {
      out.push({
        type: "tool_result", callId: id, ok: state !== "error",
        name: name ?? "tool",
        summary: str(tool.summary), output: tool.output ?? undefined,
      });
    }
  }

  if (typeof f.text === "string" && f.text !== "") out.push({ type: "text", delta: f.text });

  const table = obj(f.table);
  if (table && Array.isArray(table.columns) && table.columns.length) {
    out.push({
      type: "table", title: str(table.title), columns: table.columns.map(String),
      rows: (Array.isArray(table.rows) ? table.rows : []).filter(Array.isArray) as Array<Array<string | number | null>>,
    });
  }

  for (const im of list(f.images)) {
    const url = str(im.url);
    if (url) out.push({ type: "image", url, alt: str(im.alt), caption: str(im.caption) });
  }

  const links = list(f.links)
    .filter((l) => {
      const url = str(l.url);
      return Boolean(url && !url.startsWith("/api/outputs/"));
    })
    .map((l) => ({ url: String(l.url), title: str(l.title), description: str(l.description) }));
  if (links.length) out.push({ type: "links", items: links });

  const art = obj(f.artifact);
  if (art && typeof art.content === "string" && art.content !== "") {
    const kind = str(art.kind);
    out.push({
      type: "artifact", artifactId: str(art.id) ?? "artifact", title: str(art.title) ?? "Untitled",
      kind: kind === "html" || kind === "markdown" ? kind : "code", language: str(art.language), content: art.content,
    });
  }

  const error = str(f.error);
  if (error) out.push({ type: "error", message: error });

  // done goes on the LAST event only, so the rest of this frame is still drawn into the same message
  if (f[doneKey] === true) {
    if (out.length === 0) out.push({ type: "done" });
    out[out.length - 1] = { ...out[out.length - 1], [doneKey]: true } as ServerEvent;
  }
  return out;
}