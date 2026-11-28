"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { defaultConfig, normalizeSocketUrl, type ModelConfig } from "./model.config";

const KEY = "chat.modelConfig.v1";
type Section = "protocol" | "features" | "markdown" | "toolCalls" | "canvas";
const DEEP: string[] = ["protocol", "features", "markdown", "toolCalls", "canvas"];

function merge(saved: Partial<ModelConfig>): ModelConfig {
  const base = defaultConfig as unknown as Record<string, unknown>;
  const out: Record<string, unknown> = { ...base };
  for (const [k, v] of Object.entries(saved)) {
    if (v === undefined) continue;
    out[k] = DEEP.includes(k) ? { ...(base[k] as object), ...(v as object) } : v;
  }
  const protocol = out.protocol as ModelConfig["protocol"];
  if (protocol && typeof protocol.socketUrl === "string") {
    out.protocol = { ...protocol, socketUrl: normalizeSocketUrl(protocol.socketUrl) };
  }
  if (saved.name === "Assistant") out.name = defaultConfig.name;
  return out as unknown as ModelConfig;
}

interface Ctx {
  config: ModelConfig;
  patch: (section: Section, key: string, value: unknown) => void;
  replace: (c: ModelConfig) => void;
  reset: () => void;
}
const C = createContext<Ctx | null>(null);

export function ConfigProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<ModelConfig>(defaultConfig);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      try {
        const raw = localStorage.getItem(KEY);
        if (raw) setConfig(merge(JSON.parse(raw)));
      } catch { /* ignore */ }
    }, 0);
    return () => window.clearTimeout(timer);
  }, []);

  const save = (c: ModelConfig) => { try { localStorage.setItem(KEY, JSON.stringify(c)); } catch { /* ignore */ } };

  const replace = useCallback((c: ModelConfig) => { const m = merge(c); setConfig(m); save(m); }, []);
  const patch = useCallback((section: Section, key: string, value: unknown) => {
    setConfig((prev) => {
      const next = { ...prev, [section]: { ...(prev[section] as object), [key]: value } } as ModelConfig;
      save(next);
      return next;
    });
  }, []);
  const reset = useCallback(() => { setConfig(defaultConfig); try { localStorage.removeItem(KEY); } catch { /* ignore */ } }, []);

  const value = useMemo(() => ({ config, patch, replace, reset }), [config, patch, replace, reset]);
  return <C.Provider value={value}>{children}</C.Provider>;
}

export function useModelConfig() {
  const v = useContext(C);
  if (!v) throw new Error("useModelConfig must be used inside <ConfigProvider>");
  return v;
}
