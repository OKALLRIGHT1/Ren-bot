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
  capabilities?: { gacha_hub?: boolean; hsr_gacha?: boolean };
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
      current_costume?: string;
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
      daily_scene?: string;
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

export type GachaGameId = "hsr" | "endfield" | "fgo";

export interface GachaGameInfo {
  id: GachaGameId;
  name: string;
  short_name: string;
  top_rarity_label: string;
  supports_local_sync: boolean;
  supports_url_sync: boolean;
  supports_file_import: boolean;
  local_sync_hint: string;
  url_placeholder: string;
  import_hint: string;
  account_count: number;
}

export interface GachaAccount {
  game?: GachaGameId;
  uid: string;
  nickname: string;
  region: string;
  lang: string;
  region_time_zone: number;
  owner_key: string;
  updated_at: string;
  total_pulls: number;
}

export interface GachaTopItem {
  id: string;
  name: string;
  count: number;
  time: string;
  is_standard: boolean;
  is_up: boolean | null;
  was_guaranteed: boolean | null;
  chip_text?: string;
  is_free?: boolean;
  interval_known?: boolean;
}

export interface GachaBanner {
  kind: string;
  id: string;
  version: string;
  name: string;
  has_up: boolean;
  target: string;
  total: number;
  free: number;
  last_time: string;
  events: GachaTopItem[];
}

export interface GachaPoolAnalysis {
  base_type?: string;
  gacha_type: string;
  name: string;
  short: string;
  has_up: boolean;
  hard_pity: number;
  soft_pity: number;
  total: number;
  pity: number;
  four_pity: number;
  four_count: number;
  five_count: number;
  up_count: number;
  avg_pulls: number | null;
  avg_up_pulls: number | null;
  win_rate: number | null;
  small_pity_wins: number;
  small_pity_attempts: number;
  is_guaranteed: boolean | null;
  is_box_section?: boolean;
  pity_known?: boolean;
  target_notes?: string[];
  five_stars: GachaTopItem[];
}

export interface GachaKpiCard {
  label: string;
  value: string;
  tone: string;
}

export interface GachaAccountAnalysis {
  game: GachaGameId;
  game_name: string;
  report_title: string;
  top_rarity_label: string;
  uid: string;
  masked_uid: string;
  nickname: string;
  region: string;
  updated_at: string;
  first_time: string;
  last_time: string;
  total_pulls: number;
  total_5: number;
  total_4: number;
  char_avg_pulls: number | null;
  char_avg_up_pulls: number | null;
  char_win_rate: number | null;
  lc_avg_pulls: number | null;
  combined_win_rate: number | null;
  luck_label: string;
  luck_tone: string;
  summary_line?: string;
  extra_summary_line?: string;
  kpis?: GachaKpiCard[];
  pools: GachaPoolAnalysis[];
  banners?: GachaBanner[];
}

export interface GachaHubOverviewData {
  game: GachaGameId;
  games: GachaGameInfo[];
  accounts: GachaAccount[];
  active_uid: string;
  analysis: GachaAccountAnalysis | null;
  device_supported?: boolean;
  device_remembered?: boolean;
}

export type GachaSyncStatus = "updated" | "unchanged" | "partial";

export interface GameQrStatus {
  sync_status?: GachaSyncStatus | "";
  sync_message?: string;
  game: "hsr" | "endfield";
  phase: string;
  message: string;
  error: string;
  has_qr: boolean;
  qr_data_url: string;
  remaining_seconds: number;
  imported_uid: string;
  imported_inserted: number;
  imported_total: number;
}

export interface FgoQrStatus {
  phase: string;
  message: string;
  error: string;
  server: "android" | "ios";
  server_name: string;
  has_qr: boolean;
  qr_data_url: string;
  remaining_seconds: number;
  protocol_configured: boolean;
  protocol_version: string;
  imported_uid: string;
  imported_inserted: number;
}

export interface FgoHelperStatus {
  phase: string;
  message: string;
  error: string;
  running: boolean;
  exe_found: boolean;
  exe_path: string;
  inbox_dir: string;
  release_url: string;
  remaining_seconds: number;
  imported_uid: string;
  imported_inserted: number;
  imported_file: string;
}

