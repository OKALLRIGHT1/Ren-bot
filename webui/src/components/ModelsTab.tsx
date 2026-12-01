import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpToLine,
  Building2,
  Cpu,
  GitBranch,
  GripVertical,
  Pencil,
  Plus,
  RefreshCw,
  Save,
  Search,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  api,
  type ModelCatalogItem,
  type ModelHealthRow,
  type ModelsCatalogData,
  type ProviderCatalogItem,
} from "../api";
import { ModelEditorModal, ProviderEditorModal } from "./ModelEditorModal";

interface Props {
  modelHealth: ModelHealthRow[];
  onOverviewRefresh: () => void;
}

const CANONICAL_SLOTS = [
  {
    id: "default",
    label: "主对话与推理",
    short: "主对话",
    desc: "日常聊天、工具调度、长对话（首选最聪明、稳定的强模型）",
  },
  {
    id: "summary",
    label: "轻量后台任务",
    short: "轻量后台",
    desc: "心跳评估、看门人、记忆反刍、摘要压缩（推荐便宜且响应快的模型）",
  },
  {
    id: "vision",
    label: "视觉识图",
    short: "视觉识图",
    desc: "屏幕分析、截图理解、QQ 图片识别（请务必放支持多模态识图的模型）",
  },
  {
    id: "web_search",
    label: "联网搜索",
    short: "联网搜索",
    desc: "带内置联网能力的搜索模型（留空时自动交由搜索插件或回退主对话）",
  },
  {
    id: "image_gen",
    label: "图像生成",
    short: "图像生成",
    desc: "文生图 / 角色配图生成专用模型",
  },
];

const PURPOSE_LABELS: Record<string, string> = {
  chat: "聊天",
  vision: "视觉",
  web_search: "联网搜索",
  image_gen: "画图",
  embedding: "向量",
};

