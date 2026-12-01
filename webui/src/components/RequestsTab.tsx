import React, { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { api, type RecentEventRow } from "../api";

interface Props {
  filters: { days: string; model: string; task_type: string };
  refreshSeq: number;
}

export const RequestsTab: React.FC<Props> = ({ filters, refreshSeq }) => {
  const [items, setItems] = useState<RecentEventRow[]>([]);
  const [onlyFailed, setOnlyFailed] = useState(false);
  const [q, setQ] = useState("");

  useEffect(() => {
    api
      .recent({ ...filters, limit: 200 })
      .then((res) => setItems(res.items || []))
      .catch(() => {});
  }, [filters.days, filters.model, filters.task_type, refreshSeq]);

  const filtered = items.filter((r) => {
    if (onlyFailed && r.success === 1) return false;
    if (q.trim()) {
      const hay = `${r.model_key} ${r.caller} ${r.transport} ${r.error}`.toLowerCase();
      return hay.includes(q.trim().toLowerCase());
    }
    return true;
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="relative w-72">
          <Search className="w-4 h-4 text-muted absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜索模型 / 调用来源 / 报错关键词"
            className="w-full themed-input rounded-xl pl-9 pr-3 py-2 text-xs"
          />
        </div>
        <label className="flex items-center gap-2 text-xs text-sub cursor-pointer">
          <input
            type="checkbox"
            checked={onlyFailed}
            onChange={(e) => setOnlyFailed(e.target.checked)}
            className="rounded accent-sky-500"
          />
          仅看失败请求
        </label>
      </div>

      <div className="glass-card rounded-2xl overflow-x-auto">
        <table className="w-full text-xs text-left">
          <thead className="text-muted border-b themed-divider">
            <tr>
              <th className="py-3 px-4">时间</th>
              <th className="py-3 px-3">状态</th>
              <th className="py-3 px-3">模型</th>
              <th className="py-3 px-3">协议</th>
              <th className="py-3 px-3">调用来源</th>
              <th className="py-3 px-3 text-right">输入 (缓存)</th>
              <th className="py-3 px-3 text-right">推理 / 输出</th>
              <th className="py-3 px-3 text-right">总 Token</th>
              <th className="py-3 px-3 text-right">耗时</th>
              <th className="py-3 px-4">错误详情</th>
            </tr>
          </thead>
          <tbody className="divide-y themed-divider">
            {filtered.map((r) => (
              <tr key={r.id} className="themed-row">
                <td className="py-2.5 px-4 font-mono text-muted whitespace-nowrap">
                  {new Date(r.ts * 1000).toLocaleString("zh-CN", { hour12: false })}
                </td>
                <td className="py-2.5 px-3">
                  <span
                    className={`px-2 py-0.5 rounded-md text-[10px] font-semibold border ${
                      r.success ? "badge-ok" : "badge-err"
                    }`}
                  >
                    {r.success ? "OK" : "FAIL"}
                  </span>
                </td>
                <td className="py-2.5 px-3 font-medium text-main">{r.model_key}</td>
                <td className="py-2.5 px-3 text-muted">{r.transport}</td>
                <td className="py-2.5 px-3 font-mono" style={{ color: "var(--accent)" }}>
                  {r.caller}
                </td>
                <td className="py-2.5 px-3 text-right font-mono text-sub">
                  {r.prompt_tokens.toLocaleString()}{" "}
                  <span className="text-amber-500">({r.cached_tokens.toLocaleString()})</span>
                </td>
                <td className="py-2.5 px-3 text-right font-mono text-sub">
                  <span className="text-violet-400">{r.reasoning_tokens}</span> /{" "}
                  {r.completion_tokens}
                </td>
                <td className="py-2.5 px-3 text-right font-mono font-semibold text-main">
                  {r.total_tokens.toLocaleString()}
                </td>
                <td className="py-2.5 px-3 text-right font-mono text-muted">
                  {r.duration_ms}ms
                </td>
                <td className="py-2.5 px-4 text-rose-400 max-w-xs truncate" title={r.error}>
                  {r.error || "-"}
                </td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={10} className="py-10 text-center text-muted">
                  暂无匹配请求记录
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};