export interface GachaCaptureStatus {
  running: boolean;
  phase: string;
  message: string;
  error: string;
  target_game: "all" | GachaGameId;
  host: string;
  tailscale_host?: string;
  port: number;
  ca_url: string;
  ca_qr_data_url: string;
  tailscale_ca_url?: string;
  tailscale_ca_qr_data_url?: string;
  remaining_seconds: number;
  captured_game: string;
  captured_uid: string;
  captured_inserted: number;
  captured_summary: string;
  sync_status?: GachaSyncStatus | "";
  seen_hosts: string[];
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

export interface CharacterBadgeData {
  character_id: string;
  costume_name: string;
  source: "costume" | "character" | "none" | string;
  badge: {
    path?: string;
    scale?: number;
    offset_x?: number;
    offset_y?: number;
    updated_at?: number;
  } | null;
  image_data_url: string;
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

export interface InfoSourceProvider {
  id: string;
  name: string;
  base_url: string;
  token_param: string;
}

export interface InfoSourceEndpointSummary {
  id: string;
  name: string;
  method: string;
  path: string;
}

export interface InfoSourceEndpoint extends InfoSourceEndpointSummary {
  params: Record<string, unknown>;
  cache_ttl_sec: number;
  provider_id?: string;
  file?: string;
}

export interface InfoSourceCapability {
  id: string;
  available: boolean;
}

export interface InfoSourcesOverviewData {
  provider_id: string;
  providers: InfoSourceProvider[];
  provider: InfoSourceProvider;
  endpoints: InfoSourceEndpointSummary[];
  capabilities: InfoSourceCapability[];
  has_token: boolean;
  has_alapi_token: boolean;
  default_city: string;
  plugin_enabled: boolean;
}

export interface InfoSourceQueryResult {
  ok: boolean;
  provider: string;
  capability: string;
  cached?: boolean;
  summary: string;
  error: string;
  data: unknown;
  meta?: Record<string, unknown>;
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
  // Multi-Game Gacha Hub (HSR / Endfield / FGO)
  getGachaOverview: (game: GachaGameId = "hsr", uid = "") => {
    const q = new URLSearchParams();
    q.set("game", game);
    if (uid) q.set("uid", uid);
    return reqJson<{ ok: boolean; data?: GachaHubOverviewData; error?: string }>(
      `/gui/gacha/overview?${q.toString()}`
    );
  },
  syncGacha: (payload: { game: GachaGameId; mode: "local" | "url"; url?: string; full_sync?: boolean }) =>
    reqJson<{
      ok: boolean;
      sync?: { game?: GachaGameId; uid: string; inserted: number; total: number; fetched: number; status?: GachaSyncStatus; message?: string; failed_pools?: Record<string, string> };
      data?: GachaHubOverviewData;
      error?: string;
    }>("/gui/gacha/sync", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  importGacha: (payload: { game: GachaGameId | "auto"; data?: unknown; raw_text?: string }) =>
    reqJson<{
      ok: boolean;
      import?: { game?: GachaGameId; primary_uid: string; total_inserted: number };
      data?: GachaHubOverviewData;
      error?: string;
    }>("/gui/gacha/import", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  exportGacha: (game: GachaGameId, uid: string) =>
    reqJson<{ ok: boolean; game?: GachaGameId; uid?: string; data?: unknown; error?: string }>(
      `/gui/gacha/export?game=${encodeURIComponent(game)}&uid=${encodeURIComponent(uid)}`
    ),
  deleteGachaAccount: (game: GachaGameId, uid: string) =>
    reqJson<{ ok: boolean; data?: GachaHubOverviewData; error?: string }>("/gui/gacha/delete", {
      method: "POST",
      body: JSON.stringify({ game, uid }),
    }),
  getGameQrStatus: (game: "hsr" | "endfield") =>
    reqJson<{ ok: boolean; qr?: GameQrStatus; data?: GachaHubOverviewData | null; error?: string }>(
      `/gui/gacha/game-qr-status?game=${encodeURIComponent(game)}`
    ),
  forgetEndfieldDevice: (uid: string) =>
    reqJson<{ ok: boolean; data?: GachaHubOverviewData; error?: string }>("/gui/gacha/game-qr-cancel", {
      method: "POST", body: JSON.stringify({ game: "endfield", uid, scope: "device_authorization" }),
    }),
  startGameQr: (game: "hsr" | "endfield", full_sync = false,
    device?: { uid: string; use_saved: boolean; remember_device: boolean }) =>
    reqJson<{ ok: boolean; qr?: GameQrStatus; error?: string; code?: string }>(
      "/gui/gacha/game-qr-start",
      { method: "POST", body: JSON.stringify({ game, full_sync, ...device }) }
    ),
  cancelGameQr: (game: "hsr" | "endfield") =>
    reqJson<{ ok: boolean; qr?: GameQrStatus; error?: string }>("/gui/gacha/game-qr-cancel", {
      method: "POST",
      body: JSON.stringify({ game }),
    }),
  getFgoQrStatus: () =>
    reqJson<{ ok: boolean; qr?: FgoQrStatus; data?: GachaHubOverviewData | null; error?: string }>(
      "/gui/gacha/fgo-qr-status"
    ),
  startFgoQr: (server: "android" | "ios") =>
    reqJson<{ ok: boolean; qr?: FgoQrStatus; error?: string; code?: string }>(
      "/gui/gacha/fgo-qr-start",
      { method: "POST", body: JSON.stringify({ server }) }
    ),
  cancelFgoQr: () =>
    reqJson<{ ok: boolean; qr?: FgoQrStatus; error?: string }>("/gui/gacha/fgo-qr-cancel", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  saveFgoProtocol: (protocol: unknown) =>
    reqJson<{ ok: boolean; qr?: FgoQrStatus; error?: string }>("/gui/gacha/fgo-protocol-save", {
      method: "POST",
      body: JSON.stringify({ protocol }),
    }),
  getFgoHelperStatus: () =>
    reqJson<{ ok: boolean; helper?: FgoHelperStatus; data?: GachaHubOverviewData | null; error?: string }>(
      "/gui/gacha/fgo-helper-status"
    ),
  launchFgoHelper: () =>
    reqJson<{ ok: boolean; helper?: FgoHelperStatus; error?: string; code?: string }>(
      "/gui/gacha/fgo-helper-launch",
      { method: "POST", body: JSON.stringify({}) }
    ),
  stopFgoHelper: () =>
    reqJson<{ ok: boolean; helper?: FgoHelperStatus; error?: string }>("/gui/gacha/fgo-helper-stop", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  saveFgoHelperConfig: (exe_path: string) =>
    reqJson<{ ok: boolean; helper?: FgoHelperStatus; error?: string }>("/gui/gacha/fgo-helper-config", {
      method: "POST",
      body: JSON.stringify({ exe_path }),
    }),
  getGachaCaptureStatus: () =>
    reqJson<{ ok: boolean; capture?: GachaCaptureStatus; data?: GachaHubOverviewData | null; error?: string }>(
      "/gui/gacha/capture-status"
    ),
  startGachaCapture: (target_game: "all" | GachaGameId = "all", port = 8899) =>
    reqJson<{ ok: boolean; capture?: GachaCaptureStatus; error?: string }>("/gui/gacha/capture-start", {
      method: "POST",
      body: JSON.stringify({ target_game, port }),
    }),
  stopGachaCapture: () =>
    reqJson<{ ok: boolean; capture?: GachaCaptureStatus; error?: string }>("/gui/gacha/capture-stop", {
      method: "POST",
      body: JSON.stringify({}),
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
  getCurrentCharacterBadge: () =>
    reqJson<{ ok: boolean; data?: CharacterBadgeData; error?: string }>(
      "/gui/characters/badge/current"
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
  // Info Sources / Info Gateway
  getInfoSourcesOverview: (providerId = "") => {
    const q = providerId ? `?provider_id=${encodeURIComponent(providerId)}` : "";
    return reqJson<{ ok: boolean; data?: InfoSourcesOverviewData; error?: string }>(
      `/gui/info-sources/overview${q}`
    );
  },
  getInfoSourceEndpoint: (id: string, providerId = "") => {
    const q = new URLSearchParams({ id });
    if (providerId) q.set("provider_id", providerId);
    return reqJson<{ ok: boolean; data?: InfoSourceEndpoint; error?: string }>(
      `/gui/info-sources/endpoint?${q.toString()}`
    );
  },
  saveInfoSourceEndpoint: (payload: {
    provider_id: string;
    id: string;
    name: string;
    method: string;
    path: string;
    params: Record<string, unknown>;
    cache_ttl_sec: number;
  }) =>
    reqJson<{ ok: boolean; data?: InfoSourceEndpoint; error?: string }>("/gui/info-sources/endpoint", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  saveInfoSourceProvider: (payload: {
    id: string;
    name: string;
    base_url: string;
    token_param: string;
  }) =>
    reqJson<{ ok: boolean; data?: InfoSourceProvider; error?: string }>("/gui/info-sources/provider", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  buildInfoSourceDraft: (text: string) =>
    reqJson<{ ok: boolean; data?: InfoSourceEndpoint; error?: string }>("/gui/info-sources/draft", {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  updateInfoSourceToken: (provider_id: string, api_token: string | { action: "keep" | "clear" | "replace"; value?: string }) =>
    reqJson<{
      ok: boolean;
      data?: { provider_id: string; has_token: boolean; has_alapi_token: boolean; updated: boolean };
      error?: string;
    }>("/gui/info-sources/token", {
      method: "POST",
      body: JSON.stringify({ provider_id, api_token }),
    }),
  saveInfoSourceSettings: (default_city: string) =>
    reqJson<{ ok: boolean; data?: { default_city: string; plugin_enabled: boolean }; error?: string }>(
      "/gui/info-sources/settings",
      {
        method: "POST",
        body: JSON.stringify({ default_city }),
      }
    ),
  testInfoSourceEndpoint: (payload: {
    provider_id: string;
    id?: string;
    endpoint?: InfoSourceEndpoint;
    params?: Record<string, unknown>;
  }) =>
    reqJson<{ ok: boolean; data?: InfoSourceQueryResult; error?: string }>("/gui/info-sources/test", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  queryInfoSource: (payload: {
    capability: string;
    city?: string;
    day?: string;
    limit?: number;
    base?: string;
    target?: string;
    amount?: number;
    params?: Record<string, unknown>;
  }) =>
    reqJson<{ ok: boolean; data?: InfoSourceQueryResult; error?: string }>("/gui/info-sources/query", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Runtime status & companion controls
  getRuntimeStatus: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/runtime/status"),
  runCompanionAction: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; message?: string; data?: Record<string, unknown>; error?: string }>(
      "/gui/runtime/companion",
      { method: "POST", body: JSON.stringify(payload) }
    ),

  // TTS configuration & test
  getTtsConfig: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/tts/config"),
  saveTtsConfig: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>(
      "/gui/tts/config",
      { method: "POST", body: JSON.stringify(payload) }
    ),
  testTts: (text?: string, sourceId?: string) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>(
      "/gui/tts/test",
      {
        method: "POST",
        body: JSON.stringify({
          ...(text ? { text } : {}),
          ...(sourceId ? { source_id: sourceId } : {}),
        }),
      }
    ),

  // Memory Center
  listCoreMemory: (category = "", person = "", keyword = "") => {
    const q = new URLSearchParams();
    if (category && category !== "all") q.set("category", category);
    if (person) q.set("person", person);
    if (keyword) q.set("q", keyword);
    const qs = q.toString();
    return reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>(
      `/gui/memory/core${qs ? `?${qs}` : ""}`
    );
  },
  upsertCoreMemory: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/memory/core/upsert", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteCoreMemory: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; error?: string }>("/gui/memory/core/delete", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getMemoryVectorStatus: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/memory/vector/status"),
  rebuildMemoryVector: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/memory/vector/rebuild", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  getMemoryEmbedding: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/memory/embedding"),
  saveMemoryEmbedding: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/memory/embedding", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  testMemoryEmbedding: (payload: Record<string, unknown> = {}) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/memory/embedding/test", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listMemoryEpisodes: (limit = 50) =>
    reqJson<{ ok: boolean; data?: { episodes?: Array<Record<string, unknown>> }; error?: string }>(
      `/gui/memory/episodes?limit=${limit}`
    ),
  deleteMemoryEpisode: (id: string | number) =>
    reqJson<{ ok: boolean; error?: string }>("/gui/memory/episodes/delete", {
      method: "POST",
      body: JSON.stringify({ id }),
    }),
  listTranscript: (limit = 80) =>
    reqJson<{ ok: boolean; data?: { rows?: Array<Record<string, unknown>> }; error?: string }>(
      `/gui/memory/transcript?limit=${limit}`
    ),
  deleteTranscriptRow: (id: string | number) =>
    reqJson<{ ok: boolean; error?: string }>("/gui/memory/transcript/delete", {
      method: "POST",
      body: JSON.stringify({ id }),
    }),
  clearTranscript: () =>
    reqJson<{ ok: boolean; error?: string }>("/gui/memory/transcript/clear", {
      method: "POST",
      body: JSON.stringify({}),
    }),

  // Knowledge Base
  getKnowledge: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/knowledge"),
  saveKnowledgeDirs: (dirs: string[]) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/knowledge/dirs", {
      method: "POST",
      body: JSON.stringify({ dirs }),
    }),
  importKnowledge: (payload: Record<string, unknown> = {}) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/knowledge/import", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  rebuildKnowledge: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/knowledge/rebuild", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  createKnowledgeDoc: (payload: { title?: string; filename?: string; content: string; learn?: boolean }) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/knowledge/create-doc", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  searchKnowledge: (query: string, top_k = 6) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/knowledge/search", {
      method: "POST",
      body: JSON.stringify({ query, top_k }),
    }),

  // QQ Gateway & Profiles
  getQqGateway: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/qq/gateway"),
  saveQqGateway: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/qq/gateway", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listQqProfiles: () =>
    reqJson<{ ok: boolean; data?: { profiles?: Array<Record<string, unknown>> }; error?: string }>(
      "/gui/qq/profiles"
    ),
  saveQqProfile: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/qq/profiles/upsert", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteQqProfile: (id: string) =>
    reqJson<{ ok: boolean; error?: string }>("/gui/qq/profiles/delete", {
      method: "POST",
      body: JSON.stringify({ id }),
    }),

  // Sedentary, App Rules, ASR & Sensor Prompts
  getSedentary: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/sedentary"),
  saveSedentary: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/sedentary", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  previewSedentary: () =>
    reqJson<{ ok: boolean; error?: string }>("/gui/sedentary/preview", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  getAppRules: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/app-rules"),
  saveAppRules: (rules: Array<Record<string, unknown>>) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/app-rules", {
      method: "POST",
      body: JSON.stringify({ rules }),
    }),
  testAppRules: (app_name: string, window_title = "") =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/app-rules/test", {
      method: "POST",
      body: JSON.stringify({ app_name, window_title }),
    }),
  getAsr: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/asr"),
  saveAsr: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/asr", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getSensorPrompts: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/sensor-prompts"),
  saveSensorPrompts: (prompts: Record<string, string>) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/sensor-prompts", {
      method: "POST",
      body: JSON.stringify({ prompts }),
    }),

  // Expression Library & Meme Pack
  listExpressionLibrary: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/expression-library"),
  toggleExpressionItem: (id: string, enabled: boolean) =>
    reqJson<{ ok: boolean; error?: string }>("/gui/expression-library/set-enabled", {
      method: "POST",
      body: JSON.stringify({ id, enabled }),
    }),
  deleteExpressionItem: (id: string) =>
    reqJson<{ ok: boolean; error?: string }>("/gui/expression-library/delete", {
      method: "POST",
      body: JSON.stringify({ id }),
    }),
  saveExpressionRuntime: (payload: Record<string, unknown>) =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/expression-library/runtime", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listMemePack: () =>
    reqJson<{ ok: boolean; data?: Record<string, unknown>; error?: string }>("/gui/meme-pack"),
  toggleMemeItem: (id: string, enabled: boolean) =>
    reqJson<{ ok: boolean; error?: string }>("/gui/meme-pack/set-enabled", {
      method: "POST",
      body: JSON.stringify({ id, enabled }),
    }),
  deleteMemeItem: (id: string) =>
    reqJson<{ ok: boolean; error?: string }>("/gui/meme-pack/delete", {
      method: "POST",
      body: JSON.stringify({ id }),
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
