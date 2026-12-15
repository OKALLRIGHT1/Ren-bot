import React, { useCallback, useEffect, useState } from "react";
import {
  Brain,
  Cpu,
  Database,
  History,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
} from "lucide-react";
import { api } from "../api";

type SubView = "core" | "transcript" | "vector" | "episodes";

export const MemoryTab: React.FC = () => {
  const [sub, setSub] = useState<SubView>("core");
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  // Core memory state
  const [records, setRecords] = useState<Array<Record<string, unknown>>>([]);
  const [categories, setCategories] = useState<string[]>([]);
  const [persons, setPersons] = useState<string[]>([]);
  const [selectedCategory, setSelectedCategory] = useState("all");
  const [selectedPerson, setSelectedPerson] = useState("");
  const [keyword, setKeyword] = useState("");
  const [newContent, setNewContent] = useState("");
  const [newCategory, setNewCategory] = useState("preferences");
  const [newPerson, setNewPerson] = useState("owner");

  // Transcript state
  const [rows, setRows] = useState<Array<Record<string, unknown>>>([]);

  // Vector & embedding state
  const [vectorStatus, setVectorStatus] = useState<Record<string, unknown> | null>(null);
  const [embedCfg, setEmbedCfg] = useState<Record<string, unknown> | null>(null);
  const [selectedEmbedId, setSelectedEmbedId] = useState("");
  const [testResult, setTestResult] = useState("");

  // Episodes state
  const [episodes, setEpisodes] = useState<Array<Record<string, unknown>>>([]);

  const loadCore = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.listCoreMemory(selectedCategory, selectedPerson, keyword);
      if (!res.ok) throw new Error(res.error || "加载核心记忆失败");
      const d = res.data || {};
      setRecords(Array.isArray(d.records) ? (d.records as Array<Record<string, unknown>>) : []);
      setCategories(
        Array.isArray(d.categories)
          ? (d.categories as Array<unknown>).map((c) =>
              typeof c === "string" ? c : String((c as Record<string, unknown>).id || (c as Record<string, unknown>).name || "")
            ).filter(Boolean)
          : []
      );
      setPersons(
        Array.isArray(d.persons)
          ? (d.persons as Array<unknown>).map((p) =>
              typeof p === "string" ? p : String((p as Record<string, unknown>).id || (p as Record<string, unknown>).person_id || "")
            ).filter(Boolean)
          : []
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [selectedCategory, selectedPerson, keyword]);

  const loadTranscript = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.listTranscript(100);
      if (!res.ok) throw new Error(res.error || "加载对话流水失败");
      setRows(res.data?.rows || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadVector = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [vs, emb] = await Promise.all([api.getMemoryVectorStatus(), api.getMemoryEmbedding()]);
      if (vs.ok) setVectorStatus(vs.data || null);
      if (emb.ok) {
        setEmbedCfg(emb.data || null);
        setSelectedEmbedId(String((emb.data || {}).model_id || ""));
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadEpisodes = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.listMemoryEpisodes(60);
      if (!res.ok) throw new Error(res.error || "加载情景记忆失败");
      setEpisodes(res.data?.episodes || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (sub === "core") void loadCore();
    else if (sub === "transcript") void loadTranscript();
    else if (sub === "vector") void loadVector();
    else if (sub === "episodes") void loadEpisodes();
  }, [sub, loadCore, loadTranscript, loadVector, loadEpisodes]);

  const handleAddCore = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newContent.trim()) return;
    setNotice("");
    setError("");
    const res = await api.upsertCoreMemory({
      category: newCategory,
      person_id: newPerson || "owner",
      content: newContent.trim(),
    });
    if (res.ok) {
      setNewContent("");
      setNotice("✅ 核心记忆已保存");
      void loadCore();
    } else {
      setError(`保存失败：${res.error || "未知错误"}`);
    }
  };

  const handleDeleteCore = async (rec: Record<string, unknown>) => {
    const id = String(rec.id || rec.record_id || "");
    if (!id) return;
    const res = await api.deleteCoreMemory({ id, record_id: id });
    if (res.ok) {
      setNotice("已删除记忆条目");
      void loadCore();
    } else {
      setError(`删除失败：${res.error || "未知错误"}`);
    }
  };

  const handleSaveEmbed = async () => {
    setNotice("");
    setError("");
    const res = await api.saveMemoryEmbedding({ model_id: selectedEmbedId });
    if (res.ok) {
      setNotice(`✅ 已切换嵌入模型为 ${selectedEmbedId || "默认"}`);
      void loadVector();
    } else {
      setError(`保存失败：${res.error || "未知错误"}`);
    }
  };

  const handleTestEmbed = async () => {
    setTestResult("测试中...");
    const res = await api.testMemoryEmbedding({ model_id: selectedEmbedId });
    if (res.ok) {
      const d = res.data || {};
      setTestResult(
        `✅ 连通正常 · 模型=${String(d.model || selectedEmbedId)} · 维度=${String(d.dimension ?? "-")} · 耗时=${String(d.duration_ms ?? "-")}ms`
      );
    } else {
      setTestResult(`❌ 测试失败：${res.error || "未知错误"}`);
    }
  };

  const handleRebuildVector = async () => {
    setNotice("");
    setError("");
    const res = await api.rebuildMemoryVector();
    if (res.ok) {
      setNotice("✅ 已提交向量索引重建任务");
      void loadVector();
    } else {
      setError(`重建失败：${res.error || "未知错误"}`);
    }
  };

  const candidates = Array.isArray(embedCfg?.candidates)
    ? (embedCfg?.candidates as Array<Record<string, unknown>>)
    : [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1.5">
          {(
            [
              { id: "core", label: "核心记忆块", icon: Brain },
              { id: "transcript", label: "对话流水", icon: History },
              { id: "vector", label: "向量与嵌入模型", icon: Cpu },
              { id: "episodes", label: "情景摘要", icon: Sparkles },
            ] as const
          ).map((item) => {
            const Icon = item.icon;
            const active = sub === item.id;
            return (
              <button
                key={item.id}
                onClick={() => setSub(item.id)}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium transition ${
                  active ? "text-white shadow-sm" : "soft-panel text-sub hover:text-main"
                }`}
                style={active ? { background: "var(--accent)" } : undefined}
              >
                <Icon className="w-3.5 h-3.5" />
                {item.label}
              </button>
            );
          })}
        </div>
        <button
          onClick={() => {
            if (sub === "core") void loadCore();
            else if (sub === "transcript") void loadTranscript();
            else if (sub === "vector") void loadVector();
            else void loadEpisodes();
          }}
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl soft-panel text-xs text-sub hover:text-main"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新
        </button>
      </div>

      {notice && <div className="rounded-xl border px-4 py-2 text-xs badge-ok">{notice}</div>}
      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-400">
          {error}
        </div>
      )}

      {sub === "core" && (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
          <div className="xl:col-span-8 glass-card rounded-2xl p-5 space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative flex-1 min-w-[180px]">
                <Search className="w-3.5 h-3.5 text-muted absolute left-3 top-2.5" />
                <input
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  placeholder="搜索核心记忆内容..."
                  className="w-full pl-8 pr-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
                />
              </div>
              <select
                value={selectedCategory}
                onChange={(e) => setSelectedCategory(e.target.value)}
                className="px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
              >
                <option value="all">全部分类</option>
                {categories.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <select
                value={selectedPerson}
                onChange={(e) => setSelectedPerson(e.target.value)}
                className="px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
              >
                <option value="">全部人物</option>
                {persons.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </div>

            {records.length === 0 ? (
              <div className="py-12 text-center text-xs text-muted">
                暂无匹配的核心记忆（空白测试库迁移真实记忆后将在此显示）
              </div>
            ) : (
              <div className="space-y-2 max-h-[540px] overflow-y-auto pr-1">
                {records.map((rec, idx) => (
                  <div
                    key={String(rec.id || rec.record_id || idx)}
                    className="soft-panel rounded-xl p-3 flex items-start justify-between gap-3"
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
                        <span className="px-2 py-0.5 rounded-md bg-sky-500/15 text-sky-400 font-medium">
                          {String(rec.category || "未分类")}
                        </span>
                        {Boolean(rec.person_id) && <span>人物: {String(rec.person_id)}</span>}
                        {Boolean(rec.updated_at) && <span>{String(rec.updated_at)}</span>}
                      </div>
                      <div className="text-xs text-main whitespace-pre-wrap break-words">
                        {String(rec.content || rec.text || rec.summary || "")}
                      </div>
                    </div>
                    <button
                      onClick={() => void handleDeleteCore(rec)}
                      className="p-1.5 rounded-lg text-muted hover:text-rose-400 transition shrink-0"
                      title="删除"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <form onSubmit={handleAddCore} className="xl:col-span-4 glass-card rounded-2xl p-5 space-y-3 h-fit">
            <div className="flex items-center gap-2 text-sm font-semibold text-main">
              <Plus className="w-4 h-4" style={{ color: "var(--accent)" }} />
              新增核心记忆
            </div>
            <div className="space-y-1">
              <label className="text-[11px] text-muted">分类</label>
              <input
                value={newCategory}
                onChange={(e) => setNewCategory(e.target.value)}
                className="w-full px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
                placeholder="preferences / facts / habits"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[11px] text-muted">归属人物</label>
              <input
                value={newPerson}
                onChange={(e) => setNewPerson(e.target.value)}
                className="w-full px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
                placeholder="owner"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[11px] text-muted">记忆内容</label>
              <textarea
                rows={4}
                value={newContent}
                onChange={(e) => setNewContent(e.target.value)}
                className="w-full px-3 py-2 rounded-xl soft-panel text-xs text-main outline-none"
                placeholder="例如：Master 喜欢晚上下班后听轻音乐..."
              />
            </div>
            <button
              type="submit"
              className="w-full py-2 rounded-xl text-xs font-semibold text-white"
              style={{ background: "var(--accent)" }}
            >
              保存到核心记忆
            </button>
          </form>
        </div>
      )}

      {sub === "transcript" && (
        <div className="glass-card rounded-2xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <div className="text-sm font-semibold text-main">最近对话流水（{rows.length} 条）</div>
            <button
              onClick={async () => {
                if (!window.confirm("确认清空全部对话流水？")) return;
                const res = await api.clearTranscript();
                if (res.ok) {
                  setNotice("已清空对话流水");
                  void loadTranscript();
                }
              }}
              className="px-3 py-1 rounded-lg text-xs text-rose-400 soft-panel hover:bg-rose-500/15"
            >
              清空流水
            </button>
          </div>
          {rows.length === 0 ? (
            <div className="py-10 text-center text-xs text-muted">暂无对话流水</div>
          ) : (
            <div className="space-y-2 max-h-[560px] overflow-y-auto pr-1">
              {rows.map((r, idx) => (
                <div key={String(r.id || idx)} className="soft-panel rounded-xl p-3 flex items-start justify-between gap-3">
                  <div className="min-w-0 space-y-1">
                    <div className="text-[11px] text-muted flex items-center gap-2">
                      <span className="font-semibold text-main">{String(r.role || r.speaker || "unknown")}</span>
                      <span>{String(r.source || r.channel || "")}</span>
                      <span>{String(r.created_at || r.ts || "")}</span>
                    </div>
                    <div className="text-xs text-sub whitespace-pre-wrap break-words">
                      {String(r.content || r.text || "")}
                    </div>
                  </div>
                  {r.id !== undefined && (
                    <button
                      onClick={async () => {
                        await api.deleteTranscriptRow(r.id as string | number);
                        void loadTranscript();
                      }}
                      className="p-1 text-muted hover:text-rose-400 shrink-0"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {sub === "vector" && (
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
          <div className="glass-card rounded-2xl p-5 space-y-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-main">
              <Database className="w-4 h-4" style={{ color: "var(--accent)" }} />
              向量记忆索引状态
            </div>
            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="soft-panel rounded-xl p-3">
                <div className="text-muted text-[11px]">向量条目数</div>
                <div className="text-lg font-bold text-main">{String(vectorStatus?.collection_count ?? 0)}</div>
              </div>
              <div className="soft-panel rounded-xl p-3">
                <div className="text-muted text-[11px]">模型与维度</div>
                <div className="text-sm font-semibold text-main">
                  {String(vectorStatus?.model || "-")} / {String(vectorStatus?.dimension ?? "-")}D
                </div>
              </div>
              <div className="soft-panel rounded-xl p-3">
                <div className="text-muted text-[11px]">索引可用性</div>
                <div className="text-sm font-semibold text-main">
                  {vectorStatus?.available ? "✅ 可用" : "⚠️ 不可用"}
                </div>
              </div>
              <div className="soft-panel rounded-xl p-3">
                <div className="text-muted text-[11px]">需要重建</div>
                <div className="text-sm font-semibold text-main">
                  {vectorStatus?.rebuild_required ? "需要重建" : "正常"}
                </div>
              </div>
            </div>
            <button
              onClick={() => void handleRebuildVector()}
              className="px-4 py-2 rounded-xl text-xs font-semibold text-white"
              style={{ background: "var(--accent)" }}
            >
              重建向量记忆索引
            </button>
          </div>

          <div className="glass-card rounded-2xl p-5 space-y-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-main">
              <Cpu className="w-4 h-4" style={{ color: "var(--accent)" }} />
              嵌入模型选择与测试
            </div>
            <div className="space-y-1">
              <label className="text-[11px] text-muted">当前嵌入模型</label>
              <select
                value={selectedEmbedId}
                onChange={(e) => setSelectedEmbedId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl soft-panel text-xs text-main outline-none"
              >
                <option value="">（使用默认环境变量配置）</option>
                {candidates.map((c, idx) => {
                  const cid = String(c.id || c.model_id || idx);
                  return (
                    <option key={cid} value={cid}>
                      {cid} ({String(c.model || c.provider || "")})
                    </option>
                  );
                })}
              </select>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                onClick={() => void handleSaveEmbed()}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-white"
                style={{ background: "var(--accent)" }}
              >
                保存选择
              </button>
              <button
                onClick={() => void handleTestEmbed()}
                className="px-4 py-2 rounded-xl text-xs font-medium soft-panel text-main"
              >
                连通性与延迟测试
              </button>
            </div>
            {testResult && <div className="soft-panel rounded-xl p-3 text-xs text-main">{testResult}</div>}
          </div>
        </div>
      )}

      {sub === "episodes" && (
        <div className="glass-card rounded-2xl p-5 space-y-3">
          <div className="text-sm font-semibold text-main">情景摘要（{episodes.length} 条）</div>
          {episodes.length === 0 ? (
            <div className="py-10 text-center text-xs text-muted">暂无情景记忆摘要</div>
          ) : (
            <div className="space-y-2 max-h-[560px] overflow-y-auto pr-1">
              {episodes.map((ep, idx) => (
                <div key={String(ep.id || idx)} className="soft-panel rounded-xl p-3 flex items-start justify-between gap-3">
                  <div className="space-y-1 min-w-0">
                    <div className="text-[11px] text-muted">
                      {String(ep.day || ep.created_at || "")} · {String(ep.title || ep.topic || "")}
                    </div>
                    <div className="text-xs text-main whitespace-pre-wrap break-words">
                      {String(ep.summary || ep.content || "")}
                    </div>
                  </div>
                  {ep.id !== undefined && (
                    <button
                      onClick={async () => {
                        await api.deleteMemoryEpisode(ep.id as string | number);
                        void loadEpisodes();
                      }}
                      className="p-1 text-muted hover:text-rose-400 shrink-0"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
