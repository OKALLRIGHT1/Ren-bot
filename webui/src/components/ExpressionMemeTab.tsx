import React, { useCallback, useEffect, useState } from "react";
import { Image, RefreshCw, Search, Smile, Trash2, X } from "lucide-react";
import { api } from "../api";

type SubView = "expression" | "meme";

export const ExpressionMemeTab: React.FC = () => {
  const [sub, setSub] = useState<SubView>("meme");
  const [loading, setLoading] = useState(false);
  const [patterns, setPatterns] = useState<Array<Record<string, unknown>>>([]);
  const [memes, setMemes] = useState<Array<Record<string, unknown>>>([]);
  const [memeStats, setMemeStats] = useState<Record<string, unknown>>({});
  const [query, setQuery] = useState("");
  const [previewMeme, setPreviewMeme] = useState<Record<string, unknown> | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      if (sub === "expression") {
        const res = await api.listExpressionLibrary();
        if (res.ok && res.data) {
          setPatterns(Array.isArray(res.data.patterns) ? (res.data.patterns as Array<Record<string, unknown>>) : []);
        }
      } else {
        const res = await api.listMemePack();
        if (res.ok && res.data) {
          setMemes(Array.isArray(res.data.assets) ? (res.data.assets as Array<Record<string, unknown>>) : []);
          setMemeStats((res.data.stats as Record<string, unknown>) || {});
        }
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [sub]);

  useEffect(() => {
    void load();
  }, [load]);

  const filteredMemes = memes.filter((m) => {
    const q = query.trim().toLowerCase();
    if (!q) return true;
    const hay = [
      String(m.description || ""),
      String(m.emotion || ""),
      String(m.file_name || ""),
      Array.isArray(m.tags) ? (m.tags as string[]).join(" ") : "",
    ]
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex gap-1.5">
          <button
            onClick={() => setSub("meme")}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium ${
              sub === "meme" ? "text-white" : "soft-panel text-sub hover:text-main"
            }`}
            style={sub === "meme" ? { background: "var(--accent)" } : undefined}
          >
            <Image className="w-3.5 h-3.5" />
            表情包库
          </button>
          <button
            onClick={() => setSub("expression")}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium ${
              sub === "expression" ? "text-white" : "soft-panel text-sub hover:text-main"
            }`}
            style={sub === "expression" ? { background: "var(--accent)" } : undefined}
          >
            <Smile className="w-3.5 h-3.5" />
            语言表达习惯库
          </button>
        </div>
        <button onClick={() => void load()} className="p-2 rounded-xl soft-panel text-sub hover:text-main">
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
        </button>
      </div>

      {notice && <div className="rounded-xl border px-4 py-2 text-xs badge-ok">{notice}</div>}
      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-400">
          {error}
        </div>
      )}

      {sub === "expression" && (
        <div className="glass-card rounded-2xl p-5 space-y-3">
          <div className="text-xs font-semibold text-main">表达习惯条目（{patterns.length} 条）</div>
          {patterns.length === 0 ? (
            <div className="py-12 text-center text-xs text-muted">暂无表达习惯条目</div>
          ) : (
            <div className="space-y-2 max-h-[540px] overflow-y-auto pr-1">
              {patterns.map((p, idx) => {
                const pid = String(p.id || idx);
                const enabled = p.enabled !== false;
                return (
                  <div key={pid} className="soft-panel rounded-xl p-3 flex items-center justify-between gap-3 text-xs">
                    <div className="min-w-0 space-y-0.5">
                      <div className="font-semibold text-main truncate">
                        {String(p.situation || p.trigger || p.title || pid)}
                      </div>
                      <div className="text-sub break-words">{String(p.style || p.expression || p.content || "")}</div>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <input
                        type="checkbox"
                        checked={enabled}
                        onChange={async (e) => {
                          await api.toggleExpressionItem(pid, e.target.checked);
                          setNotice("已更新启用状态");
                          void load();
                        }}
                      />
                      <button
                        onClick={async () => {
                          await api.deleteExpressionItem(pid);
                          void load();
                        }}
                        className="p-1 text-muted hover:text-rose-400"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {sub === "meme" && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div className="glass-card rounded-2xl p-4">
              <div className="text-[11px] text-muted">总计</div>
              <div className="text-xl font-bold text-main mt-1">{String(memeStats.total ?? memes.length)}</div>
            </div>
            <div className="glass-card rounded-2xl p-4">
              <div className="text-[11px] text-muted">已启用</div>
              <div className="text-xl font-bold text-main mt-1">{String(memeStats.enabled ?? 0)}</div>
            </div>
            <div className="glass-card rounded-2xl p-4">
              <div className="text-[11px] text-muted">已禁用</div>
              <div className="text-xl font-bold text-main mt-1">{String(memeStats.banned ?? 0)}</div>
            </div>
            <div className="glass-card rounded-2xl p-4">
              <div className="text-[11px] text-muted">累计使用</div>
              <div className="text-xl font-bold text-main mt-1">{String(memeStats.usage_count ?? 0)}</div>
            </div>
          </div>

          <div className="glass-card rounded-2xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-semibold text-main">
                表情包图库（{filteredMemes.length} / {memes.length}）
              </div>
              <div className="relative w-64 max-w-full">
                <Search className="w-3.5 h-3.5 text-muted absolute left-3 top-2.5" />
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="搜索描述、情绪或标签..."
                  className="w-full pl-8 pr-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
                />
              </div>
            </div>

            {filteredMemes.length === 0 ? (
              <div className="py-12 text-center text-xs text-muted">暂无表情包资产</div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3 max-h-[620px] overflow-y-auto pr-1">
                {filteredMemes.map((m, idx) => {
                  const mid = String(m.id || idx);
                  const enabled = m.enabled !== false && !m.banned;
                  const tags = Array.isArray(m.tags) ? (m.tags as string[]) : [];
                  const imgUrl = `/gui/meme-pack/file?id=${encodeURIComponent(mid)}`;
                  return (
                    <div
                      key={mid}
                      className={`soft-panel rounded-2xl overflow-hidden flex flex-col border transition ${
                        enabled ? "border-transparent" : "opacity-60 border-rose-500/30"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => setPreviewMeme(m)}
                        className="relative w-full h-44 bg-black/15 flex items-center justify-center overflow-hidden group"
                        title="点击查看大图"
                      >
                        <img
                          src={imgUrl}
                          alt={String(m.description || m.file_name || mid)}
                          loading="lazy"
                          className="max-w-full max-h-full object-contain transition-transform duration-200 group-hover:scale-105"
                        />
                        {Boolean(m.emotion) && (
                          <span className="absolute top-2 left-2 px-2 py-0.5 rounded-md text-[10px] font-medium bg-black/60 text-white backdrop-blur-sm">
                            {String(m.emotion)}
                          </span>
                        )}
                      </button>

                      <div className="p-3 flex-1 flex flex-col justify-between gap-2 text-xs">
                        <div className="space-y-1.5">
                          <div className="text-main line-clamp-2 leading-relaxed">
                            {String(m.description || m.file_name || `表情 #${mid}`)}
                          </div>
                          {tags.length > 0 && (
                            <div className="flex flex-wrap gap-1">
                              {tags.slice(0, 5).map((t) => (
                                <span
                                  key={t}
                                  className="px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-400 text-[10px]"
                                >
                                  #{t}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>

                        <div className="flex items-center justify-between pt-2 border-t border-white/10 text-[11px] text-muted">
                          <span>使用 {String(m.usage_count ?? 0)} 次</span>
                          <div className="flex items-center gap-2">
                            <label className="inline-flex items-center gap-1 cursor-pointer">
                              <input
                                type="checkbox"
                                checked={enabled}
                                onChange={async (e) => {
                                  await api.toggleMemeItem(mid, e.target.checked);
                                  setNotice(e.target.checked ? "已启用表情包" : "已禁用表情包");
                                  void load();
                                }}
                              />
                              <span>{enabled ? "启用" : "禁用"}</span>
                            </label>
                            <button
                              onClick={async () => {
                                if (!window.confirm("确认删除该表情包？")) return;
                                await api.deleteMemeItem(mid);
                                void load();
                              }}
                              className="p-1 text-muted hover:text-rose-400"
                              title="删除"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {previewMeme && (
        <div
          className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setPreviewMeme(null)}
        >
          <div
            className="glass-card rounded-2xl max-w-xl w-full p-4 space-y-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between text-xs font-semibold text-main">
              <span className="truncate">
                {String(previewMeme.emotion || "表情包预览")} · #{String(previewMeme.id || "")}
              </span>
              <button
                onClick={() => setPreviewMeme(null)}
                className="p-1 rounded-lg soft-panel text-sub hover:text-main"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="rounded-xl bg-black/20 flex items-center justify-center max-h-[60vh] overflow-hidden p-2">
              <img
                src={`/gui/meme-pack/file?id=${encodeURIComponent(String(previewMeme.id || ""))}`}
                alt={String(previewMeme.description || "")}
                className="max-w-full max-h-[56vh] object-contain"
              />
            </div>
            <div className="text-xs text-main leading-relaxed">
              {String(previewMeme.description || previewMeme.file_name || "")}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
