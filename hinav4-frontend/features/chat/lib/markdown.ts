import type { ModelConfig } from "../model.config";

type Flags = ModelConfig["markdown"];

export type Inline =
  | { t: "text"; v: string }
  | { t: "bold" | "italic" | "mark"; c: Inline[] }
  | { t: "code"; v: string }
  | { t: "link"; href: string; label: string }
  | { t: "img"; src: string; alt: string }
  | { t: "math"; v: string };

export type Block =
  | { t: "p"; c: Inline[] }
  | { t: "h"; level: number; c: Inline[] }
  | { t: "list"; ordered: boolean; items: Inline[][] }
  | { t: "quote"; c: Inline[] }
  | { t: "callout"; kind: string; c: Inline[] }
  | { t: "code"; info: string; lang: string; v: string; open: boolean }
  | { t: "table"; head: Inline[][]; rows: Inline[][][] }
  | { t: "img"; src: string; alt: string }
  | { t: "math"; v: string }
  | { t: "hr" };

export const safeUrl = (u: string) => /^(https?:|mailto:|data:image\/|\/)/i.test(u);

/* ---------- inline ---------- */
interface Rule { re: RegExp; make: (m: RegExpExecArray) => Inline }

function rules(f: Flags): Rule[] {
  const r: Rule[] = [];
  r.push({
    re: /\\\((.+?)\\\)|\$(?!\$)([^$\n]+)\$/,
    make: (m) => ({ t: "math", v: m[1] ?? m[2] }),
  });
  if (f.images) r.push({ re: /!\[([^\]]*)\]\(([^)\s]+)\)/, make: (m) => safeUrl(m[2]) ? { t: "img", alt: m[1], src: m[2] } : { t: "text", v: m[0] } });
  if (f.links) r.push({ re: /\[([^\]]+)\]\(([^)\s]+)\)/, make: (m) => safeUrl(m[2]) ? { t: "link", label: m[1], href: m[2] } : { t: "text", v: m[0] } });
  if (f.bold) r.push({ re: /\*\*(.+?)\*\*/, make: (m) => ({ t: "bold", c: parseInline(m[1], f) }) });
  if (f.highlight) r.push({ re: /==(.+?)==/, make: (m) => ({ t: "mark", c: parseInline(m[1], f) }) });
  if (f.inlineCode) r.push({ re: /`([^`]+)`/, make: (m) => ({ t: "code", v: m[1] }) });
  if (f.italic) r.push({ re: /\*([^*\s][^*]*?)\*/, make: (m) => ({ t: "italic", c: parseInline(m[1], f) }) });
  if (f.bareUrls) r.push({ re: /https?:\/\/[^\s)<]+[^\s).,;:!?<]/, make: (m) => ({ t: "link", href: m[0], label: m[0] }) });
  return r;
}

export function parseInline(src: string, f: Flags): Inline[] {
  const rs = rules(f);
  const out: Inline[] = [];
  let rest = src;
  while (rest) {
    let best: { i: number; len: number; node: Inline } | null = null;
    for (const r of rs) {
      const m = r.re.exec(rest);
      if (m && (best === null || m.index < best.i)) best = { i: m.index, len: m[0].length, node: r.make(m) };
    }
    if (!best) { out.push({ t: "text", v: rest }); break; }
    if (best.i > 0) out.push({ t: "text", v: rest.slice(0, best.i) });
    out.push(best.node);
    rest = rest.slice(best.i + best.len);
  }
  return out;
}

/* ---------- blocks ---------- */
const FENCE = /^\s*```+\s*(.*)$/;
const HEAD = /^(#{1,6})\s+(.*)$/;
const LIST = /^\s*([-*+]|\d+\.)\s+(.*)$/;
const SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
const CALLOUT = /^>\s*\[!(\w+)\]\s*(.*)$/;
const IMG_ONLY = /^\s*!\[([^\]]*)\]\(([^)\s]+)\)\s*$/;

