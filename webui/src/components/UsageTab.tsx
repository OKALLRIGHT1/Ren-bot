import React, { useEffect, useState } from "react";
import { Save, Trash2 } from "lucide-react";
import { api, fmtCompact, fmtCurrencyMap, type MonitorOverview, type PricingRow } from "../api";

interface Props {
  overview: MonitorOverview;
  onRefresh: () => void;
}

export const UsageTab: React.FC<Props> = ({ overview, onRefresh }) => {
  const [subTab, setSubTab] = useState<"models" | "callers" | "days" | "pricing">("models");
  const [pricing, setPricing] = useState<PricingRow[]>([]);
  const [msg, setMsg] = useState("");
  const { token_breakdown } = overview;

  useEffect(() => {
    api
      .getPricing()
      .then((res) => setPricing(res.items || []))
      .catch(() => {});
  }, [overview.generated_at]);

  const handleSavePricing = async () => {
    const res = await api.savePricing(pricing);
    if (res.ok) {
      setMsg(`✅ 已保存 ${res.saved} 个模型的单价配置并重算费用`);
      onRefresh();
    }
  };

  const handleClear = async () => {
    if (!window.confirm("确定要清空所有历史 Token 消耗记录吗？（模型单价配置会保留）")) return;
    const res = await api.clearUsage();
    if (res.ok) {
      setMsg(`已清空 ${res.removed} 条历史记录`);
      onRefresh();
    }
  };

  const breakdownBars = [
    {
      label: "非缓存输入",
      value: token_breakdown.uncached_input,
      ratio: token_breakdown.ratios.uncached_input,
      color: "bg-sky-400",
    },
    {
      label: "深度推理 (Reasoning)",
      value: token_breakdown.reasoning,
      ratio: token_breakdown.ratios.reasoning,
      color: "bg-violet-400",
    },
    {
      label: "KV 前缀缓存命中",
      value: token_breakdown.cached,
      ratio: token_breakdown.ratios.cached,
      color: "bg-amber-400",
    },
    {
      label: "回复输出",
      value: token_breakdown.output,
      ratio: token_breakdown.ratios.output,
      color: "bg-emerald-400",
    },
  ];

  return (
    <div className="space-y-4">
      {/* 4-Bar Token Breakdown Summary */}
      <div className="glass-card rounded-2xl p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <div className="text-sm font-semibold text-main">Token 构成拆解</div>
          <div className="flex items-center gap-4 text-xs text-muted">
            <span>
              总消耗 <strong className="font-mono text-main">{fmtCompact(token_breakdown.total)}</strong>
            </span>
            <span>
              缓存节省 <strong className="font-mono text-emerald-400">{fmtCurrencyMap(overview.kpi.savings_by_currency)}</strong>
            </span>
          </div>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
          {breakdownBars.map((b) => (
            <div key={b.label} className="soft-panel rounded-xl p-3 space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="text-sub">{b.label}</span>
                <span className="font-mono text-main font-semibold">
                  {fmtCompact(b.value)}{" "}
                  <span className="text-muted font-normal">({(b.ratio * 100).toFixed(1)}%)</span>
                </span>
              </div>
              <div className="h-1.5 rounded-full bg-black/15 dark:bg-white/10 overflow-hidden">
                <div
                  className={`h-full rounded-full ${b.color}`}
                  style={{ width: `${Math.min(100, Math.max(b.value > 0 ? 3 : 0, b.ratio * 100))}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Sub-tabs & Actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1.5 soft-panel rounded-xl p-1">
          {[
            ["models", "按模型统计"],
            ["callers", "按场景拆账"],
            ["days", "按日趋势"],
            ["pricing", "单价配置"],
          ].map(([id, label]) => (
            <button
              key={id}
              onClick={() => setSubTab(id as typeof subTab)}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-medium transition ${
                subTab === id ? "nav-active" : "nav-idle"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          {msg && <span className="text-xs text-emerald-400">{msg}</span>}
          <button
            onClick={handleClear}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs border badge-err hover:opacity-90 transition"
          >
            <Trash2 className="w-3.5 h-3.5" />
            清空记录
          </button>
        </div>
      </div>

      {subTab === "models" && (
        <div className="glass-card rounded-2xl overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="text-muted border-b themed-divider">
              <tr>
                <th className="py-3 px-4">模型 ID</th>
                <th className="py-3 px-3 text-right">调用</th>
                <th className="py-3 px-3 text-right">成功率</th>
                <th className="py-3 px-3 text-right">输入 Token</th>
                <th className="py-3 px-3 text-right">缓存命中</th>
                <th className="py-3 px-3 text-right">命中率</th>
                <th className="py-3 px-3 text-right">输出 Token</th>
                <th className="py-3 px-3 text-right">总 Token</th>
                <th className="py-3 px-3 text-right">估算费用</th>
                <th className="py-3 px-4 text-right">均耗时</th>
              </tr>
            </thead>
            <tbody className="divide-y themed-divider">
              {overview.by_model.map((r) => (
                <tr key={r.model_key} className="themed-row">
                  <td className="py-2.5 px-4 font-medium text-main">{r.model_key}</td>
                  <td className="py-2.5 px-3 text-right font-mono text-sub">{r.calls.toLocaleString()}</td>
                  <td className="py-2.5 px-3 text-right font-mono text-emerald-500">
                    {(r.success_rate * 100).toFixed(1)}%
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono text-sub">
                    {r.prompt_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono text-amber-500">
                    {r.cached_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono text-amber-500">
                    {(r.cache_hit_rate * 100).toFixed(1)}%
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono text-sub">
                    {r.completion_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono font-semibold text-main">
                    {r.total_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono text-sub">
                    {r.estimated_cost > 0
                      ? fmtCurrencyMap({ [r.currency]: r.estimated_cost })
                      : "-"}
                  </td>
                  <td className="py-2.5 px-4 text-right font-mono text-muted">
                    {r.avg_duration_ms}ms
                  </td>
                </tr>
              ))}
              {overview.by_model.length === 0 && (
                <tr>
                  <td colSpan={10} className="py-10 text-center text-muted">
                    当前筛选条件下暂无数据
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {subTab === "callers" && (
        <div className="glass-card rounded-2xl overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="text-muted border-b themed-divider">
              <tr>
                <th className="py-3 px-4">调用来源</th>
                <th className="py-3 px-3">功能说明</th>
                <th className="py-3 px-3">路由</th>
                <th className="py-3 px-3 text-right">调用</th>
                <th className="py-3 px-3 text-right">输入</th>
                <th className="py-3 px-3 text-right">缓存命中</th>
                <th className="py-3 px-3 text-right">输出</th>
                <th className="py-3 px-3 text-right">总 Token</th>
                <th className="py-3 px-4 text-right">占比</th>
              </tr>
            </thead>
            <tbody className="divide-y themed-divider">
              {overview.by_caller.map((r) => (
                <tr key={`${r.caller}-${r.task_type}`} className="themed-row">
                  <td className="py-2.5 px-4 font-mono" style={{ color: "var(--accent)" }}>
                    {r.caller}
                  </td>
                  <td className="py-2.5 px-3 text-sub">{r.description}</td>
                  <td className="py-2.5 px-3 text-muted">{r.task_type}</td>
                  <td className="py-2.5 px-3 text-right font-mono text-sub">{r.calls}</td>
                  <td className="py-2.5 px-3 text-right font-mono text-sub">
                    {r.prompt_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono text-amber-500">
                    {r.cached_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono text-sub">
                    {r.completion_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono font-semibold text-main">
                    {r.total_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-4 text-right font-mono text-emerald-500">
                    {(r.token_share * 100).toFixed(1)}%
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {subTab === "days" && (
        <div className="glass-card rounded-2xl overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="text-muted border-b themed-divider">
              <tr>
                <th className="py-3 px-4">日期</th>
                <th className="py-3 px-3 text-right">调用</th>
                <th className="py-3 px-3 text-right">输入 Token</th>
                <th className="py-3 px-3 text-right">缓存命中</th>
                <th className="py-3 px-3 text-right">命中率</th>
                <th className="py-3 px-3 text-right">输出 Token</th>
                <th className="py-3 px-3 text-right">总 Token</th>
                <th className="py-3 px-4 text-right">估算费用</th>
              </tr>
            </thead>
            <tbody className="divide-y themed-divider">
              {overview.by_day.map((r) => (
                <tr key={r.day} className="themed-row">
                  <td className="py-2.5 px-4 font-mono text-main">{r.day}</td>
                  <td className="py-2.5 px-3 text-right font-mono text-sub">{r.calls}</td>
                  <td className="py-2.5 px-3 text-right font-mono text-sub">
                    {r.prompt_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono text-amber-500">
                    {r.cached_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono text-amber-500">
                    {(r.cache_hit_rate * 100).toFixed(1)}%
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono text-sub">
                    {r.completion_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono font-semibold text-main">
                    {r.total_tokens.toLocaleString()}
                  </td>
                  <td className="py-2.5 px-4 text-right font-mono text-sub">
                    {fmtCurrencyMap(r.cost_by_currency)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {subTab === "pricing" && (
        <div className="glass-card rounded-2xl p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-muted">
              填写每个模型每 100 万（1M）Token 的单价，保存后所有仪表盘费用与缓存省钱额即时重算。
            </p>
            <button
              onClick={handleSavePricing}
              className="flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold accent-btn hover:opacity-90 transition"
            >
              <Save className="w-3.5 h-3.5" />
              保存单价
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="text-muted border-b themed-divider">
                <tr>
                  <th className="py-2.5 px-3">模型 ID</th>
                  <th className="py-2.5 px-3">输入单价 (/1M)</th>
                  <th className="py-2.5 px-3">缓存命中单价 (/1M)</th>
                  <th className="py-2.5 px-3">输出单价 (/1M)</th>
                  <th className="py-2.5 px-3">币种</th>
                </tr>
              </thead>
              <tbody className="divide-y themed-divider">
                {pricing.map((row, idx) => (
                  <tr key={row.model_key}>
                    <td className="py-2 px-3 font-medium text-main">{row.model_key}</td>
                    {(["input_per_1m", "cached_input_per_1m", "output_per_1m"] as const).map(
                      (field) => (
                        <td key={field} className="py-2 px-3">
                          <input
                            type="number"
                            step="0.01"
                            min="0"
                            value={row[field]}
                            onChange={(e) => {
                              const next = [...pricing];
                              next[idx] = { ...row, [field]: Number(e.target.value) || 0 };
                              setPricing(next);
                            }}
                            className="w-28 themed-input rounded-lg px-2.5 py-1.5 font-mono text-xs"
                          />
                        </td>
                      )
                    )}
                    <td className="py-2 px-3">
                      <select
                        value={row.currency}
                        onChange={(e) => {
                          const next = [...pricing];
                          next[idx] = { ...row, currency: e.target.value };
                          setPricing(next);
                        }}
                        className="themed-input rounded-lg px-2 py-1.5 text-xs"
                      >
                        <option value="CNY">CNY</option>
                        <option value="USD">USD</option>
                        <option value="EUR">EUR</option>
                      </select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