export const ModelsTab: React.FC<Props> = ({ modelHealth, onOverviewRefresh }) => {
  const [subTab, setSubTab] = useState<"router" | "catalog" | "providers">("router");
  const [activeSlotId, setActiveSlotId] = useState<string>("default");
  const [catalog, setCatalog] = useState<ModelsCatalogData | null>(null);
  const [savedRouter, setSavedRouter] = useState<Record<string, string[]>>({});
  const [routerDraft, setRouterDraft] = useState<Record<string, string[]>>({});
  const [addChoice, setAddChoice] = useState<string>("");
  const [slotSearch, setSlotSearch] = useState<string>("");
  const [catalogSearch, setCatalogSearch] = useState<string>("");
  const [dragIdx, setDragIdx] = useState<number | null>(null);
  const [dragOverIdx, setDragOverIdx] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [msgTone, setMsgTone] = useState<"ok" | "err">("ok");

  // Modal editor states
  const [editingModel, setEditingModel] = useState<ModelCatalogItem | null | undefined>(undefined);
  const [editingProvider, setEditingProvider] = useState<ProviderCatalogItem | null | undefined>(
    undefined
  );

  const syncCatalog = useCallback((data: ModelsCatalogData) => {
    setCatalog(data);
    const nextDraft: Record<string, string[]> = {};
    for (const slot of CANONICAL_SLOTS) {
      nextDraft[slot.id] = [...(data.router?.[slot.id] || [])];
    }
    setRouterDraft(nextDraft);
    setSavedRouter(nextDraft);
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getModelsCatalog();
      if (res.ok && res.data) {
        syncCatalog(res.data);
      } else {
        setMsgTone("err");
        setMsg(`加载模型目录失败：${res.error || "未知错误"}`);
      }
    } finally {
      setLoading(false);
    }
  }, [syncCatalog]);

  useEffect(() => {
    load();
  }, [load]);

  const healthMap = useMemo(() => {
    const map = new Map<string, ModelHealthRow>();
    for (const row of modelHealth || []) {
      map.set(row.model_key, row);
    }
    return map;
  }, [modelHealth]);

  const modelMetaMap = useMemo(() => {
    const map = new Map<string, ModelCatalogItem>();
    for (const m of catalog?.models || []) {
      map.set(m.id, m);
    }
    return map;
  }, [catalog]);

  const providerUsageMap = useMemo(() => {
    const counts = new Map<string, number>();
    for (const m of catalog?.models || []) {
      if (m.provider) {
        counts.set(m.provider, (counts.get(m.provider) || 0) + 1);
      }
    }
    return counts;
  }, [catalog]);

  const allModelIds = useMemo(() => (catalog?.models || []).map((m) => m.id), [catalog]);
  const activeSlot = CANONICAL_SLOTS.find((s) => s.id === activeSlotId) || CANONICAL_SLOTS[0];
  const activeList = routerDraft[activeSlot.id] || [];
  const availableForActive = useMemo(
    () => allModelIds.filter((id) => !activeList.includes(id)),
    [allModelIds, activeList]
  );

  useEffect(() => {
    setAddChoice(availableForActive[0] || "");
    setSlotSearch("");
  }, [activeSlotId, availableForActive.length]);

  const isDirty = useMemo(
    () => JSON.stringify(routerDraft) !== JSON.stringify(savedRouter),
    [routerDraft, savedRouter]
  );

  const addModel = () => {
    const target = addChoice || availableForActive[0];
    if (!target) return;
    setRouterDraft((prev) => {
      const cur = prev[activeSlot.id] || [];
      if (cur.includes(target)) return prev;
      return { ...prev, [activeSlot.id]: [...cur, target] };
    });
  };

  const removeModel = (modelId: string) => {
    setRouterDraft((prev) => ({
      ...prev,
      [activeSlot.id]: (prev[activeSlot.id] || []).filter((id) => id !== modelId),
    }));
  };

  const moveModel = (idx: number, dir: -1 | 1) => {
    setRouterDraft((prev) => {
      const list = [...(prev[activeSlot.id] || [])];
      const target = idx + dir;
      if (target < 0 || target >= list.length) return prev;
      [list[idx], list[target]] = [list[target], list[idx]];
      return { ...prev, [activeSlot.id]: list };
    });
  };

  const pinToTop = (idx: number) => {
    if (idx <= 0) return;
    setRouterDraft((prev) => {
      const list = [...(prev[activeSlot.id] || [])];
      const [item] = list.splice(idx, 1);
      list.unshift(item);
      return { ...prev, [activeSlot.id]: list };
    });
  };

  const handleDrop = (targetIdx: number) => {
    if (dragIdx === null || dragIdx === targetIdx) {
      setDragIdx(null);
      setDragOverIdx(null);
      return;
    }
    setRouterDraft((prev) => {
      const list = [...(prev[activeSlot.id] || [])];
      const [moved] = list.splice(dragIdx, 1);
      list.splice(targetIdx, 0, moved);
      return { ...prev, [activeSlot.id]: list };
    });
    setDragIdx(null);
    setDragOverIdx(null);
  };

  const clearCurrentSlot = () => {
    if (activeList.length === 0) return;
    if (!window.confirm(`确定清空「${activeSlot.label}」的所有模型吗？（保存后生效）`)) return;
    setRouterDraft((prev) => ({ ...prev, [activeSlot.id]: [] }));
  };

  const handleSaveRouter = async () => {
    setSaving(true);
    setMsg("");
    try {
      const res = await api.saveModelRouter(routerDraft);
      if (res.ok) {
        setMsgTone("ok");
        setMsg("✅ 5 槽位模型路由已保存并即时热生效");
        if (res.data) {
          syncCatalog(res.data);
        } else {
          setSavedRouter(routerDraft);
        }
        onOverviewRefresh();
      } else {
        setMsgTone("err");
        setMsg(`保存失败：${res.error || "未知错误"}`);
      }
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteModel = async (m: ModelCatalogItem) => {
    if (
      !window.confirm(
        `确定删除模型「${m.id}」吗？\n删除后会自动从相关任务路由中移除，并立即生效。`
      )
    ) {
      return;
    }
    const res = await api.deleteModel(m.id);
    if (res.ok && res.data) {
      syncCatalog(res.data);
      setMsgTone("ok");
      setMsg(`✅ 已删除模型「${m.id}」`);
      onOverviewRefresh();
    } else {
      setMsgTone("err");
      setMsg(`删除模型失败：${res.error || "未知错误"}`);
    }
  };

  const handleDeleteProvider = async (p: ProviderCatalogItem) => {
    const usedCount = providerUsageMap.get(p.id) || 0;
    const extra = usedCount > 0 ? `\n注意：当前有 ${usedCount} 个模型引用了此提供商。` : "";
    if (!window.confirm(`确定删除提供商「${p.id}」吗？${extra}`)) {
      return;
    }
    const res = await api.deleteProvider(p.id);
    if (res.ok && res.data) {
      syncCatalog(res.data);
      setMsgTone("ok");
      setMsg(`✅ 已删除提供商「${p.id}」`);
      onOverviewRefresh();
    } else {
      setMsgTone("err");
      setMsg(`删除提供商失败：${res.error || "未知错误"}`);
    }
  };

  const renderHealthBadge = (mid: string) => {
    const h = healthMap.get(mid);
    if (!h) {
      return <span className="w-2 h-2 rounded-full bg-slate-400/50 shrink-0" title="今日未调用" />;
    }
    if (h.status === "cooldown") {
      return (
        <span
          className="px-1.5 py-0.5 rounded text-[10px] border badge-warn shrink-0 font-mono"
          title={`冷却剩余 ${h.cooldown_remaining_sec}s`}
        >
          冷却 {h.cooldown_remaining_sec}s
        </span>
      );
    }
    if (h.status === "error") {
      return (
        <span
          className="px-1.5 py-0.5 rounded text-[10px] border badge-err shrink-0 font-mono"
          title={`今日成功率 ${(h.success_rate * 100).toFixed(0)}%`}
        >
          异常 {(h.success_rate * 100).toFixed(0)}%
        </span>
      );
    }
    if (h.status === "degraded") {
      return (
        <span
          className="px-1.5 py-0.5 rounded text-[10px] border badge-warn shrink-0 font-mono"
          title={`今日成功率 ${(h.success_rate * 100).toFixed(0)}%`}
        >
          波动 {(h.success_rate * 100).toFixed(0)}%
        </span>
      );
    }
    return (
      <span
        className="w-2 h-2 rounded-full bg-emerald-400 shrink-0"
        title={h.calls > 0 ? `正常 · 均耗时 ${h.avg_duration_ms}ms` : "就绪"}
      />
    );
  };

  if (loading && !catalog) {
    return <div className="py-16 text-center text-xs text-muted">正在读取模型与路由配置...</div>;
  }

  const filteredActiveList = activeList
    .map((mid, index) => ({ mid, index }))
    .filter(({ mid }) => {
      if (!slotSearch.trim()) return true;
      const meta = modelMetaMap.get(mid);
      const hay = `${mid} ${meta?.model || ""} ${meta?.provider || ""}`.toLowerCase();
      return hay.includes(slotSearch.trim().toLowerCase());
    });

  const filteredCatalogModels = (catalog?.models || []).filter((m) => {
    if (!catalogSearch.trim()) return true;
    const hay = `${m.id} ${m.model} ${m.provider || ""} ${m.base_url || ""} ${(m.purposes || []).join(" ")}`.toLowerCase();
    return hay.includes(catalogSearch.trim().toLowerCase());
  });

  return (
    <div className="space-y-4">
      {msg && (
        <div
          className={`rounded-xl border px-4 py-2.5 text-xs font-medium flex items-center justify-between ${
            msgTone === "ok" ? "badge-ok" : "badge-err"
          }`}
        >
          <span>{msg}</span>
          <button onClick={() => setMsg("")} className="opacity-70 hover:opacity-100">
            ✕
          </button>
        </div>
      )}

      {/* Top Segmented Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1 soft-panel p-1 rounded-xl">
          <button
            onClick={() => setSubTab("router")}
            className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium transition ${
              subTab === "router" ? "nav-active" : "nav-idle"
            }`}
          >
            <GitBranch className="w-3.5 h-3.5" />
            5 槽位路由编排
            {isDirty && <span className="w-1.5 h-1.5 rounded-full bg-amber-400" />}
          </button>
          <button
            onClick={() => setSubTab("catalog")}
            className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium transition ${
              subTab === "catalog" ? "nav-active" : "nav-idle"
            }`}
          >
            <Cpu className="w-3.5 h-3.5" />
            已配置模型目录 ({catalog?.models?.length || 0})
          </button>
          <button
            onClick={() => setSubTab("providers")}
            className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium transition ${
              subTab === "providers" ? "nav-active" : "nav-idle"
            }`}
          >
            <Building2 className="w-3.5 h-3.5" />
            提供商管理 ({catalog?.providers?.length || 0})
          </button>
        </div>

        <div className="flex items-center gap-2">
          {subTab === "router" && isDirty && (
            <button
              onClick={() => setRouterDraft(savedRouter)}
              className="px-3 py-1.5 rounded-xl text-xs soft-panel text-sub hover:text-main"
            >
              撤销更改
            </button>
          )}
          <button
            onClick={load}
            className="px-3 py-1.5 rounded-xl text-xs soft-panel text-sub hover:text-main flex items-center gap-1.5"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>
          {subTab === "router" && (
            <button
              disabled={saving || !isDirty}
              onClick={handleSaveRouter}
              className="px-4 py-1.5 rounded-xl text-xs font-semibold accent-btn shadow-md hover:opacity-90 flex items-center gap-1.5 disabled:opacity-45 transition"
            >
              <Save className="w-3.5 h-3.5" />
              {saving ? "保存中..." : isDirty ? "保存路由改动" : "已保存"}
            </button>
          )}
          {subTab === "catalog" && (
            <button
              onClick={() => setEditingModel(null)}
              className="px-4 py-1.5 rounded-xl text-xs font-semibold accent-btn shadow-md hover:opacity-90 flex items-center gap-1.5 transition"
            >
              <Plus className="w-3.5 h-3.5" />
              添加模型
            </button>
          )}
          {subTab === "providers" && (
            <button
              onClick={() => setEditingProvider(null)}
              className="px-4 py-1.5 rounded-xl text-xs font-semibold accent-btn shadow-md hover:opacity-90 flex items-center gap-1.5 transition"
            >
              <Plus className="w-3.5 h-3.5" />
              添加提供商
            </button>
          )}
        </div>
      </div>

      {/* Sub-tab 1: Master-Detail 5-Slot Router */}
      {subTab === "router" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
          {/* Left: 5 Compact Slot Cards */}
          <div className="lg:col-span-4 space-y-2.5">
            {CANONICAL_SLOTS.map((slot) => {
              const list = routerDraft[slot.id] || [];
              const primary = list[0];
              const active = slot.id === activeSlot.id;
              return (
                <button
                  key={slot.id}
                  onClick={() => setActiveSlotId(slot.id)}
                  className={`w-full text-left glass-card rounded-2xl p-4 transition border ${
                    active ? "ring-1 ring-inset" : "opacity-85 hover:opacity-100"
                  }`}
                  style={
                    active
                      ? { borderColor: "var(--accent)", boxShadow: "0 0 0 1px var(--accent-border)" }
                      : undefined
                  }
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="text-sm font-bold text-main truncate">{slot.label}</span>
                      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded accent-pill shrink-0">
                        {slot.id}
                      </span>
                    </div>
                    <span className="text-[11px] font-mono text-muted shrink-0">
                      {list.length} 个
                    </span>
                  </div>

                  <div className="mt-2.5 flex items-center justify-between gap-2 text-xs">
                    {primary ? (
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-500 font-semibold shrink-0">
                          首选
                        </span>
                        <span className="font-mono text-sub truncate">{primary}</span>
                      </div>
                    ) : (
                      <span className="text-[11px] text-muted italic">自动回退至 default</span>
                    )}
                    {primary && renderHealthBadge(primary)}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Right: Active Slot Focused Editor */}
          <div className="lg:col-span-8 glass-card rounded-2xl p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3 pb-3 border-b themed-divider">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-base font-bold text-main">{activeSlot.label}</h3>
                  <span className="text-[11px] font-mono px-2 py-0.5 rounded-md accent-pill">
                    {activeSlot.id}
                  </span>
                </div>
                <p className="text-xs text-muted mt-1">{activeSlot.desc}</p>
              </div>
              {activeList.length > 0 && (
                <button
                  onClick={clearCurrentSlot}
                  className="px-2.5 py-1.5 rounded-lg text-[11px] border badge-err hover:opacity-90"
                >
                  清空此槽位
                </button>
              )}
            </div>

            {/* Quick Add + Local Filter Bar */}
            <div className="flex flex-wrap items-center gap-2">
              {availableForActive.length > 0 ? (
                <div className="flex flex-1 min-w-[240px] gap-2">
                  <select
                    value={addChoice || availableForActive[0]}
                    onChange={(e) => setAddChoice(e.target.value)}
                    className="flex-1 themed-input rounded-xl px-3 py-2 text-xs font-mono"
                  >
                    {availableForActive.map((id) => {
                      const meta = modelMetaMap.get(id);
                      return (
                        <option key={id} value={id}>
                          {id}
                          {meta?.provider ? ` (${meta.provider})` : ""}
                        </option>
                      );
                    })}
                  </select>
                  <button
                    onClick={addModel}
                    className="px-3.5 py-2 rounded-xl text-xs font-semibold accent-pill hover:opacity-90 flex items-center gap-1 shrink-0"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    加入备选
                  </button>
                </div>
              ) : (
                <div className="text-xs text-muted flex-1">全部已配置模型均已在此槽位中</div>
              )}

              {activeList.length >= 6 && (
                <div className="relative w-48">
                  <Search className="w-3.5 h-3.5 text-muted absolute left-2.5 top-1/2 -translate-y-1/2" />
                  <input
                    value={slotSearch}
                    onChange={(e) => setSlotSearch(e.target.value)}
                    placeholder="过滤槽位内模型..."
                    className="w-full themed-input rounded-xl pl-8 pr-2.5 py-2 text-xs"
                  />
                </div>
              )}
            </div>

            {/* Tip line */}
            <div className="text-[11px] text-muted flex items-center justify-between">
              <span>支持鼠标按住左侧 ⋮⋮ 拖拽排序，或点「置顶」一键设为 #1 主选模型</span>
              <span className="font-mono">共 {activeList.length} 个备选</span>
            </div>

            {/* Priority Queue */}
            <div className="space-y-1.5 max-h-[480px] overflow-y-auto pr-1">
              {activeList.length === 0 ? (
                <div className="py-12 text-center soft-panel rounded-2xl text-xs text-muted">
                  当前槽位未单独指定模型，运行时将自动回退至{" "}
                  <code className="font-mono text-main">default</code> 槽位
                </div>
              ) : filteredActiveList.length === 0 ? (
                <div className="py-10 text-center soft-panel rounded-2xl text-xs text-muted">
                  没有匹配筛选词的模型
                </div>
              ) : (
                filteredActiveList.map(({ mid, index }) => {
                  const meta = modelMetaMap.get(mid);
                  const isFirst = index === 0;
                  const isOver = dragOverIdx === index && dragIdx !== null && dragIdx !== index;
                  return (
                    <div
                      key={mid}
                      draggable={!slotSearch.trim()}
                      onDragStart={() => setDragIdx(index)}
                      onDragOver={(e) => {
                        e.preventDefault();
                        setDragOverIdx(index);
                      }}
                      onDragLeave={() => setDragOverIdx(null)}
                      onDrop={() => handleDrop(index)}
                      onDragEnd={() => {
                        setDragIdx(null);
                        setDragOverIdx(null);
                      }}
                      className={`flex items-center justify-between gap-2.5 px-3 py-2.5 rounded-xl transition border ${
                        isFirst ? "soft-panel" : "themed-input"
                      } ${isOver ? "ring-2 ring-sky-400" : ""}`}
                      style={isFirst ? { borderColor: "var(--accent-border)" } : undefined}
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        {!slotSearch.trim() && (
                          <GripVertical className="w-3.5 h-3.5 text-muted cursor-grab shrink-0" />
                        )}
                        <span
                          className={`text-[11px] font-mono px-2 py-0.5 rounded-md shrink-0 font-semibold ${
                            isFirst ? "accent-btn" : "soft-panel text-muted"
                          }`}
                        >
                          {isFirst ? "#1 主选" : `#${index + 1}`}
                        </span>
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="text-xs font-mono font-semibold text-main truncate">
                              {mid}
                            </span>
                            {renderHealthBadge(mid)}
                          </div>
                          {meta && (
                            <div className="text-[10px] text-muted truncate mt-0.5">
                              {meta.model}
                              {meta.provider ? ` · ${meta.provider}` : ""}
                              {meta.purposes?.length
                                ? ` · ${meta.purposes.map((p) => PURPOSE_LABELS[p] || p).join(", ")}`
                                : ""}
                            </div>
                          )}
                        </div>
                      </div>

                      <div className="flex items-center gap-1 shrink-0">
                        {meta && (
                          <button
                            onClick={() => setEditingModel(meta)}
                            className="p-1.5 rounded-lg text-muted hover:text-main"
                            title="编辑此模型配置"
                          >
                            <Pencil className="w-3.5 h-3.5" />
                          </button>
                        )}
                        {!isFirst && (
                          <button
                            onClick={() => pinToTop(index)}
                            className="px-2 py-1 rounded-lg text-[11px] soft-panel text-sub hover:text-main flex items-center gap-1"
                            title="一键置顶为 #1 主选"
                          >
                            <ArrowUpToLine className="w-3 h-3" />
                            置顶
                          </button>
                        )}
                        <button
                          onClick={() => moveModel(index, -1)}
                          disabled={index === 0}
                          className="p-1.5 rounded-lg hover:opacity-80 disabled:opacity-25 text-muted"
                          title="上移一位"
                        >
                          <ArrowUp className="w-3.5 h-3.5" />
                        </button>
                        <button
                          onClick={() => moveModel(index, 1)}
                          disabled={index === activeList.length - 1}
                          className="p-1.5 rounded-lg hover:opacity-80 disabled:opacity-25 text-muted"
                          title="下移一位"
                        >
                          <ArrowDown className="w-3.5 h-3.5" />
                        </button>
                        <button
                          onClick={() => removeModel(mid)}
                          className="p-1.5 rounded-lg text-rose-400 hover:bg-rose-500/10"
                          title="从此槽位移除"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}

      {/* Sub-tab 2: Configured Models Directory (Full CRUD) */}
      {subTab === "catalog" && (
        <div className="glass-card rounded-2xl overflow-hidden">
          <div className="px-5 py-3.5 border-b themed-divider flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-main">
              <Sparkles className="w-4 h-4" style={{ color: "var(--accent-2)" }} />
              全部已配置模型（{filteredCatalogModels.length} / {catalog?.models?.length || 0}）
            </div>
            <div className="relative w-64">
              <Search className="w-3.5 h-3.5 text-muted absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                value={catalogSearch}
                onChange={(e) => setCatalogSearch(e.target.value)}
                placeholder="搜索模型 ID / 提供商 / 地址..."
                className="w-full themed-input rounded-xl pl-8 pr-3 py-1.5 text-xs"
              />
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="text-muted border-b themed-divider">
                <tr>
                  <th className="py-2.5 px-4">模型 ID</th>
                  <th className="py-2.5 px-3">上游模型名</th>
                  <th className="py-2.5 px-3">提供商</th>
                  <th className="py-2.5 px-3">能力标签</th>
                  <th className="py-2.5 px-3">Base URL</th>
                  <th className="py-2.5 px-3">健康</th>
                  <th className="py-2.5 px-3">Key</th>
                  <th className="py-2.5 px-4 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y themed-divider">
                {filteredCatalogModels.map((m) => (
                  <tr key={m.id} className="themed-row">
                    <td className="py-2.5 px-4 font-mono font-semibold text-main whitespace-nowrap">
                      {m.id}
                      {m.api_style && (
                        <span className="ml-1.5 px-1.5 py-0.5 rounded text-[9px] soft-panel text-muted font-normal">
                          {m.api_style}
                        </span>
                      )}
                    </td>
                    <td
                      className="py-2.5 px-3 font-mono text-sub max-w-[200px] truncate"
                      title={m.model}
                    >
                      {m.model}
                    </td>
                    <td className="py-2.5 px-3 text-muted whitespace-nowrap">
                      {m.provider || "—"}
                    </td>
                    <td className="py-2.5 px-3">
                      <div className="flex flex-wrap gap-1">
                        {(m.purposes || []).length > 0 ? (
                          (m.purposes || []).map((p) => (
                            <span key={p} className="px-1.5 py-0.5 rounded text-[10px] accent-pill">
                              {PURPOSE_LABELS[p] || p}
                            </span>
                          ))
                        ) : (
                          <span className="text-muted">-</span>
                        )}
                      </div>
                    </td>
                    <td
                      className="py-2.5 px-3 font-mono text-[11px] text-muted max-w-[200px] truncate"
                      title={m.base_url || ""}
                    >
                      {m.base_url || "（继承提供商）"}
                    </td>
                    <td className="py-2.5 px-3">{renderHealthBadge(m.id)}</td>
                    <td className="py-2.5 px-3 whitespace-nowrap">
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] border ${
                          m.has_api_key ? "badge-ok" : "badge-warn"
                        }`}
                      >
                        {m.has_api_key ? "已配置" : m.provider ? "继承/未设" : "未设置"}
                      </span>
                    </td>
                    <td className="py-2.5 px-4 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          onClick={() => setEditingModel(m)}
                          className="px-2.5 py-1 rounded-lg text-[11px] soft-panel text-sub hover:text-main inline-flex items-center gap-1"
                        >
                          <Pencil className="w-3 h-3" />
                          编辑
                        </button>
                        <button
                          onClick={() => handleDeleteModel(m)}
                          className="px-2 py-1 rounded-lg text-[11px] text-rose-400 hover:bg-rose-500/10 inline-flex items-center gap-1"
                        >
                          <Trash2 className="w-3 h-3" />
                          删除
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {filteredCatalogModels.length === 0 && (
                  <tr>
                    <td colSpan={8} className="py-10 text-center text-xs text-muted">
                      没有匹配的模型，点击右上角「添加模型」创建新的模型配置
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Sub-tab 3: Providers Management */}
      {subTab === "providers" && (
        <div className="glass-card rounded-2xl overflow-hidden">
          <div className="px-5 py-3.5 border-b themed-divider flex items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-main">
              <Building2 className="w-4 h-4" style={{ color: "var(--accent-2)" }} />
              共享 API 提供商（{catalog?.providers?.length || 0}）
            </div>
            <span className="text-[11px] text-muted">
              多个模型可共用同一个提供商的 Base URL 与 API Key
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="text-muted border-b themed-divider">
                <tr>
                  <th className="py-2.5 px-4">提供商名称</th>
                  <th className="py-2.5 px-3">Base URL</th>
                  <th className="py-2.5 px-3">API Key</th>
                  <th className="py-2.5 px-3">关联模型</th>
                  <th className="py-2.5 px-3">备注</th>
                  <th className="py-2.5 px-4 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y themed-divider">
                {(catalog?.providers || []).map((p) => (
                  <tr key={p.id} className="themed-row">
                    <td className="py-2.5 px-4 font-mono font-semibold text-main">{p.id}</td>
                    <td
                      className="py-2.5 px-3 font-mono text-[11px] text-sub max-w-[260px] truncate"
                      title={p.base_url || ""}
                    >
                      {p.base_url || "—"}
                    </td>
                    <td className="py-2.5 px-3">
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] border ${
                          p.has_api_key ? "badge-ok" : "badge-warn"
                        }`}
                      >
                        {p.has_api_key ? "已配置" : "未设置"}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 font-mono text-muted">
                      {providerUsageMap.get(p.id) || 0} 个
                    </td>
                    <td className="py-2.5 px-3 text-muted max-w-[180px] truncate">
                      {p.notes || "—"}
                    </td>
                    <td className="py-2.5 px-4 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          onClick={() => setEditingProvider(p)}
                          className="px-2.5 py-1 rounded-lg text-[11px] soft-panel text-sub hover:text-main inline-flex items-center gap-1"
                        >
                          <Pencil className="w-3 h-3" />
                          编辑
                        </button>
                        <button
                          onClick={() => handleDeleteProvider(p)}
                          className="px-2 py-1 rounded-lg text-[11px] text-rose-400 hover:bg-rose-500/10 inline-flex items-center gap-1"
                        >
                          <Trash2 className="w-3 h-3" />
                          删除
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {(catalog?.providers || []).length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-10 text-center text-xs text-muted">
                      还没有配置共享提供商，点击右上角「添加提供商」新建
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Modals */}
      {editingModel !== undefined && (
        <ModelEditorModal
          initial={editingModel}
          providers={catalog?.providers || []}
          purposeOptions={catalog?.purpose_options}
          onClose={() => setEditingModel(undefined)}
          onSaved={(data, message) => {
            syncCatalog(data);
            setEditingModel(undefined);
            setMsgTone("ok");
            setMsg(message);
            onOverviewRefresh();
          }}
        />
      )}

      {editingProvider !== undefined && (
        <ProviderEditorModal
          initial={editingProvider}
          onClose={() => setEditingProvider(undefined)}
          onSaved={(data, message) => {
            syncCatalog(data);
            setEditingProvider(undefined);
            setMsgTone("ok");
            setMsg(message);
            onOverviewRefresh();
          }}
        />
      )}
    </div>
  );
};
