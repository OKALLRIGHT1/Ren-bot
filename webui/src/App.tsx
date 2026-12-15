import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  BarChart3,
  BookMarked,
  BookOpen,
  Brain,
  Compass,
  Cpu,
  FileText,
  HeartPulse,
  Home,
  LogOut,
  MessageSquare,
  Palette,
  Puzzle,
  RefreshCw,
  Shield,
  Sliders,
  Smile,
  Sparkles,
  Users,
  Wifi,
  Check,
} from "lucide-react";
import {
  api,
  UnauthorizedError,
  type AuthStatus,
  type CharacterBadgeData,
  type MonitorOverview,
} from "./api";
import { applyTheme, loadSavedTheme, THEME_LIST, THEMES, type ThemeId } from "./themes";
import { CharacterBadge } from "./components/CharacterBadge";
import { LoginView } from "./components/LoginView";
import { DashboardTab } from "./components/DashboardTab";
import { HeartbeatTab } from "./components/HeartbeatTab";
import { DiaryTab } from "./components/DiaryTab";
import { GachaHubTab } from "./components/GachaHubTab";
import { InfoCenterTab } from "./components/InfoCenterTab";
import { PluginsTab } from "./components/PluginsTab";
import { ModelsTab } from "./components/ModelsTab";
import { CharactersServicesTab } from "./components/CharactersServicesTab";
import { UsageTab } from "./components/UsageTab";
import { RequestsTab } from "./components/RequestsTab";
import { LogsTab } from "./components/LogsTab";
import { SecurityTab } from "./components/SecurityTab";
import { MemoryTab } from "./components/MemoryTab";
import { KnowledgeTab } from "./components/KnowledgeTab";
import { QqGatewayTab } from "./components/QqGatewayTab";
import { SensorsRulesTab } from "./components/SensorsRulesTab";
import { ExpressionMemeTab } from "./components/ExpressionMemeTab";

type TabId =
  | "dashboard"
  | "heartbeat"
  | "diary"
  | "memory"
  | "knowledge"
  | "expression_meme"
  | "gacha_hub"
  | "info_center"
  | "plugins"
  | "models"
  | "characters"
  | "qq_gateway"
  | "sensors_rules"
  | "usage"
  | "requests"
  | "security";

const RANGE_OPTIONS = [
  { value: "1", label: "今日" },
  { value: "7", label: "近 7 天" },
  { value: "30", label: "近 30 天" },
  { value: "all", label: "累计" },
];

const NAV_GROUPS: Array<{
  title: string;
  items: Array<{
    id: TabId;
    label: string;
    icon: React.FC<{ className?: string }>;
    badge?: string;
  }>;
}> = [
  {
    title: "手账与日常",
    items: [
      { id: "diary", label: "角色日记本", icon: BookOpen, badge: "纸本" },
    ],
  },
  {
    title: "陪伴空间",
    items: [
      { id: "dashboard", label: "陪伴首页", icon: Home },
      { id: "heartbeat", label: "主动陪伴与心跳", icon: HeartPulse },
      { id: "memory", label: "记忆中心", icon: Brain },
      { id: "knowledge", label: "知识库", icon: BookMarked },
      { id: "expression_meme", label: "表达与表情包", icon: Smile },
      { id: "gacha_hub", label: "抽卡分析中心", icon: Sparkles },
      { id: "info_center", label: "信息查询中心", icon: Compass },
      { id: "plugins", label: "插件与能力", icon: Puzzle },
    ],
  },
  {
    title: "系统配置",
    items: [
      { id: "models", label: "模型与 5 槽位路由", icon: Cpu },
      { id: "characters", label: "角色与外部服务", icon: Users },
      { id: "qq_gateway", label: "QQ 网关与档案", icon: MessageSquare },
      { id: "sensors_rules", label: "久坐、规则与感知", icon: Sliders },
    ],
  },
  {
    title: "运行观测",
    items: [
      { id: "usage", label: "用量与成本", icon: BarChart3 },
      { id: "requests", label: "请求与日志", icon: Activity },
      { id: "security", label: "访问安全", icon: Shield },
    ],
  },
];

const ALL_NAV_ITEMS = NAV_GROUPS.flatMap((g) => g.items);

