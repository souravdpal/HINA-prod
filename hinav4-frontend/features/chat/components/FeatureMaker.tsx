"use client";
import { useEffect, useState } from "react";
import { RotateCcw, Play, X } from "lucide-react";
import { useModelConfig } from "../config-context";
import type { ModelConfig } from "../model.config";
import { parseFrame } from "../lib/socket";
import { sampleFrames } from "../sample-stream";
import type { ServerEvent } from "../protocol";

const groups = [
  { title: "Events to render", section: "features" },
  { title: "Detect inside text", section: "markdown" },
  { title: "Tool cards", section: "toolCalls" },
  { title: "Canvas", section: "canvas" },
] as const;

const nice = (k: string) => { const s = k.replace(/([A-Z])/g, " $1").toLowerCase(); return s[0].toUpperCase() + s.slice(1); };

export function FeatureMaker({ open, onClose, simulate }: { open: boolean; onClose: () => void; simulate: (f: ServerEvent[]) => void }) {
  const { config, patch, replace, reset } = useModelConfig();
  const [raw, setRaw] = useState("");
  const [err, setErr] = useState("");
  const [frames, setFrames] = useState(() => JSON.stringify(sampleFrames, null, 2));

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => setRaw(JSON.stringify(config, null, 2)));
    return () => window.cancelAnimationFrame(frame);
  }, [config]);
  if (!open) return null;

  const apply = () => {
    try { replace(JSON.parse(raw) as ModelConfig); setErr(""); } catch (e) { setErr(e instanceof Error ? e.message : "Invalid JSON"); }
  };
  const run = () => { const ev = parseFrame(frames, true, config.protocol.doneKey); if (ev.length) simulate(ev); };

  return (
    <aside className="maker" aria-label="Model feature maker">
      <header>
        <strong>Model feature maker</strong>
        <span className="spacer" />
        <button type="button" onClick={reset} aria-label="Reset to defaults"><RotateCcw size={16} /></button>
        <button type="button" onClick={onClose} aria-label="Close"><X size={16} /></button>
      </header>

      <fieldset>
        <legend>Connection and end of turn</legend>
        <label className="field">Socket URL
          <input value={config.protocol.socketUrl} onChange={(e) => patch("protocol", "socketUrl", e.target.value)} />
        </label>
        <label className="field">Done key (must be true)
          <input value={config.protocol.doneKey} onChange={(e) => patch("protocol", "doneKey", e.target.value)} />
        </label>
        <label className="field">Stalled hint after (ms)
          <input type="number" min={1000} step={1000} value={config.protocol.stallMs} onChange={(e) => patch("protocol", "stallMs", Number(e.target.value) || 30000)} />
        </label>
        <label className="check">
          <input type="checkbox" checked={config.protocol.plainTextFallback} onChange={(e) => patch("protocol", "plainTextFallback", e.target.checked)} />
          Show non-JSON frames as text
        </label>
      </fieldset>

      {groups.map((g) => (
        <fieldset key={g.section}>
          <legend>{g.title}</legend>
          {Object.entries(config[g.section]).map(([k, v]) => (
            <label className="check" key={k}>
              <input type="checkbox" checked={Boolean(v)} onChange={(e) => patch(g.section, k, e.target.checked)} />
              {nice(k)}
            </label>
          ))}
        </fieldset>
      ))}

      <fieldset>
        <legend>Full config JSON (tools, icons, link rules, callouts, fences)</legend>
        <textarea className="json" value={raw} onChange={(e) => setRaw(e.target.value)} spellCheck={false} rows={14} />
        {err && <p className="err">{err}</p>}
        <button type="button" className="btn" onClick={apply}>Apply JSON</button>
      </fieldset>

      <fieldset>
        <legend>Playground: replay frames without a server</legend>
        <textarea className="json" value={frames} onChange={(e) => setFrames(e.target.value)} spellCheck={false} rows={10} />
        <button type="button" className="btn" onClick={run}><Play size={14} /> Run frames</button>
      </fieldset>
    </aside>
  );
}
