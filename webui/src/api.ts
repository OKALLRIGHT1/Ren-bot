export interface AuthStatus {
  ok: boolean;
  authenticated: boolean;
  is_local: boolean;
  requires_login: boolean;
  remote_enabled: boolean;
  listen_host: string;
  listen_port: number;
}

export interface TimelineCellModel {
  model_key: string;
  ok: number;
  fail: number;
  last_error?: string;
}

export interface TimelineCell {
  hour: number;
  slot: number;
  time_label: string;
  ok: number;
  fail: number;
  total: number;
  status: "empty" | "ok" | "warn" | "fail" | "future";
  models?: TimelineCellModel[];
}

export interface ModelRow {
  model_key: string;
  calls: number;
  ok_calls: number;
  fail_calls: number;
  success_rate: number;
  prompt_tokens: number;
  cached_tokens: number;
  uncached_prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cache_hit_rate: number;
  avg_duration_ms: number;
  estimated_cost: number;
  estimated_cache_savings: number;
  currency: string;
}

export interface CallerRow {
  caller: string;
  task_type: string;
  description: string;
  calls: number;
  ok_calls: number;
  prompt_tokens: number;
  cached_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cache_hit_rate: number;
  token_share: number;
  avg_duration_ms: number;
}

export interface ModelHealthRow {
  model_key: string;
  model_name: string;
  provider: string;
  configured: boolean;
  status: "healthy" | "degraded" | "error" | "cooldown";
  cooldown_remaining_sec: number;
  calls: number;
  ok_calls: number;
  fail_calls: number;
  success_rate: number;
  avg_duration_ms: number;
}

export interface FailureRow {
  id: number;
  ts: number;
  day: string;
  model_key: string;
  transport: string;
  task_type: string;
  caller: string;
  duration_ms: number;
  error: string;
}

export interface MonitorOverview {
  ok: boolean;
  generated_at: string;
  system: {
    name: string;
    uptime_sec: number;
    db_path: string;
    remote_enabled: boolean;
    configured_model_count: number;
  };
  health: Array<{ id: string; label: string; state: string; summary: string }>;
  kpi: {
    calls: number;
    ok_calls: number;
    fail_calls: number;
    success_rate: number;
    prompt_tokens: number;
    cached_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    cache_hit_rate: number;
    avg_duration_ms: number;
    rpm_30m: number;
    tpm_30m: number;
    calls_30m: number;
    tokens_30m: number;
    zero_token_calls: number;
    cost_by_currency: Record<string, number>;
    savings_by_currency: Record<string, number>;
  };
  traffic_series: Array<{ label: string; calls: number; tokens: number; cached: number }>;
  health_timeline: {
    day: string;
    ok_total: number;
    fail_total: number;
    success_rate: number;
    cells: TimelineCell[];
  };
  token_breakdown: {
    total: number;
    uncached_input: number;
    reasoning: number;
    cached: number;
    output: number;
    ratios: {
      uncached_input: number;
      reasoning: number;
      cached: number;
      output: number;
    };
  };
  by_model: ModelRow[];
  by_caller: CallerRow[];
  by_day: Array<{
    day: string;
    calls: number;
    prompt_tokens: number;
    cached_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    cache_hit_rate: number;
    cost_by_currency: Record<string, number>;
  }>;
  model_health: ModelHealthRow[];
  recent_failures: FailureRow[];
  companion: {
    dnd_mode: boolean;
    active_character?: {
      id: string;
      name: string;
      user_address: string;
    };
    core_memory_preview?: string;
    plugin_stats?: {
      total: number;
      enabled: number;
    };
    heartbeat: {
      enabled: boolean;
      desktop_enabled: boolean;
      qq_fallback_enabled: boolean;
      qq_owner_id?: string;
      away_minutes: number;
      interval_minutes: number;
      daily_cap: number;
      min_cooldown_minutes?: number;
      proactive_count_today: number;
      quiet_hours_enabled: boolean;
      quiet_start_hour: number;
      quiet_end_hour: number;
      sleep_time_consolidation_enabled: boolean;
    };
    mind: {
      valence?: number;
      arousal?: number;
      energy?: number;
      closeness?: number;
      emotion?: string;
      inner_note?: string;
    };
    open_loops: Array<{ id: string; topic: string; emotion_tone: string; notified_count: number }>;
  };
  filters: {
    configured_models: string[];
    seen_models: string[];
    seen_task_types: string[];
  };
}