export const App: React.FC = () => {
  const [themeId, setThemeId] = useState<ThemeId>(() => loadSavedTheme());
  const [themeOpen, setThemeOpen] = useState(false);
  const themeMenuRef = useRef<HTMLDivElement | null>(null);

  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [tab, setTab] = useState<TabId>("dashboard");
  const [reqSubTab, setReqSubTab] = useState<"requests" | "logs">("requests");
  const [days, setDays] = useState("1");
  const [modelFilter, setModelFilter] = useState("__all__");
  const [taskFilter, setTaskFilter] = useState("");
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [refreshSeq, setRefreshSeq] = useState(0);
  const [overview, setOverview] = useState<MonitorOverview | null>(null);
  const [charBadge, setCharBadge] = useState<CharacterBadgeData | null>(null);
  const [loading, setLoading] = useState(false);

  const theme = THEMES[themeId] || THEMES.tomori;

  useEffect(() => {
    applyTheme(themeId);
  }, [themeId]);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (themeMenuRef.current && !themeMenuRef.current.contains(e.target as Node)) {
        setThemeOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  const checkAuth = useCallback(async () => {
    setAuthLoading(true);
    try {
      const st = await api.authStatus();
      if (!st.authenticated && st.is_local) {
        const boot = await api.localBootstrap();
        if (boot.ok && boot.authenticated) {
          setAuth({ ...st, authenticated: true, requires_login: false });
          return;
        }
      }
      setAuth(st);
    } catch {
      setAuth({
        ok: false,
        authenticated: false,
        is_local: false,
        requires_login: true,
        remote_enabled: false,
        listen_host: "127.0.0.1",
        listen_port: 8097,
      });
    } finally {
      setAuthLoading(false);
    }
  }, []);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  const fetchOverview = useCallback(async () => {
    if (!auth?.authenticated) return;
    setLoading(true);
    try {
      const data = await api.overview({ days, model: modelFilter, task_type: taskFilter });
      setOverview(data);
      if (!(data.capabilities?.gacha_hub || data.capabilities?.hsr_gacha)) {
        setTab((current) => (current === "gacha_hub" ? "dashboard" : current));
      }
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        setAuth((prev) => (prev ? { ...prev, authenticated: false, requires_login: true } : prev));
      }
    } finally {
      setLoading(false);
    }
  }, [auth?.authenticated, days, modelFilter, taskFilter]);

  useEffect(() => {
    fetchOverview();
  }, [fetchOverview, refreshSeq]);

  const activeCharId = overview?.companion.active_character?.id || "";
  const activeCostume = overview?.companion.active_character?.current_costume || "";

  useEffect(() => {
    if (!auth?.authenticated) return;
    let cancelled = false;
    api
      .getCurrentCharacterBadge()
      .then((res) => {
        if (!cancelled && res.ok && res.data) {
          setCharBadge(res.data);
        }
      })
      .catch(() => {
        // fallback gracefully to monogram
      });
    return () => {
      cancelled = true;
    };
  }, [auth?.authenticated, activeCharId, activeCostume, refreshSeq]);

  useEffect(() => {
    if (!autoRefresh || !auth?.authenticated) return;
    const timer = window.setInterval(() => setRefreshSeq((s) => s + 1), 15000);
    return () => window.clearInterval(timer);
  }, [autoRefresh, auth?.authenticated]);

  const handleLogout = async () => {
    await api.logout();
    setAuth((prev) => (prev ? { ...prev, authenticated: false, requires_login: true } : prev));
  };

  if (authLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center text-sm text-muted">
        正在连接 Suzu V2 内核...
      </div>
    );
  }

  if (!auth?.authenticated) {
    return <LoginView onSuccess={checkAuth} />;
  }

  const rangeLabel = RANGE_OPTIONS.find((r) => r.value === days)?.label || "今日";
  const configuredModels = overview?.filters.configured_models || [];
  const configuredSet = new Set(configuredModels);
  const historicalModels = (overview?.filters.seen_models || []).filter(
    (m) => !configuredSet.has(m)
  );
  const showAnalyticsFilters = tab === "dashboard" || tab === "usage" || tab === "requests";
  const activeNav = ALL_NAV_ITEMS.find((n) => n.id === tab);

  return (
    <div className="min-h-screen flex app-shell">
      {/* Sidebar */}
      <aside className="w-60 shrink-0 border-r app-sidebar flex flex-col justify-between p-3.5">
        <div className="space-y-5">
          {/* Brand */}
          <div className="flex items-center gap-3 px-2 py-2 rounded-2xl soft-panel">
            <CharacterBadge
              badge={charBadge}
              name={overview?.companion.active_character?.name || "Suzu"}
              size="md"
            />
            <div className="min-w-0 flex-1">
              <div className="text-sm font-bold tracking-tight text-main truncate">
                {overview?.companion.active_character?.name || "Suzu"}
              </div>
              <div className="text-[11px] text-muted flex items-center gap-1.5 truncate mt-0.5">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 shrink-0" />
                <span className="truncate">
                  {activeCostume ? `${activeCostume} · 陪伴中` : "静静陪伴中"}
                </span>
              </div>
            </div>
          </div>

          {/* Grouped Navigation */}
          <nav className="space-y-4">
            {NAV_GROUPS.map((group) => (
              <div key={group.title} className="space-y-1">
                <div className="px-3 text-[10px] font-semibold uppercase tracking-wider text-muted">
                  {group.title}
                </div>
                {group.items.map((item) => {
                  if (item.id === "gacha_hub" && !(overview?.capabilities?.gacha_hub || overview?.capabilities?.hsr_gacha)) return null;
                  const Icon = item.icon;
                  const active = tab === item.id;
                  return (
                    <button
                      key={item.id}
                      onClick={() => setTab(item.id)}
                      className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-medium transition ${
                        active ? "nav-active" : "nav-idle"
                      }`}
                    >
                      <Icon className="w-4 h-4 shrink-0" />
                      <span className="truncate flex-1 text-left">{item.label}</span>
                      {item.badge && (
                        <span className="px-1.5 py-0.5 rounded-full text-[9px] font-semibold border badge-warn shrink-0">
                          {item.badge}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            ))}
          </nav>
        </div>

        {/* Footer Session Pill */}
        <div className="pt-3 border-t themed-divider space-y-2">
          <div className="px-2.5 py-2 rounded-xl soft-panel text-[11px] flex items-center gap-2">
            <Wifi
              className={`w-3.5 h-3.5 shrink-0 ${
                auth.is_local ? "text-emerald-400" : "text-amber-400"
              }`}
            />
            <span className="text-sub truncate">
              {auth.is_local ? "本地直连" : "远程令牌会话"}
            </span>
          </div>
          {!auth.is_local && (
            <button
              onClick={handleLogout}
              className="w-full flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl text-xs text-muted hover:text-rose-400 hover:bg-rose-500/10 transition"
            >
              <LogOut className="w-3.5 h-3.5" />
              退出远程登录
            </button>
          )}
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 min-w-0 flex flex-col">
        {/* Top Bar */}
        <header className="sticky top-0 z-20 backdrop-blur-md app-header border-b px-5 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="text-sm font-semibold text-main">{activeNav?.label}</div>
            {tab === "requests" && (
              <div className="flex items-center gap-1 soft-panel rounded-lg p-0.5">
                <button
                  onClick={() => setReqSubTab("requests")}
                  className={`px-2.5 py-1 rounded-md text-[11px] font-medium transition ${
                    reqSubTab === "requests" ? "nav-active" : "nav-idle"
                  }`}
                >
                  请求流
                </button>
                <button
                  onClick={() => setReqSubTab("logs")}
                  className={`px-2.5 py-1 rounded-md text-[11px] font-medium flex items-center gap-1 transition ${
                    reqSubTab === "logs" ? "nav-active" : "nav-idle"
                  }`}
                >
                  <FileText className="w-3 h-3" />
                  后端日志
                </button>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {showAnalyticsFilters && (
              <>
                <select
                  value={days}
                  onChange={(e) => setDays(e.target.value)}
                  className="themed-input rounded-lg px-2.5 py-1.5 text-xs"
                >
                  {RANGE_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>

                <select
                  value={modelFilter}
                  onChange={(e) => setModelFilter(e.target.value)}
                  className="themed-input rounded-lg px-2.5 py-1.5 text-xs max-w-[190px]"
                >
                  <option value="__all__">全部模型（含历史）</option>
                  <option value="__configured__">
                    仅已添加模型 ({configuredModels.length})
                  </option>
                  {configuredModels.map((m) => (
                    <option key={m} value={`model:${m}`}>
                      已添加 · {m}
                    </option>
                  ))}
                  {historicalModels.map((m) => (
                    <option key={m} value={`model:${m}`}>
                      历史 · {m}
                    </option>
                  ))}
                </select>

                <select
                  value={taskFilter}
                  onChange={(e) => setTaskFilter(e.target.value)}
                  className="themed-input rounded-lg px-2.5 py-1.5 text-xs"
                >
                  <option value="">全部场景</option>
                  {(overview?.filters.seen_task_types || []).map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </>
            )}

            {/* Theme Switcher */}
            <div className="relative" ref={themeMenuRef}>
              <button
                onClick={() => setThemeOpen((o) => !o)}
                className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg soft-panel text-xs text-sub hover:text-main transition"
                title="切换界面主题"
              >
                <Palette className="w-3.5 h-3.5" style={{ color: "var(--accent)" }} />
                <span>{theme.name}</span>
              </button>

              {themeOpen && (
                <div className="absolute right-0 mt-2 w-56 glass-card rounded-2xl p-2 z-50 space-y-1">
                  <div className="px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-muted">
                    选择主题风格
                  </div>
                  {THEME_LIST.map((t) => {
                    const selected = t.id === themeId;
                    return (
                      <button
                        key={t.id}
                        onClick={() => {
                          setThemeId(t.id);
                          setThemeOpen(false);
                        }}
                        className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-left transition ${
                          selected ? "nav-active" : "nav-idle"
                        }`}
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <span className="flex items-center -space-x-1 shrink-0">
                            {t.swatch.map((hex, i) => (
                              <span
                                key={i}
                                className="w-3.5 h-3.5 rounded-full border border-white/30"
                                style={{ background: hex }}
                              />
                            ))}
                          </span>
                          <div className="min-w-0">
                            <div className="text-xs font-semibold truncate">{t.name}</div>
                            <div className="text-[10px] opacity-75 truncate">{t.subtitle}</div>
                          </div>
                        </div>
                        {selected && <Check className="w-3.5 h-3.5 shrink-0" />}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            <label className="flex items-center gap-1.5 text-[11px] text-muted px-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={autoRefresh}
                onChange={(e) => setAutoRefresh(e.target.checked)}
                className="rounded accent-sky-500"
              />
              自动刷新
            </label>

            <button
              onClick={() => setRefreshSeq((s) => s + 1)}
              className="p-2 rounded-lg soft-panel text-sub hover:text-main transition"
              title="立即刷新"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
          </div>
        </header>

        <div className={tab === "diary" ? "flex-1 flex flex-col min-h-0" : "p-5 flex-1"}>
          {!overview ? (
            <div className="py-20 text-center text-sm text-muted">正在加载控制台数据...</div>
          ) : (
            <>
              {tab === "dashboard" && (
                <DashboardTab
                  overview={overview}
                  charBadge={charBadge}
                  rangeLabel={rangeLabel}
                  theme={theme}
                  onRefresh={() => setRefreshSeq((s) => s + 1)}
                  onNavigate={(nextTab) => setTab(nextTab as TabId)}
                />
              )}
              {tab === "heartbeat" && (
                <HeartbeatTab overview={overview} onRefresh={() => setRefreshSeq((s) => s + 1)} />
              )}
              {tab === "diary" && (
                <DiaryTab
                  characterName={overview.companion.active_character?.name || "Suzu"}
                  themeId={themeId}
                />
              )}
              {tab === "memory" && <MemoryTab />}
              {tab === "knowledge" && <KnowledgeTab />}
              {tab === "expression_meme" && <ExpressionMemeTab />}
              {tab === "gacha_hub" && (overview.capabilities?.gacha_hub || overview.capabilities?.hsr_gacha) && <GachaHubTab />}
              {tab === "info_center" && (
                <InfoCenterTab onOverviewRefresh={() => setRefreshSeq((s) => s + 1)} />
              )}
              {tab === "plugins" && (
                <PluginsTab onOverviewRefresh={() => setRefreshSeq((s) => s + 1)} />
              )}
              {tab === "models" && (
                <ModelsTab
                  modelHealth={overview.model_health}
                  onOverviewRefresh={() => setRefreshSeq((s) => s + 1)}
                />
              )}
              {tab === "characters" && (
                <CharactersServicesTab onOverviewRefresh={() => setRefreshSeq((s) => s + 1)} />
              )}
              {tab === "qq_gateway" && <QqGatewayTab />}
              {tab === "sensors_rules" && <SensorsRulesTab />}
              {tab === "usage" && (
                <UsageTab overview={overview} onRefresh={() => setRefreshSeq((s) => s + 1)} />
              )}
              {tab === "requests" &&
                (reqSubTab === "requests" ? (
                  <RequestsTab
                    filters={{ days, model: modelFilter, task_type: taskFilter }}
                    refreshSeq={refreshSeq}
                  />
                ) : (
                  <LogsTab />
                ))}
              {tab === "security" && <SecurityTab auth={auth} />}
            </>
          )}
        </div>
      </main>
    </div>
  );
};
