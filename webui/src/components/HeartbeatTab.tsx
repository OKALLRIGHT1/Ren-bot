import React, { useEffect, useState } from "react";
import {
  Bell,
  BellOff,
  Heart,
  HeartPulse,
  Moon,
  Save,
  Sparkles,
  RefreshCw,
} from "lucide-react";
import { api, type MonitorOverview } from "../api";

interface Props {
  overview: MonitorOverview;
  onRefresh: () => void;
}

export const HeartbeatTab: React.FC<Props> = ({ overview, onRefresh }) => {
  const { companion } = overview;
  const hb = companion.heartbeat;
  const mind = companion.mind || {};

  const [form, setForm] = useState({
    heartbeat_enabled: hb.enabled,
    heartbeat_desktop_enabled: hb.desktop_enabled,
    heartbeat_qq_fallback_enabled: hb.qq_fallback_enabled,
    heartbeat_away_minutes: hb.away_minutes,
    heartbeat_interval_minutes: hb.interval_minutes,
    heartbeat_daily_cap: hb.daily_cap,
    heartbeat_min_cooldown_minutes: hb.min_cooldown_minutes ?? 90,
    heartbeat_quiet_hours_enabled: hb.quiet_hours_enabled,
    heartbeat_quiet_start_hour: hb.quiet_start_hour,
    heartbeat_quiet_end_hour: hb.quiet_end_hour,
    sleep_time_consolidation_enabled: hb.sleep_time_consolidation_enabled,
  });

  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");

  useEffect(() => {
    setForm({
      heartbeat_enabled: hb.enabled,
      heartbeat_desktop_enabled: hb.desktop_enabled,
      heartbeat_qq_fallback_enabled: hb.qq_fallback_enabled,
      heartbeat_away_minutes: hb.away_minutes,
      heartbeat_interval_minutes: hb.interval_minutes,
      heartbeat_daily_cap: hb.daily_cap,
      heartbeat_min_cooldown_minutes: hb.min_cooldown_minutes ?? 90,
      heartbeat_quiet_hours_enabled: hb.quiet_hours_enabled,
      heartbeat_quiet_start_hour: hb.quiet_start_hour,
      heartbeat_quiet_end_hour: hb.quiet_end_hour,
      sleep_time_consolidation_enabled: hb.sleep_time_consolidation_enabled,
    });
  }, [overview.generated_at]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setMsg("");
    try {
      const res = await api.remoteControl("update_heartbeat", {
        ...form,
        heartbeat_qq_owner_id: "",
      });
      setMsg(res.ok ? "✅ 主动陪伴与心跳策略已保存并热生效" : `保存失败：${res.error || "未知错误"}`);
      onRefresh();
    } finally {
      setSaving(false);
    }
  };

  const runAction = async (key: string, action: string, payload: Record<string, unknown>, okText: string) => {
    setBusy(key);
    setMsg("");
    try {
      const res = await api.remoteControl(action, payload);
      setMsg(res.ok ? res.message || okText : `执行失败：${res.error || "未知错误"}`);
      onRefresh();
    } finally {
      setBusy("");
    }
  };

  const gauges = [
    { label: "情绪效价 (Valence)", val: ((Number(mind.valence ?? 0) + 1) / 2) * 100, raw: Number(mind.valence ?? 0).toFixed(2) },
    { label: "唤醒度 (Arousal)", val: Number(mind.arousal ?? 0.4) * 100, raw: Number(mind.arousal ?? 0.4).toFixed(2) },
    { label: "精力值 (Energy)", val: Number(mind.energy ?? 0.72) * 100, raw: `${Math.round(Number(mind.energy ?? 0.72) * 100)}%` },
    { label: "亲密感 (Closeness)", val: Number(mind.closeness ?? 0.65) * 100, raw: `${Math.round(Number(mind.closeness ?? 0.65) * 100)}%` },
  ];

  return (
    <div className="space-y-4">
      {msg && (
        <div className="rounded-xl border px-4 py-2.5 text-xs font-medium badge-ok">
          {msg}
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        {/* Left: Full Heartbeat Config Form */}
        <form onSubmit={handleSave} className="xl:col-span-7 glass-card rounded-2xl p-5 space-y-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-main">
              <HeartPulse className="w-4 h-4" style={{ color: "var(--accent)" }} />
              主动陪伴与心跳策略（Heartbeat Engine）
            </div>
            <span className="text-[11px] text-muted">
              今日已触发 <strong className="text-main">{hb.proactive_count_today}</strong> / {hb.daily_cap} 次
            </span>
          </div>

          {/* Toggle switches */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {[
              {
                key: "heartbeat_enabled" as const,
                title: "启用主动心跳总开关",
                desc: "按周期自主评估是否需要主动关心 Master",
              },
              {
                key: "heartbeat_desktop_enabled" as const,
                title: "电脑前桌面主动冒泡",
                desc: "你在电脑前时直接通过桌面气泡/语音轻声打招呼",
              },
              {
                key: "heartbeat_qq_fallback_enabled" as const,
                title: "离席自动转 QQ 私聊",
                desc: "超过离席阈值未操作电脑时，改用 QQ 联系 Master",
              },
              {
                key: "sleep_time_consolidation_enabled" as const,
                title: "Sleep-Time 记忆整理",
                desc: "长时段空闲后后台沉淀 L1 核心记忆与挂念事项",
              },
            ].map((item) => (
              <label
                key={item.key}
                className="soft-panel rounded-xl p-3.5 flex items-start justify-between gap-3 cursor-pointer"
              >
                <div>
                  <div className="text-xs font-semibold text-main">{item.title}</div>
                  <div className="text-[11px] text-muted mt-0.5 leading-snug">{item.desc}</div>
                </div>
                <input
                  type="checkbox"
                  checked={form[item.key]}
                  onChange={(e) => setForm((f) => ({ ...f, [item.key]: e.target.checked }))}
                  className="mt-0.5 w-4 h-4 accent-sky-500"
                />
              </label>
            ))}
          </div>

          {/* Numeric Parameters */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <label className="space-y-1">
              <span className="text-[11px] text-muted block">心跳周期（分钟）</span>
              <input
                type="number"
                min={5}
                max={360}
                value={form.heartbeat_interval_minutes}
                onChange={(e) =>
                  setForm((f) => ({ ...f, heartbeat_interval_minutes: Number(e.target.value) || 30 }))
                }
                className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-[11px] text-muted block">离席转 QQ（分钟）</span>
              <input
                type="number"
                min={5}
                max={480}
                value={form.heartbeat_away_minutes}
                onChange={(e) =>
                  setForm((f) => ({ ...f, heartbeat_away_minutes: Number(e.target.value) || 30 }))
                }
                className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-[11px] text-muted block">每日主动上限</span>
              <input
                type="number"
                min={0}
                max={50}
                value={form.heartbeat_daily_cap}
                onChange={(e) =>
                  setForm((f) => ({ ...f, heartbeat_daily_cap: Number(e.target.value) || 0 }))
                }
                className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-[11px] text-muted block">最小冷却（分钟）</span>
              <input
                type="number"
                min={5}
                max={720}
                value={form.heartbeat_min_cooldown_minutes}
                onChange={(e) =>
                  setForm((f) => ({
                    ...f,
                    heartbeat_min_cooldown_minutes: Number(e.target.value) || 90,
                  }))
                }
                className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono"
              />
            </label>
          </div>

          {/* QQ owner (single source of truth from QQ settings) + Quiet Hours */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="soft-panel rounded-xl p-3 space-y-1.5 flex flex-col justify-between">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-medium text-muted">
                  Master QQ 号（离席触达目标）
                </span>
                <span className="text-[10px] px-2 py-0.5 rounded-full border badge-ok">
                  自动同步自 QQ 配置
                </span>
              </div>
              <div className="text-sm font-mono font-semibold text-main">
                {hb.qq_owner_id || "未在 QQ 网关中配置"}
              </div>
              <div className="text-[10px] text-muted">
                全局唯一 Master QQ，如需修改请前往桌面设置中的 QQ 网关页。
              </div>
            </div>

            <div className="soft-panel rounded-xl p-3 space-y-2">
              <label className="flex items-center justify-between text-xs font-medium text-main cursor-pointer">
                <span className="flex items-center gap-1.5">
                  <Moon className="w-3.5 h-3.5 text-indigo-400" />
                  夜间勿扰时段
                </span>
                <input
                  type="checkbox"
                  checked={form.heartbeat_quiet_hours_enabled}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, heartbeat_quiet_hours_enabled: e.target.checked }))
                  }
                  className="w-4 h-4 accent-sky-500"
                />
              </label>
              <div className="flex items-center gap-2 text-xs text-muted">
                <input
                  type="number"
                  min={0}
                  max={23}
                  value={form.heartbeat_quiet_start_hour}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, heartbeat_quiet_start_hour: Number(e.target.value) }))
                  }
                  className="w-16 themed-input rounded-lg px-2 py-1 text-xs font-mono text-center"
                />
                <span>:00 至</span>
                <input
                  type="number"
                  min={0}
                  max={23}
                  value={form.heartbeat_quiet_end_hour}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, heartbeat_quiet_end_hour: Number(e.target.value) }))
                  }
                  className="w-16 themed-input rounded-lg px-2 py-1 text-xs font-mono text-center"
                />
                <span>:00</span>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t themed-divider">
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy !== ""}
                onClick={() =>
                  runAction(
                    "dnd",
                    "set_dnd",
                    { enabled: !companion.dnd_mode },
                    companion.dnd_mode ? "已关闭免打扰" : "已开启免打扰"
                  )
                }
                className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs soft-panel text-sub hover:text-main"
              >
                {companion.dnd_mode ? <BellOff className="w-3.5 h-3.5" /> : <Bell className="w-3.5 h-3.5" />}
                {companion.dnd_mode ? "关闭免打扰" : "开启免打扰"}
              </button>
              <button
                type="button"
                disabled={busy !== ""}
                onClick={() =>
                  runAction("eval", "trigger_heartbeat", {}, "✨ 已触发一次心跳评估")
                }
                className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs accent-pill font-medium"
              >
                <Sparkles className="w-3.5 h-3.5" />
                {busy === "eval" ? "评估中..." : "立即评估心跳"}
              </button>
              <button
                type="button"
                disabled={busy !== ""}
                onClick={() =>
                  runAction("sleep", "trigger_sleep_consolidation", {}, "🌙 已后台触发记忆整理")
                }
                className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs soft-panel text-sub hover:text-main"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${busy === "sleep" ? "animate-spin" : ""}`} />
                立即整理记忆
              </button>
            </div>

            <button
              type="submit"
              disabled={saving}
              className="flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold accent-btn shadow-md hover:opacity-90 transition disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              {saving ? "保存中..." : "保存心跳策略"}
            </button>
          </div>
        </form>

        {/* Right: CompanionMind + Open Loops */}
        <div className="xl:col-span-5 space-y-4">
          <div className="glass-card rounded-2xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-semibold text-main">
                <Heart className="w-4 h-4 text-rose-400" />
                连续情感内驱状态（CompanionMind）
              </div>
              <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold accent-pill">
                {mind.emotion || "neutral"}
              </span>
            </div>

            <div className="space-y-3">
              {gauges.map((g) => (
                <div key={g.label} className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="text-sub">{g.label}</span>
                    <span className="font-mono text-main font-semibold">{g.raw}</span>
                  </div>
                  <div className="h-2 rounded-full soft-panel overflow-hidden">
                    <div
                      className="h-full rounded-full transition-all duration-300"
                      style={{
                        width: `${Math.max(4, Math.min(100, g.val))}%`,
                        background: "linear-gradient(90deg, var(--accent), var(--accent-2))",
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>

            {mind.inner_note && (
              <div className="soft-panel rounded-xl p-3 text-xs text-sub leading-relaxed">
                <span className="text-muted text-[11px] block mb-1">内心独白</span>
                「{mind.inner_note}」
              </div>
            )}
          </div>

          <div className="glass-card rounded-2xl p-5 space-y-3">
            <div className="text-sm font-semibold text-main">
              待跟进心头挂念（{companion.open_loops.length}）
            </div>
            <div className="space-y-2 max-h-60 overflow-y-auto">
              {companion.open_loops.length === 0 ? (
                <div className="text-xs text-muted py-6 text-center soft-panel rounded-xl">
                  暂无挂念事项
                </div>
              ) : (
                companion.open_loops.map((lp) => (
                  <div
                    key={lp.id}
                    className="soft-panel rounded-xl px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs"
                  >
                    <span className="text-main">{lp.topic}</span>
                    <span className="text-[11px] text-muted shrink-0">
                      {lp.emotion_tone} · 已提及 {lp.notified_count} 次
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
