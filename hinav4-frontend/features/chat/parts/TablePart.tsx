"use client";
import { useModelConfig } from "../config-context";
import { parseInline } from "../lib/markdown";
import { DataTable } from "../rich/DataTable";
import type { PartProps } from "./types";

export function TablePart({ part }: PartProps<"table">) {
  const { config } = useModelConfig();
  const cell = (v: string | number | null) => parseInline(String(v ?? ""), config.markdown);
  return <div className="part"><DataTable title={part.title} head={part.columns.map(cell)} rows={part.rows.map((r) => r.map(cell))} /></div>;
}
