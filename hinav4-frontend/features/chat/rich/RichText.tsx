"use client";
import { useMemo } from "react";
import { useModelConfig } from "../config-context";
import { getIcon } from "../icons";
import { fenceTitle, matchFence } from "../lib/detect";
import { parseBlocks, type Block } from "../lib/markdown";
import { ArtifactCard } from "./ArtifactCard";
import { CodeBlock } from "./CodeBlock";
import { DataTable } from "./DataTable";
import { InlineView } from "./InlineView";
import { MathView } from "./MathView";

/** Streamed text -> detected blocks -> components. What gets detected is controlled by config.markdown. */
export function RichText({ text, scope, streaming }: { text: string; scope: string; streaming?: boolean }) {
  const { config } = useModelConfig();
  const blocks = useMemo(() => parseBlocks(text, config.markdown), [text, config.markdown]);

  const render = (b: Block, i: number) => {
    switch (b.t) {
      case "p": return <p key={i}><InlineView nodes={b.c} /></p>;
      case "h": {
        const H = (`h${Math.min(b.level + 1, 6)}`) as "h2";
        return <H key={i}><InlineView nodes={b.c} /></H>;
      }
      case "hr": return <hr key={i} />;
      case "math": return <MathView key={i} source={b.v} display />;
      case "quote": return <blockquote key={i}><InlineView nodes={b.c} /></blockquote>;
      case "img":
        // eslint-disable-next-line @next/next/no-img-element
        return <figure key={i} className="figure"><img className="rt-img" src={b.src} alt={b.alt} loading="lazy" />{b.alt && <figcaption>{b.alt}</figcaption>}</figure>;
      case "list": {
        const L = b.ordered ? "ol" : "ul";
        return <L key={i}>{b.items.map((it, j) => <li key={j}><InlineView nodes={it} /></li>)}</L>;
      }
      case "table": return <DataTable key={i} head={b.head} rows={b.rows} />;
      case "callout": {
        const def = config.callouts[b.kind];
        const Icon = getIcon(def?.icon, "Info");
        return (
          <aside key={i} className="callout" data-tone={def?.tone ?? "info"}>
            <Icon size={16} aria-hidden />
            <div><strong>{def?.label ?? b.kind}</strong><p><InlineView nodes={b.c} /></p></div>
          </aside>
        );
      }
      case "code": {
        const rule = matchFence(b.info, config);
        if (rule && config.features.artifacts) {
          return (
            <ArtifactCard key={i} writing={b.open && streaming} live={b.open && streaming}
              doc={{ id: `${scope}:${i}`, title: fenceTitle(b.info), kind: rule.kind, content: b.v }} />
          );
        }
        return <CodeBlock key={i} lang={b.lang} code={b.v} />;
      }
    }
  };

  return <div className="rt">{blocks.map(render)}</div>;
}
