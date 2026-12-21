export type Protocol = { name: string; when: string; do: string; enabled: boolean };

export type Settings = {
  engine: string; chain_provider: string; chain_model: string;
  name: string; personality: string; humour: number; sass: number; energy: number; language: string; about_you: string;
  protocols: Protocol[]; guardrails: string[];
  web_search: boolean; search_country: string;
  model: string; voice: string; speed: number; reply_length: string;
  listen_beep: boolean; mic_boost: number;
  keep_history: boolean; keep_days: number; memory: boolean; notebook: boolean;
  mcp: Record<string, { on: boolean; tools_off: string[] }>;
  vault: { on: boolean; path: string; folders: string[] };
  daily_limit_usd: number; chat_minutes: number; idle_seconds: number;
};

export type SettingsState = {
  settings: Settings;
  models: Record<string, string>;
  voices: string[];
  reply_lengths: string[];
  spent_today: number;
  has_key: boolean;
  notebook: string | null;
  engines: Record<string, string>;
  providers: Record<string, { label: string; key: string | null; has_key: boolean; models: string[] }>; // where the notebook is, or null when there is no vault here
};

/** Whether the form differs from what is saved. Numbers left empty count as a change. */
export function changed(now: Settings, saved: Settings): boolean {
  return JSON.stringify(now, (_, v) => (typeof v === "number" && Number.isNaN(v) ? "empty" : v)) !== JSON.stringify(saved);
}

export type SourcesStatus = {
  file: string | null;
  problem: string;
  servers: Record<string, { state: string; error: string; kind: string; tools: { name: string; description: string }[] }>;
};