export interface RecentEventRow {
  id: number;
  ts: number;
  day: string;
  model_key: string;
  model_name: string;
  transport: string;
  mode: string;
  task_type: string;
  caller: string;
  success: number;
  duration_ms: number;
  prompt_tokens: number;
  cached_tokens: number;
  reasoning_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  error: string;
}

export interface PricingRow {
  model_key: string;
  input_per_1m: number;
  cached_input_per_1m: number;
  output_per_1m: number;
  currency: string;
  configured?: boolean;
}

export interface RemoteAccessConfig {
  ok: boolean;
  remote_enabled: boolean;
  custom_token_set: boolean;
  token: string;
  token_preview: string;
  listen_host: string;
  listen_port: number;
  local_url: string;
}

export interface PluginItem {
  trigger: string;
  name: string;
  type: string;
  description: string;
  enabled: boolean;
  version: string;
  author: string;
  aliases: string[];
  access_summary: string;
}

export interface PluginConfigField {
  name: string;
  label?: string;
  type?: string;
  description?: string;
  default?: unknown;
  secret?: boolean;
  has_value?: boolean;
  readonly?: boolean;
  options?: string[];
}

export interface PluginConfigData {
  trigger: string;
  config: Record<string, unknown>;
  schema: { trigger?: string; fields: PluginConfigField[] };
  form?: Record<string, unknown>;
}

export interface PluginMarketItem {
  id: string;
  name: string;
  trigger: string;
  version: string;
  installed_version?: string;
  type: string;
  summary: string;
  path: string;
  group: string;
  group_label: string;
  status: "absent" | "update" | "installed" | "builtin";
}

export interface ProviderCatalogItem {
  id: string;
  name?: string;
  base_url?: string;
  has_api_key?: boolean;
  notes?: string;
}

export interface ModelCatalogItem {
  id: string;
  model: string;
  provider?: string;
  base_url?: string;
  api_style?: string;
  api_mode?: string;
  api_key_env?: string;
  purposes?: string[];
  has_api_key?: boolean;
  endpoint_path?: string;
  edit_endpoint_path?: string;
  embedding_dimension?: number | null;
  embedding_api_url?: string;
  embedding_endpoint_path?: string;
  embedding_provider?: string;
  embedding_timeout?: number | null;
  notes?: string;
}

export interface ModelsCatalogData {
  providers: ProviderCatalogItem[];
  models: ModelCatalogItem[];
  router: Record<string, string[]>;
  purpose_options?: Array<{ id: string; label: string }>;
  route_tasks: Array<{
    id: string;
    label: string;
    description: string;
    purposes: string[];
    allow_untagged?: boolean;
  }>;
}

export interface ModelProbeResult {
  ok: boolean;
  latency_ms: number;
  status: number;
  message: string;
}

export interface DiaryItem {
  id: string;
  title: string;
  summary: string;
  status: string;
  tags: string[];
  updated_at: string;
  created_at: string;
}

export interface CharacterItem {
  id: string;
  name: string;
  description: string;
  current_costume: string;
  costume_count: number;
  is_active: boolean;
  user_address: string;
  aliases: string[];
}

export interface ExternalServiceItem {
  id: string;
  label: string;
  running: boolean;
  tcp_ok: boolean;
  http_ok: boolean;
  probe_detail: string;
  autostart_enabled: boolean;
  autostop_enabled: boolean;
  host: string;
  port: number;
  live_host: string;
  live_port: number;
  started_by_us: boolean;
  pid: number | null;
  message: string;
}

export class UnauthorizedError extends Error {
  constructor() {
    super("unauthorized");
  }
}

async function reqJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (res.status === 401) {
    throw new UnauthorizedError();
  }
  const data = await res.json();
  return data as T;
}

