"use client";
import { Fragment } from "react";
import type { Inline } from "../lib/markdown";
import { LinkChip } from "./LinkChip";
import { MathView } from "./MathView";

export function InlineView({ nodes }: { nodes: Inline[] }) {
  return (
    <>
      {nodes.map((n, i) => {
        switch (n.t) {
          case "text": return <Fragment key={i}>{n.v}</Fragment>;
          case "bold": return <strong key={i}><InlineView nodes={n.c} /></strong>;
          case "italic": return <em key={i}><InlineView nodes={n.c} /></em>;
          case "mark": return <mark key={i}><InlineView nodes={n.c} /></mark>;
          case "code": return <code key={i} className="inline-code">{n.v}</code>;
          case "math": return <MathView key={i} source={n.v} />;
          case "link": return <LinkChip key={i} href={n.href} />;
          case "img":
            return (
              <span key={i} className="image-frame image-inline">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img className="rt-img" src={n.src} alt={n.alt} loading="lazy" />
              </span>
            );
        }
      })}
    </>
  );
}
