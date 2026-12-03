import React, { useState } from "react";
import { ChevronDown } from "lucide-react";
import type { GachaAccountAnalysis, GachaBanner } from "../api";

const bannerKey = (b: GachaBanner) => JSON.stringify([b.kind, b.id, b.version]);

function BannerCard({ banner, rarity, kind }: { banner: GachaBanner; rarity: string; kind: string }) {
  const hits = banner.events.filter(item => item.is_up === true).length;
  const unknown = banner.events.filter(item => item.is_up == null).length;
  const unit = banner.kind === "weapon" ? "件" : "抽";
  const result = hits ? `已获得 UP ×${hits}` : unknown ? `${unknown} 条 UP 待确认` : "已收录记录未见 UP";
  return (
    <details className="glass-card rounded-2xl group">
      <summary className="cursor-pointer list-none p-4 flex items-center gap-3">
        <div className="min-w-0 flex-1">
          <div className="text-[11px] text-muted">{kind}{banner.version && ` · 第 ${banner.version} 期`}</div>
          <h4 className="text-sm font-bold text-main mt-1 break-words">{banner.name}</h4>
          <div className="mt-1 text-xs text-sub">{banner.total} {unit} · {rarity} ×{banner.events.length}
            {banner.free > 0 && ` · 含免费 ${banner.free} 抽`}</div>
          {banner.target && <div className="text-xs text-sub mt-1">指定 UP · {banner.target}</div>}
        </div>
        {banner.has_up && <span className={`rounded-lg px-2 py-1 text-[11px] ${hits ? "badge-ok" : "soft-panel text-sub"}`}>{result}</span>}
        <ChevronDown className="w-4 h-4 text-muted shrink-0 group-open:rotate-180" />
      </summary>
      <div className="border-t px-4 pb-3" style={{ borderColor: "var(--border)" }}>
        {banner.events.length === 0 ? <p className="py-3 text-xs text-muted">本期没有收录到 {rarity}。</p> :
          banner.events.map(item => (
            <div key={item.id} className="flex items-center gap-3 text-xs py-2">
              <time className="text-muted tabular-nums">{item.time?.slice(0, 10) || "日期未知"}</time>
              <strong className="flex-1 text-main">{item.name}</strong>
              {banner.has_up && <span className="text-sub">{item.is_up == null ? "UP 待确认" : item.is_up ? "UP" : "非 UP"}</span>}
              <span className="text-sub tabular-nums">{item.is_free ? "免费寻访" : item.interval_known ? `间隔 ${item.count} ${unit}` : `收录 ${item.count} ${unit}`}</span>
            </div>
          ))}
      </div>
    </details>
  );
}

export function BannerReport({ analysis }: { analysis: GachaAccountAnalysis }) {
  const [kind, setKind] = useState("");
  const [byPeriod, setByPeriod] = useState(false);
  const [period, setPeriod] = useState("");
  const banners = analysis.banners || [];
  const labels = new Map(analysis.pools.map(pool => [pool.base_type || pool.gacha_type, pool.short]));
  const kinds = [...new Set(banners.map(banner => banner.kind))];
  const filtered = banners.filter(b => !kind || b.kind === kind);
  const selected = filtered.find(b => bannerKey(b) === period) || filtered[0];
  const shown = byPeriod && selected ? [selected] : filtered;
  const total = shown.reduce((sum, b) => sum + b.total, 0);
  const events = shown.flatMap(b => b.events);
  const hits = events.filter(e => e.is_up === true).length;
  const unit = shown.length && shown.every(b => b.kind === "weapon") ? "件" : "次";
  const metrics = [[`收录${analysis.game === "hsr" ? "跃迁" : "寻访与申领"}`, `${total} ${unit}`],
    [`${analysis.top_rarity_label} 出货`, `${events.length}`], ["获得 UP", `${hits}`]];
  return (
    <section className="space-y-3" aria-label="分期抽卡战报">
      <header className="glass-card rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div><h3 className="text-lg font-bold text-main">{analysis.nickname || analysis.masked_uid} 的抽卡战报</h3>
            <div className="text-xs text-muted mt-1">最近更新 {analysis.updated_at || "未知"}</div></div>
          <div className="soft-panel rounded-xl p-1 flex gap-1">
            <button aria-pressed={!byPeriod} onClick={() => setByPeriod(false)}
              className={`px-3 py-1.5 rounded-lg text-xs ${!byPeriod ? "accent-btn" : "text-sub"}`}>全部已收录</button>
            <button aria-pressed={byPeriod} onClick={() => setByPeriod(true)}
              className={`px-3 py-1.5 rounded-lg text-xs ${byPeriod ? "accent-btn" : "text-sub"}`}>分期查看</button>
          </div>
        </div>
        <div className="flex flex-wrap gap-2 items-center">
          <label className="text-xs text-sub">卡池类型 <select value={kind} onChange={e => setKind(e.target.value)}
            className="themed-input rounded-lg px-2 py-1 text-xs ml-1">
            <option value="">所有类型</option>{kinds.map(k => <option key={k} value={k}>{labels.get(k) || k}</option>)}
          </select></label>
          {byPeriod && selected && <label className="text-xs text-sub">期数 <select className="themed-input rounded-lg px-2 py-1 text-xs max-w-52"
            value={bannerKey(selected)} onChange={e => setPeriod(e.target.value)}>
            {filtered.map(b => <option key={bannerKey(b)} value={bannerKey(b)}>{b.name}{b.version && ` #${b.version}`}</option>)}
          </select></label>}
          {!byPeriod && !kind && <span className="text-xs text-sub">账号评价 · {analysis.luck_label}</span>}
        </div>
        <div className="grid grid-cols-3 gap-2">
          {metrics.map(([title, value]) => <div key={title} className="soft-panel rounded-xl px-3 py-3">
            <div className="text-[11px] text-sub">{title}</div><strong className="text-xl text-main tabular-nums">{value}</strong></div>)}
        </div>
        {!kind && !byPeriod && kinds.length > 1 && <div className="space-y-1.5">
          {kinds.map(k => {
            const pulls = banners.filter(b => b.kind === k).reduce((sum, b) => sum + b.total, 0);
            return <div key={k} className="flex items-center gap-3 text-[11px] text-sub">
              <span className="w-20 truncate">{labels.get(k) || k}</span>
              <div className="h-1 flex-1 rounded bg-white/10 overflow-hidden"><div className="h-full rounded" style={{width: `${100 * pulls / total}%`, background: "var(--accent)"}} /></div>
              <span className="w-12 text-right tabular-nums">{pulls} {k === "weapon" ? "件" : "抽"}</span></div>;
          })}
        </div>}
      </header>
      {shown.map(b => <BannerCard key={bannerKey(b)} banner={b} kind={labels.get(b.kind) || b.kind} rarity={analysis.top_rarity_label} />)}
    </section>
  );
}
