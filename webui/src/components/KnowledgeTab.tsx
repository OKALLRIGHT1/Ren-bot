import React, { useCallback, useEffect, useState } from "react";
import { BookMarked, FolderPlus, Plus, RefreshCw, Search, Trash2 } from "lucide-react";
import { api } from "../api";

export const KnowledgeTab: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const [dirs, setDirs] = useState<string[]>([]);
  const [stats, setStats] = useState<Record<string, unknown>>({});
  const [newDir, setNewDir] = useState("");
  const [docTitle, setDocTitle] = useState("");
  const [docContent, setDocContent] = useState("");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.getKnowledge();
      if (!res.ok) throw new Error(res.error || "加载知识库失败");
      const d = res.data || {};
      setDirs(Array.isArray(d.dirs) ? (d.dirs as string[]) : []);
      setStats((d.stats as Record<string, unknown>) || {});
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleAddDir = async () => {
    const trimmed = newDir.trim();
    if (!trimmed) return;
    const next = Array.from(new Set([...dirs, trimmed]));
    const res = await api.saveKnowledgeDirs(next);
    if (res.ok) {
      setNewDir("");
      setNotice("✅ 知识目录已保存");
      void load();
    } else {
      setError(res.error || "保存目录失败");
    }
  };

  const handleRemoveDir = async (target: string) => {
    const next = dirs.filter((d) => d !== target);
    const res = await api.saveKnowledgeDirs(next);
    if (res.ok) {
      setNotice("已移除目录");
      void load();
    }
  };

  const handleCreateDoc = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!docContent.trim()) return;
    setNotice("");
    setError("");
    const res = await api.createKnowledgeDoc({
      title: docTitle.trim() || "未命名文档",
      content: docContent.trim(),
      learn: true,
    });
    if (res.ok) {
      setDocTitle("");
      setDocContent("");
      setNotice("✅ 文档已创建并提交学习");
      void load();
    } else {
      setError(`创建失败：${res.error || "未知错误"}`);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setError("");
    const res = await api.searchKnowledge(query.trim(), 8);
    if (res.ok) {
      const d = res.data || {};
      const list = Array.isArray(d.results)
        ? d.results
        : Array.isArray(d.hits)
          ? d.hits
          : Array.isArray(d.items)
            ? d.items
            : [];
      setHits(list as Array<Record<string, unknown>>);
    } else {
      setError(`检索失败：${res.error || "未知错误"}`);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm font-semibold text-main">
          <BookMarked className="w-4 h-4" style={{ color: "var(--accent)" }} />
          知识库管理与语义检索
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={async () => {
              const res = await api.importKnowledge({});
              setNotice(res.ok ? "✅ 已触发知识目录扫描导入" : `导入失败：${res.error || ""}`);
              void load();
            }}
            className="px-3 py-1.5 rounded-xl soft-panel text-xs text-main"
          >
            扫描导入
          </button>
          <button
            onClick={async () => {
              const res = await api.rebuildKnowledge();
              setNotice(res.ok ? "✅ 已触发知识库重建" : `重建失败：${res.error || ""}`);
              void load();
            }}
            className="px-3 py-1.5 rounded-xl soft-panel text-xs text-main"
          >
            重建索引
          </button>
          <button
            onClick={() => void load()}
            className="p-2 rounded-xl soft-panel text-sub hover:text-main"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {notice && <div className="rounded-xl border px-4 py-2 text-xs badge-ok">{notice}</div>}
      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-400">
          {error}
        </div>
      )}

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <div className="glass-card rounded-2xl p-4">
          <div className="text-[11px] text-muted">知识分块数</div>
          <div className="text-xl font-bold text-main mt-1">{String(stats.chunk_count ?? 0)}</div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-[11px] text-muted">集合名称</div>
          <div className="text-xs font-semibold text-main mt-2 truncate">{String(stats.collection_name || "-")}</div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-[11px] text-muted">向量库状态</div>
          <div className="text-xs font-semibold text-main mt-2">
            {stats.available ? "✅ 可用" : "⚠️ 不可用"}
          </div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-[11px] text-muted">知识目录数</div>
          <div className="text-xl font-bold text-main mt-1">{dirs.length}</div>
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        <div className="xl:col-span-6 space-y-4">
          <div className="glass-card rounded-2xl p-5 space-y-3">
            <div className="text-xs font-semibold text-main flex items-center gap-1.5">
              <FolderPlus className="w-4 h-4" style={{ color: "var(--accent)" }} />
              托管知识目录
            </div>
            <div className="flex gap-2">
              <input
                value={newDir}
                onChange={(e) => setNewDir(e.target.value)}
                placeholder="输入大脑本机目录路径，例如 C:\Suzu\live2d-llm\knowledge_docs"
                className="flex-1 px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
              />
              <button
                onClick={() => void handleAddDir()}
                className="px-3 py-1.5 rounded-xl text-xs font-semibold text-white"
                style={{ background: "var(--accent)" }}
              >
                添加
              </button>
            </div>
            {dirs.length === 0 ? (
              <div className="text-xs text-muted py-4 text-center">暂未添加知识目录</div>
            ) : (
              <div className="space-y-1.5">
                {dirs.map((d) => (
                  <div key={d} className="soft-panel rounded-xl px-3 py-2 flex items-center justify-between gap-2 text-xs">
                    <span className="truncate text-main font-mono">{d}</span>
                    <button onClick={() => void handleRemoveDir(d)} className="text-muted hover:text-rose-400">
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <form onSubmit={handleCreateDoc} className="glass-card rounded-2xl p-5 space-y-3">
            <div className="text-xs font-semibold text-main flex items-center gap-1.5">
              <Plus className="w-4 h-4" style={{ color: "var(--accent)" }} />
              快速新建知识文档并学习
            </div>
            <input
              value={docTitle}
              onChange={(e) => setDocTitle(e.target.value)}
              placeholder="文档标题（如：项目设定 / 常用备忘）"
              className="w-full px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
            />
            <textarea
              rows={5}
              value={docContent}
              onChange={(e) => setDocContent(e.target.value)}
              placeholder="粘贴 Markdown / 纯文本知识内容..."
              className="w-full px-3 py-2 rounded-xl soft-panel text-xs text-main outline-none"
            />
            <button
              type="submit"
              className="px-4 py-2 rounded-xl text-xs font-semibold text-white"
              style={{ background: "var(--accent)" }}
            >
              创建并入库
            </button>
          </form>
        </div>

        <div className="xl:col-span-6 glass-card rounded-2xl p-5 space-y-3">
          <div className="text-xs font-semibold text-main flex items-center gap-1.5">
            <Search className="w-4 h-4" style={{ color: "var(--accent)" }} />
            知识库语义召回测试
          </div>
          <form onSubmit={handleSearch} className="flex gap-2">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="输入问题测试召回效果..."
              className="flex-1 px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
            />
            <button
              type="submit"
              className="px-4 py-1.5 rounded-xl text-xs font-semibold text-white"
              style={{ background: "var(--accent)" }}
            >
              检索
            </button>
          </form>
          {hits.length === 0 ? (
            <div className="py-12 text-center text-xs text-muted">输入关键词查看知识切片召回结果</div>
          ) : (
            <div className="space-y-2 max-h-[460px] overflow-y-auto pr-1">
              {hits.map((h, idx) => (
                <div key={idx} className="soft-panel rounded-xl p-3 space-y-1">
                  <div className="text-[11px] text-muted flex items-center justify-between">
                    <span className="truncate">{String(h.source || h.file || h.title || `切片 #${idx + 1}`)}</span>
                    {h.score !== undefined && <span>score={Number(h.score).toFixed(3)}</span>}
                  </div>
                  <div className="text-xs text-main whitespace-pre-wrap break-words">
                    {String(h.text || h.content || h.document || "")}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
