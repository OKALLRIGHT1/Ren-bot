import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Download,
  Edit3,
  Power,
  Puzzle,
  RefreshCw,
  RotateCcw,
  Search,
  Store,
  Trash2,
} from "lucide-react";
import { api, type PluginItem, type PluginMarketItem } from "../api";
import { PluginEditorModal } from "./PluginEditorModal";

interface Props {
  onOverviewRefresh: () => void;
}

const TYPE_LABELS: Record<string, string> = {
  all: "全部类型",
  react: "AI 工具",
  command: "快捷指令",
  direct: "直接触发",
  observe: "观察器",
  delegate: "副脑委派",
};

const MARKET_GROUPS: Array<{ id: string; label: string }> = [
  { id: "all", label: "全部分类" },
  { id: "companion", label: "日常陪伴" },
  { id: "desktop", label: "电脑与效率" },
  { id: "qq", label: "QQ 与消息" },
  { id: "developer", label: "开发者" },
];

export const PluginsTab: React.FC<Props> = ({ onOverviewRefresh }) => {
  const [subTab, setSubTab] = useState<"installed" | "market">("installed");

  // Installed plugins state
  const [plugins, setPlugins] = useState<PluginItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyTrigger, setBusyTrigger] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState<"all" | "enabled" | "disabled">("all");
  const [query, setQuery] = useState("");
  const [editingPlugin, setEditingPlugin] = useState<PluginItem | null>(null);

  // Market state
  const [marketItems, setMarketItems] = useState<PluginMarketItem[]>([]);
  const [marketLoading, setMarketLoading] = useState(false);
  const [marketLoaded, setMarketLoaded] = useState(false);
  const [marketFromCache, setMarketFromCache] = useState(false);
  const [marketWarning, setMarketWarning] = useState("");
  const [marketGroup, setMarketGroup] = useState("all");
  const [marketStatusFilter, setMarketStatusFilter] = useState<
    "all" | "absent" | "update" | "installed"
  >("all");
  const [marketQuery, setMarketQuery] = useState("");
  const [marketBusyId, setMarketBusyId] = useState("");

  const [msg, setMsg] = useState("");
  const [msgIsError, setMsgIsError] = useState(false);

  const showToast = (text: string, isError = false) => {
    setMsg(text);
    setMsgIsError(isError);
  };

  const loadInstalled = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.listPlugins();
      if (res.ok && res.data?.plugins) {
        setPlugins(res.data.plugins);
      } else if (res.error) {
        showToast(`加载插件失败：${res.error}`, true);
      }
    } catch {
      showToast("无法获取已安装插件列表", true);
    } finally {
      setLoading(false);
    }
  }, []);

  const loadMarket = useCallback(async (forceRefresh = false) => {
    setMarketLoading(true);
    setMarketWarning("");
    try {
      const res = await api.getPluginMarketCatalog(forceRefresh);
      if (res.ok && res.data) {
        setMarketItems(res.data.items || []);
        setMarketFromCache(Boolean(res.data.from_cache));
        if (res.data.warning) setMarketWarning(res.data.warning);
        setMarketLoaded(true);
        if (forceRefresh) {
          showToast(
            res.data.warning
              ? `在线刷新受限，已回退本地缓存（${res.data.warning}）`
              : `✅ 已同步最新插件市场清单（共 ${res.data.count} 项）`
          );
        }
      } else if (res.error === "route_not_found") {
        showToast(
          "后端进程尚未重启，未加载新增的插件市场接口（route_not_found）。请彻底退出并重新双击桌面快捷方式启动主程序，再刷新本页。",
          true
        );
      } else {
        showToast(res.error || "读取插件市场清单失败", true);
      }
    } catch {
      showToast("连接后端插件市场接口失败，请确认主程序已重启运行。", true);
    } finally {
      setMarketLoading(false);
    }
  }, []);

  useEffect(() => {
    loadInstalled();
  }, [loadInstalled]);

  useEffect(() => {
    if (subTab === "market" && !marketLoaded && !marketLoading) {
      loadMarket(false);
    }
  }, [subTab, marketLoaded, marketLoading, loadMarket]);

  const handleToggle = async (item: PluginItem) => {
    setBusyTrigger(item.trigger);
    try {
      const next = !item.enabled;
      const res = await api.togglePlugin(item.trigger, next);
      if (res.data?.plugins) {
        setPlugins(res.data.plugins);
      } else {
        await loadInstalled();
      }
      showToast(
        res.ok
          ? `${next ? "✅ 已启用" : "⏸ 已停用"}插件「${item.name}」`
          : `切换失败：${res.error || "未知错误"}`,
        !res.ok
      );
      onOverviewRefresh();
    } finally {
      setBusyTrigger("");
    }
  };

  const handleReload = async (item: PluginItem) => {
    setBusyTrigger(`reload:${item.trigger}`);
    try {
      const res = await api.reloadPlugin(item.trigger);
      if (res.data?.plugins) setPlugins(res.data.plugins);
      showToast(
        res.ok ? `🔄 已热重载插件「${item.name}」` : `重载失败：${res.error || "未知错误"}`,
        !res.ok
      );
      onOverviewRefresh();
    } finally {
      setBusyTrigger("");
    }
  };

  const handleMarketInstall = async (item: PluginMarketItem) => {
    const verb = item.status === "update" ? "更新" : "安装";
    if (
      !window.confirm(
        item.status === "update"
          ? `确定从仓库更新「${item.name}」到 v${item.version} 吗？（已修改的个人配置会自动保留）`
          : `确定从 Ren-bot-plugin 仓库安装「${item.name}」吗？安装后会立刻热加载生效。`
      )
    ) {
      return;
    }
    setMarketBusyId(item.id);
    try {
      const res = await api.installMarketPlugin(item.id);
      if (res.ok) {
        if (res.data?.items) setMarketItems(res.data.items);
        showToast(res.message || `✅ 已${verb}插件「${item.name}」`);
        await loadInstalled();
        onOverviewRefresh();
      } else {
        showToast(`${verb}失败：${res.error || "未知错误"}`, true);
      }
    } catch {
      showToast(`${verb}请求失败，请检查网络连接`, true);
    } finally {
      setMarketBusyId("");
    }
  };

  const handleMarketUninstall = async (item: PluginMarketItem) => {
    if (!window.confirm(`确定从本机移除插件「${item.name}」吗？（不会影响主程序内置插件）`)) {
      return;
    }
    setMarketBusyId(`rm:${item.id}`);
    try {
      const res = await api.uninstallMarketPlugin(item.id);
      if (res.ok) {
        if (res.data?.items) setMarketItems(res.data.items);
        showToast(res.message || `已移除插件「${item.name}」`);
        await loadInstalled();
        onOverviewRefresh();
      } else {
        showToast(`移除失败：${res.error || "未知错误"}`, true);
      }
    } catch {
      showToast("移除请求失败", true);
    } finally {
      setMarketBusyId("");
    }
  };

  const types = useMemo(() => {
    const set = new Set<string>();
    plugins.forEach((p) => set.add((p.type || "react").toLowerCase()));
    return ["all", ...Array.from(set).sort()];
  }, [plugins]);

  const filteredInstalled = useMemo(() => {
    const q = query.trim().toLowerCase();
    return plugins.filter((p) => {
      if (typeFilter !== "all" && (p.type || "react").toLowerCase() !== typeFilter) return false;
      if (statusFilter === "enabled" && !p.enabled) return false;
      if (statusFilter === "disabled" && p.enabled) return false;
      if (q) {
        const hay = `${p.name} ${p.trigger} ${p.description} ${(p.aliases || []).join(" ")}`.toLowerCase();
        return hay.includes(q);
      }
      return true;
    });
  }, [plugins, typeFilter, statusFilter, query]);

  const filteredMarket = useMemo(() => {
    const q = marketQuery.trim().toLowerCase();
    return marketItems.filter((item) => {
      if (marketGroup !== "all" && item.group !== marketGroup) return false;
      if (marketStatusFilter === "absent" && item.status !== "absent") return false;
      if (marketStatusFilter === "update" && item.status !== "update") return false;
      if (
        marketStatusFilter === "installed" &&
        item.status !== "installed" &&
        item.status !== "builtin"
      ) {
        return false;
      }
      if (q) {
        const hay = `${item.name} ${item.id} ${item.trigger} ${item.summary} ${item.group_label}`.toLowerCase();
        return hay.includes(q);
      }
      return true;
    });
  }, [marketItems, marketGroup, marketStatusFilter, marketQuery]);

  const enabledCount = plugins.filter((p) => p.enabled).length;
  const updatableCount = marketItems.filter((m) => m.status === "update").length;

  return (
    <div className="space-y-4">
      {msg && (
        <div
          className={`rounded-xl border px-4 py-2.5 text-xs font-medium flex items-center justify-between gap-3 ${
            msgIsError ? "badge-err" : "badge-ok"
          }`}
        >
          <span>{msg}</span>
          <button onClick={() => setMsg("")} className="opacity-70 hover:opacity-100 shrink-0">
            ✕
          </button>
        </div>
      )}

      {/* Top Mode Switcher: Installed vs Market */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1 soft-panel p-1 rounded-xl">
          <button
            onClick={() => setSubTab("installed")}
            className={`flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-medium transition ${
              subTab === "installed" ? "nav-active" : "nav-idle"
            }`}
          >
            <Puzzle className="w-3.5 h-3.5" />
            已安装能力 ({enabledCount}/{plugins.length})
          </button>
          <button
            onClick={() => setSubTab("market")}
            className={`flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-medium transition ${
              subTab === "market" ? "nav-active" : "nav-idle"
            }`}
          >
            <Store className="w-3.5 h-3.5" />
            插件市场
            {updatableCount > 0 && (
              <span className="px-1.5 py-0.5 rounded-full text-[10px] border badge-warn">
                {updatableCount} 可更新
              </span>
            )}
          </button>
        </div>

        {subTab === "market" && (
          <div className="flex items-center gap-2">
            {marketFromCache && (
              <span className="text-[11px] text-muted">当前显示本地缓存清单</span>
            )}
            <button
              disabled={marketLoading}
              onClick={() => loadMarket(true)}
              className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold accent-btn hover:opacity-90 disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${marketLoading ? "animate-spin" : ""}`} />
              {marketLoading ? "同步仓库中..." : "刷新在线清单"}
            </button>
          </div>
        )}
      </div>

      {/* SUB-TAB 1: Installed Plugins */}
      {subTab === "installed" && (
        <>
          <div className="glass-card rounded-2xl p-3.5 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-1 soft-panel p-1 rounded-xl">
              {types.map((t) => (
                <button
                  key={t}
                  onClick={() => setTypeFilter(t)}
                  className={`px-3 py-1 rounded-lg text-xs font-medium transition ${
                    typeFilter === t ? "nav-active" : "nav-idle"
                  }`}
                >
                  {TYPE_LABELS[t] || t}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value as typeof statusFilter)}
                className="themed-input rounded-xl px-2.5 py-1.5 text-xs"
              >
                <option value="all">全部状态</option>
                <option value="enabled">仅已启用</option>
                <option value="disabled">仅已停用</option>
              </select>

              <div className="relative w-56">
                <Search className="w-3.5 h-3.5 text-muted absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="搜索名称 / 触发词..."
                  className="w-full themed-input rounded-xl pl-8 pr-3 py-1.5 text-xs"
                />
              </div>

              <button
                onClick={loadInstalled}
                className="p-2 rounded-xl soft-panel text-sub hover:text-main transition"
                title="刷新列表"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
              </button>
            </div>
          </div>

          {loading && plugins.length === 0 ? (
            <div className="py-16 text-center text-xs text-muted">正在读取插件清单...</div>
          ) : filteredInstalled.length === 0 ? (
            <div className="glass-card rounded-2xl py-14 text-center text-xs text-muted">
              没有匹配当前筛选条件的插件
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
              {filteredInstalled.map((p) => {
                const toggling = busyTrigger === p.trigger;
                const reloading = busyTrigger === `reload:${p.trigger}`;
                return (
                  <div
                    key={p.trigger}
                    className={`glass-card rounded-2xl p-4 flex flex-col justify-between gap-3 transition ${
                      p.enabled ? "" : "opacity-70"
                    }`}
                  >
                    <div className="space-y-2">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="text-sm font-semibold text-main truncate">
                              {p.name}
                            </span>
                            <span className="px-2 py-0.5 rounded-md text-[10px] font-mono accent-pill">
                              {p.type || "react"}
                            </span>
                          </div>
                          <div className="text-[11px] font-mono text-muted mt-0.5">
                            {p.trigger}
                            {p.version ? ` · v${p.version}` : ""}
                          </div>
                        </div>

                        <button
                          disabled={toggling}
                          onClick={() => handleToggle(p)}
                          className={`shrink-0 flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition ${
                            p.enabled ? "badge-ok" : "soft-panel text-muted hover:text-main"
                          }`}
                        >
                          <Power className="w-3 h-3" />
                          {toggling ? "..." : p.enabled ? "已启用" : "已停用"}
                        </button>
                      </div>

                      <p className="text-xs text-sub leading-relaxed line-clamp-2 min-h-[2.4rem]">
                        {p.description || "暂无插件说明"}
                      </p>
                    </div>

                    <div className="pt-2.5 border-t themed-divider flex items-center justify-between gap-2">
                      <div className="text-[10px] text-muted truncate">
                        {p.aliases?.length
                          ? `别名：${p.aliases.slice(0, 2).join(", ")}`
                          : p.access_summary || "默认权限"}
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <button
                          onClick={() => setEditingPlugin(p)}
                          className="flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] accent-pill font-medium hover:opacity-90 transition"
                          title="编辑插件参数、触发词与权限"
                        >
                          <Edit3 className="w-3 h-3" />
                          编辑
                        </button>
                        <button
                          disabled={reloading}
                          onClick={() => handleReload(p)}
                          className="flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] soft-panel text-sub hover:text-main transition"
                          title="热重载插件"
                        >
                          <RotateCcw className={`w-3 h-3 ${reloading ? "animate-spin" : ""}`} />
                          重载
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}

      {/* SUB-TAB 2: Plugin Market */}
      {subTab === "market" && (
        <>
          {marketWarning && (
            <div className="rounded-xl border badge-warn px-4 py-2 text-xs">
              ⚠️ {marketWarning}
            </div>
          )}

          <div className="glass-card rounded-2xl p-3.5 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-1 soft-panel p-1 rounded-xl">
              {MARKET_GROUPS.map((g) => (
                <button
                  key={g.id}
                  onClick={() => setMarketGroup(g.id)}
                  className={`px-3 py-1 rounded-lg text-xs font-medium transition ${
                    marketGroup === g.id ? "nav-active" : "nav-idle"
                  }`}
                >
                  {g.label}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                value={marketStatusFilter}
                onChange={(e) =>
                  setMarketStatusFilter(e.target.value as typeof marketStatusFilter)
                }
                className="themed-input rounded-xl px-2.5 py-1.5 text-xs"
              >
                <option value="all">全部状态</option>
                <option value="absent">未安装（可安装）</option>
                <option value="update">有新版本可更新</option>
                <option value="installed">已安装 / 已内置</option>
              </select>

              <div className="relative w-56">
                <Search className="w-3.5 h-3.5 text-muted absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  value={marketQuery}
                  onChange={(e) => setMarketQuery(e.target.value)}
                  placeholder="搜索插件市场名称、说明..."
                  className="w-full themed-input rounded-xl pl-8 pr-3 py-1.5 text-xs"
                />
              </div>
            </div>
          </div>

          {marketLoading && marketItems.length === 0 ? (
            <div className="py-16 text-center text-xs text-muted">正在加载插件市场清单...</div>
          ) : filteredMarket.length === 0 ? (
            <div className="glass-card rounded-2xl py-14 text-center space-y-2">
              <div className="text-xs text-muted">
                {marketItems.length === 0
                  ? "插件市场清单为空，请点右上角「刷新在线清单」同步（如刚更新后端，请先重启主程序）"
                  : "没有匹配当前筛选条件的市场插件"}
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
              {filteredMarket.map((item) => {
                const installing = marketBusyId === item.id;
                const removing = marketBusyId === `rm:${item.id}`;
                return (
                  <div
                    key={item.id}
                    className="glass-card rounded-2xl p-4 flex flex-col justify-between gap-3"
                  >
                    <div className="space-y-2">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="text-sm font-semibold text-main truncate">
                              {item.name}
                            </span>
                            <span className="px-2 py-0.5 rounded-md text-[10px] accent-pill">
                              {item.group_label}
                            </span>
                          </div>
                          <div className="text-[11px] font-mono text-muted mt-0.5">
                            {item.trigger} ·{" "}
                            {item.status === "update" && item.installed_version
                              ? `v${item.installed_version} → v${item.version}`
                              : `v${item.version}`}
                          </div>
                        </div>

                        {item.status === "builtin" && (
                          <span className="px-2 py-0.5 rounded-md text-[10px] border badge-ok shrink-0">
                            主程序内置
                          </span>
                        )}
                        {item.status === "installed" && (
                          <span className="px-2 py-0.5 rounded-md text-[10px] border badge-ok shrink-0 flex items-center gap-1">
                            <CheckCircle2 className="w-3 h-3" />
                            已安装
                          </span>
                        )}
                        {item.status === "update" && (
                          <span className="px-2 py-0.5 rounded-md text-[10px] border badge-warn shrink-0">
                            可更新
                          </span>
                        )}
                      </div>

                      <p className="text-xs text-sub leading-relaxed line-clamp-2 min-h-[2.4rem]">
                        {item.summary || "来自 Ren-bot-plugin 官方扩展仓库"}
                      </p>
                    </div>

                    <div className="pt-2.5 border-t themed-divider flex items-center justify-between gap-2">
                      <span className="text-[10px] text-muted truncate">
                        {item.status === "builtin"
                          ? "随主程序提供"
                          : item.status === "installed"
                          ? "已安装到 data/installed_plugins"
                          : item.status === "update"
                          ? "更新保留个人配置"
                          : "Ren-bot-plugin 扩展仓库"}
                      </span>

                      <div className="flex items-center gap-1.5 shrink-0">
                        {item.status === "absent" && (
                          <button
                            disabled={marketBusyId !== ""}
                            onClick={() => handleMarketInstall(item)}
                            className="flex items-center gap-1 px-3 py-1 rounded-lg text-[11px] font-semibold accent-btn hover:opacity-90 disabled:opacity-50"
                          >
                            <Download className="w-3 h-3" />
                            {installing ? "安装中..." : "安装"}
                          </button>
                        )}
                        {item.status === "update" && (
                          <button
                            disabled={marketBusyId !== ""}
                            onClick={() => handleMarketInstall(item)}
                            className="flex items-center gap-1 px-3 py-1 rounded-lg text-[11px] font-semibold border badge-warn hover:opacity-90 disabled:opacity-50"
                          >
                            <Download className="w-3 h-3" />
                            {installing ? "更新中..." : "更新"}
                          </button>
                        )}
                        {(item.status === "installed" || item.status === "update") && (
                          <button
                            disabled={marketBusyId !== ""}
                            onClick={() => handleMarketUninstall(item)}
                            className="flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] border badge-err hover:opacity-90 disabled:opacity-50"
                          >
                            <Trash2 className="w-3 h-3" />
                            {removing ? "移除中..." : "移除"}
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}

      {/* Full Split-View Plugin Editor Modal */}
      {editingPlugin && (
        <PluginEditorModal
          plugin={editingPlugin}
          onClose={() => setEditingPlugin(null)}
          onSaved={(text) => {
            setEditingPlugin(null);
            showToast(text);
            loadInstalled();
            onOverviewRefresh();
          }}
        />
      )}
    </div>
  );
};
