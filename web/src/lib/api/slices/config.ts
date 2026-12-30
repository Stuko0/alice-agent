// Dashboard API slice: config (derived from lib/api.ts).
import { SESSION_HEADER, fetchJSON, getSessionToken } from "../client";
import type { EnvVarInfo } from "../types";

export const configSlice = {

  getConfig: () => fetchJSON<Record<string, unknown>>("/api/config"),


  getDefaults: () => fetchJSON<Record<string, unknown>>("/api/config/defaults"),


  getSchema: () => fetchJSON<{ fields: Record<string, unknown>; category_order: string[] }>("/api/config/schema"),


  saveConfig: (config: Record<string, unknown>) =>
    fetchJSON<{ ok: boolean }>("/api/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ config }),
    }),


  getConfigRaw: () => fetchJSON<{ yaml: string; path?: string }>("/api/config/raw"),


  saveConfigRaw: (yaml_text: string) =>
    fetchJSON<{ ok: boolean }>("/api/config/raw", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ yaml_text }),
    }),


  getEnvVars: () => fetchJSON<Record<string, EnvVarInfo>>("/api/env"),


  setEnvVar: (key: string, value: string) =>
    fetchJSON<{ ok: boolean }>("/api/env", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key, value }),
    }),


  deleteEnvVar: (key: string) =>
    fetchJSON<{ ok: boolean }>("/api/env", {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key }),
    }),


  revealEnvVar: async (key: string) => {
    const token = await getSessionToken();
    return fetchJSON<{ key: string; value: string }>("/api/env/reveal", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        [SESSION_HEADER]: token,
      },
      body: JSON.stringify({ key }),
    });
  },
};
