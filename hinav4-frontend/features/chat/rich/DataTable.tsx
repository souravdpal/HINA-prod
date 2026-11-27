"use client";
import { Table2 } from "lucide-react";
import type { Inline } from "../lib/markdown";
import { InlineView } from "./InlineView";

export function DataTable({ title, head, rows }: { title?: string; head: Inline[][]; rows: Inline[][][] }) {
  return (
    <figure className="table-wrap">
      {title && <figcaption className="table-title"><Table2 size={14} aria-hidden />{title}</figcaption>}
      <div className="table-scroll">
        <table>
          <thead><tr>{head.map((h, i) => <th key={i}><InlineView nodes={h} /></th>)}</tr></thead>
          <tbody>
            {rows.map((r, ri) => (
              <tr key={ri}>{r.map((c, ci) => <td key={ci}><InlineView nodes={c} /></td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}