const cells = (line: string) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((s) => s.trim());
const isTableStart = (l: string[], i: number) => l[i].includes("|") && (l[i + 1] ?? "").includes("|") && SEP.test(l[i + 1] ?? "");

export function parseBlocks(src: string, f: Flags): Block[] {
  const lines = src.replace(/\r\n/g, "\n").split("\n");
  const out: Block[] = [];
  const inl = (s: string) => parseInline(s, f);

  const startsBlock = (i: number) => {
    const l = lines[i];
    return (f.codeBlocks && FENCE.test(l)) || /^\s*\$\$/.test(l) || (f.headings && HEAD.test(l)) || (f.lists && LIST.test(l)) ||
      ((f.quotes || f.callouts) && /^>/.test(l)) || (f.tables && isTableStart(lines, i)) || /^\s*(-{3,}|\*{3,})\s*$/.test(l);
  };

  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }

    let m: RegExpMatchArray | null;
    if ((m = line.trim().match(/^\$\$(.*)$/))) {
      const body = [m[1].replace(/\$\$$/, "")];
      let closed = line.trim().endsWith("$$") && line.trim() !== "$$";
      i++;
      while (!closed && i < lines.length) {
        const closeAt = lines[i].indexOf("$$");
        if (closeAt >= 0) {
          body.push(lines[i].slice(0, closeAt));
          closed = true;
          i++;
          break;
        }
        body.push(lines[i]);
        i++;
      }
      out.push({ t: "math", v: body.join("\n").trim() });
      continue;
    }
    if (f.codeBlocks && (m = line.match(FENCE))) {
      const info = m[1].trim();
      const body: string[] = [];
      i++;
      let closed = false;
      while (i < lines.length) {
        if (/^\s*```+\s*$/.test(lines[i])) { closed = true; i++; break; }
        body.push(lines[i]); i++;
      }
      out.push({ t: "code", info, lang: info.split(/[\s:]/)[0], v: body.join("\n"), open: !closed });
      continue;
    }
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) { out.push({ t: "hr" }); i++; continue; }
    if (f.headings && (m = line.match(HEAD))) { out.push({ t: "h", level: m[1].length, c: inl(m[2]) }); i++; continue; }
    if (f.tables && isTableStart(lines, i)) {
      const head = cells(line).map(inl);
      i += 2;
      const rows: Inline[][][] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) { rows.push(cells(lines[i]).map(inl)); i++; }
      out.push({ t: "table", head, rows });
      continue;
    }
    if (f.callouts && (m = line.match(CALLOUT))) {
      const body = [m[2]];
      i++;
      while (i < lines.length && /^>/.test(lines[i])) { body.push(lines[i].replace(/^>\s?/, "")); i++; }
      out.push({ t: "callout", kind: m[1].toUpperCase(), c: inl(body.join("\n").trim()) });
      continue;
    }
    if (f.quotes && /^>/.test(line)) {
      const body: string[] = [];
      while (i < lines.length && /^>/.test(lines[i])) { body.push(lines[i].replace(/^>\s?/, "")); i++; }
      out.push({ t: "quote", c: inl(body.join("\n")) });
      continue;
    }
    if (f.lists && (m = line.match(LIST))) {
      const ordered = /\d/.test(m[1]);
      const items: Inline[][] = [];
      while (i < lines.length && (m = lines[i].match(LIST))) { items.push(inl(m[2])); i++; }
      out.push({ t: "list", ordered, items });
      continue;
    }
    if (f.images && (m = line.match(IMG_ONLY)) && safeUrl(m[2])) { out.push({ t: "img", alt: m[1], src: m[2] }); i++; continue; }

    const para: string[] = [line];
    i++;
    while (i < lines.length && lines[i].trim() && !startsBlock(i)) { para.push(lines[i]); i++; }
    out.push({ t: "p", c: inl(para.join("\n")) });
  }
  return out;
}
