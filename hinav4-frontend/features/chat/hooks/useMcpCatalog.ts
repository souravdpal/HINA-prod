"use client";

import { useEffect, useState } from "react";

export interface McpServerOption {
  name: string;
  label: string;
  description: string;
  hint: string;
  enabled: boolean;
  direct: boolean;
  tools: string[];
}

interface McpServerCatalog {
  servers?: McpServerOption[];
}

export function useMcpCatalog() {
  const [servers, setServers] = useState<McpServerOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    fetch("/api/mcp-servers")
      .then(async (response) => {
        if (!response.ok) throw new Error(`Could not load tool servers (${response.status}).`);
        return await response.json() as McpServerCatalog;
      })
      .then((catalog) => {
        if (active) setServers(Array.isArray(catalog?.servers) ? catalog.servers : []);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Could not load tool servers.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  return { servers, loading, error };
}