export const api = {
  authStatus: () => reqJson<AuthStatus>("/gui/auth/status"),
  localBootstrap: () =>
    reqJson<{ ok: boolean; authenticated?: boolean; error?: string }>("/gui/auth/local-bootstrap", {
      method: "POST",
    }),
  login: async (token: string) => {
    const res = await fetch("/gui/auth/login", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    });
    return (await res.json()) as { ok: boolean; message?: string; error?: string };
  },
  logout: () => reqJson<{ ok: boolean }>("/gui/auth/logout", { method: "POST" }),
  overview: (params: { days: string; model: string; task_type: string }) => {
    const q = new URLSearchParams();
    if (params.days) q.set("days", params.days);
    if (params.model) q.set("model", params.model);
    if (params.task_type) q.set("task_type", params.task_type);
    return reqJson<MonitorOverview>(`/gui/monitor/overview?${q.toString()}`);
  },
  recent: (params: { days: string; model: string; task_type: string; limit?: number }) => {
    const q = new URLSearchParams();
    if (params.days) q.set("days", params.days);
    if (params.model) q.set("model", params.model);
    if (params.task_type) q.set("task_type", params.task_type);
    q.set("limit", String(params.limit || 150));
    return reqJson<{ ok: boolean; items: RecentEventRow[] }>(`/gui/monitor/recent?${q.toString()}`);
  },
  getPricing: () => reqJson<{ ok: boolean; items: PricingRow[] }>("/gui/monitor/pricing"),
  savePricing: (items: PricingRow[]) =>
    reqJson<{ ok: boolean; saved: number }>("/gui/monitor/pricing", {
      method: "POST",
      body: JSON.stringify({ items }),
    }),
  clearUsage: () => reqJson<{ ok: boolean; removed: number }>("/gui/monitor/clear", { method: "POST" }),
  remoteControl: (action: string, payload: Record<string, unknown> = {}) =>
    reqJson<{ ok: boolean; message?: string; error?: string }>("/gui/monitor/control", {
      method: "POST",
      body: JSON.stringify({ action, payload }),
    }),
  getRemoteConfig: () => reqJson<RemoteAccessConfig>("/gui/monitor/remote-config"),
  saveRemoteConfig: (payload: Record<string, unknown>) =>
    reqJson<RemoteAccessConfig>("/gui/monitor/remote-config", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listLogs: () => reqJson<{ ok: boolean; files?: Array<{ name: string; size?: number }> }>("/gui/logs"),
  tailLog: (file: string, lines = 120) =>
    reqJson<{ ok: boolean; content?: string; lines?: string[] }>(
      `/gui/logs/tail?file=${encodeURIComponent(file)}&lines=${lines}`
    ),
  // Plugins & Plugin Market
  listPlugins: () =>
    reqJson<{ ok: boolean; data?: { plugins: PluginItem[]; count?: number }; error?: string }>("/gui/plugins"),
  togglePlugin: (trigger: string, enabled: boolean) =>
    reqJson<{ ok: boolean; error?: string; data?: { plugins: PluginItem[] } }>("/gui/plugins/toggle", {
      method: "POST",
      body: JSON.stringify({ trigger, enabled }),
    }),
  reloadPlugin: (trigger: string) =>
    reqJson<{ ok: boolean; error?: string; data?: { plugins: PluginItem[] } }>("/gui/plugins/reload", {
      method: "POST",
      body: JSON.stringify({ trigger }),
    }),
  getPluginConfig: (trigger: string) =>
    reqJson<{ ok: boolean; data?: PluginConfigData; error?: string }>(
      `/gui/plugins/config?trigger=${encodeURIComponent(trigger)}`
    ),
  savePluginSettings: (trigger: string, settings: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: PluginConfigData; error?: string }>("/gui/plugins/config", {
      method: "POST",
      body: JSON.stringify({ trigger, settings }),
    }),
  savePluginConfig: (trigger: string, config: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: PluginConfigData; error?: string }>("/gui/plugins/config", {
      method: "POST",
      body: JSON.stringify({ trigger, config }),
    }),
  getPluginMarketCatalog: (refresh = false) =>
    reqJson<{
      ok: boolean;
      error?: string;
      data?: { items: PluginMarketItem[]; count: number; from_cache: boolean; warning?: string };
    }>(`/gui/plugin-market/catalog?refresh=${refresh ? "1" : "0"}`),
  installMarketPlugin: (id: string) =>
    reqJson<{ ok: boolean; message?: string; error?: string; data?: { items: PluginMarketItem[] } }>(
      "/gui/plugin-market/install",
      {
        method: "POST",
        body: JSON.stringify({ id }),
      }
    ),
  uninstallMarketPlugin: (id: string) =>
    reqJson<{ ok: boolean; message?: string; error?: string; data?: { items: PluginMarketItem[] } }>(
      "/gui/plugin-market/uninstall",
      {
        method: "POST",
        body: JSON.stringify({ id }),
      }
    ),
  // Models & 5-slot Router
  getModelsCatalog: () => reqJson<{ ok: boolean; data?: ModelsCatalogData; error?: string }>("/gui/models"),
  saveModelRouter: (router: Record<string, string[]>) =>
    reqJson<{ ok: boolean; data?: ModelsCatalogData; error?: string }>("/gui/models/router", {
      method: "POST",
      body: JSON.stringify({ router }),
    }),
  upsertModel: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: ModelsCatalogData; error?: string }>("/gui/models/upsert", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteModel: (id: string) =>
    reqJson<{ ok: boolean; data?: ModelsCatalogData; error?: string }>("/gui/models/delete", {
      method: "POST",
      body: JSON.stringify({ id }),
    }),
  upsertProvider: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: ModelsCatalogData; error?: string }>("/gui/models/providers/upsert", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteProvider: (id: string) =>
    reqJson<{ ok: boolean; data?: ModelsCatalogData; error?: string }>("/gui/models/providers/delete", {
      method: "POST",
      body: JSON.stringify({ id }),
    }),
  probeModel: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: ModelProbeResult; error?: string }>("/gui/models/probe", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  // Diary
  listDiaries: (query = "", limit = 500) => {
    const q = new URLSearchParams();
    if (query.trim()) q.set("query", query.trim());
    q.set("limit", String(limit));
    return reqJson<{ ok: boolean; data?: { diaries: DiaryItem[]; count: number }; error?: string }>(
      `/gui/diary?${q.toString()}`
    );
  },
  getDiary: (id: string) =>
    reqJson<{ ok: boolean; data?: DiaryItem; error?: string }>(
      `/gui/diary/get?id=${encodeURIComponent(id)}`
    ),
  upsertDiary: (payload: { id?: string; title: string; summary: string; tags?: string[] }) =>
    reqJson<{ ok: boolean; data?: DiaryItem; error?: string }>("/gui/diary/upsert", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteDiary: (id: string) =>
    reqJson<{ ok: boolean; data?: { id: string }; error?: string }>("/gui/diary/delete", {
      method: "POST",
      body: JSON.stringify({ id }),
    }),
  exportDiaries: (payload: { query?: string; ids?: string[]; path?: string } = {}) =>
    reqJson<{ ok: boolean; data?: { path: string; count: number }; error?: string }>(
      "/gui/diary/export",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
  // Characters
  listCharacters: () =>
    reqJson<{ ok: boolean; data?: { active_id: string; characters: CharacterItem[] }; error?: string }>(
      "/gui/characters"
    ),
  activateCharacter: (id: string) =>
    reqJson<{ ok: boolean; error?: string }>("/gui/characters/activate", {
      method: "POST",
      body: JSON.stringify({ id }),
    }),
  // External Services
  listExternalServices: () =>
    reqJson<{ ok: boolean; data?: { ok: boolean; services: ExternalServiceItem[] }; error?: string }>(
      "/gui/external-services"
    ),
  ensureExternalService: (id: string) =>
    reqJson<{ ok: boolean; error?: string; data?: { message?: string } }>("/gui/external-services/ensure", {
      method: "POST",
      body: JSON.stringify({ id, force: true }),
    }),
  stopExternalService: (id: string) =>
    reqJson<{ ok: boolean; error?: string; data?: { message?: string } }>("/gui/external-services/stop", {
      method: "POST",
      body: JSON.stringify({ id, only_if_started_by_us: false }),
    }),
};

export function fmtCompact(n: number): string {
  const val = Number(n || 0);
  if (val >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`;
  if (val >= 10_000) return `${(val / 1_000).toFixed(1)}K`;
  if (val >= 1_000) return `${(val / 1_000).toFixed(2)}K`;
  return String(Math.round(val));
}

export function fmtCurrencyMap(map: Record<string, number> | undefined): string {
  if (!map || Object.keys(map).length === 0) return "¥0.00";
  const syms: Record<string, string> = { CNY: "¥", USD: "$", EUR: "€" };
  return Object.entries(map)
    .map(([cur, val]) => `${syms[cur] || `${cur} `}${Number(val || 0).toFixed(4)}`)
    .join(" + ");
}

export function fmtUptime(sec: number): string {
  const s = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m ${s % 60}s`;
}
