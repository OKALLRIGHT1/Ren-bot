import React, { useEffect, useState } from "react";
import {
  Activity,
  BellOff,
  Bell,
  Brain,
  CheckCircle2,
  Coins,
  Cpu,
  Heart,
  HeartPulse,
  Layers,
  MessageCircle,
  Puzzle,
  Sparkles,
  Volume2,
  VolumeX,
  Zap,
  AlertTriangle,
  ArrowRight,
  Clock,
} from "lucide-react";
import {
  api,
  fmtCompact,
  fmtCurrencyMap,
  fmtUptime,
  type CharacterBadgeData,
  type MonitorOverview,
} from "../api";
import type { ThemeSpec } from "../themes";
import { CharacterBadge } from "./CharacterBadge";
import { TrafficChart } from "./TrafficChart";
import { HealthTimeline } from "./HealthTimeline";

interface Props {
  overview: MonitorOverview;
  charBadge?: CharacterBadgeData | null;
  rangeLabel: string;
  theme: ThemeSpec;
  onRefresh: () => void;
  onNavigate: (tab: string) => void;
}

const EMOTION_LABELS: Record<string, string> = {
  happy: "愉悦",
  warm: "温暖",
  gentle: "温柔",
  curious: "好奇",
  calm: "平和",
  neutral: "平静",
  think: "轻思",
  sleepy: "犯困",
  concerned: "挂念",
  anxious: "微焦",
  shy: "害羞",
  flustered: "微窘",
  sad: "低落",
};

export const DashboardTab: React.FC<Props> = ({
  overview,
  charBadge,
  rangeLabel,
  theme,
  onRefresh,
  onNavigate,
}) => {
  const { kpi, health, model_health, recent_failures, companion, system } = overview;
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [toast, setToast] = useState("");
  const [desktopTts, setDesktopTts] = useState(false);
  const [qqVoice, setQqVoice] = useState(false);
  const [qqVoiceProb, setQqVoiceProb] = useState(5);

  useEffect(() => {
    let alive = true;
    api
      .getRuntimeStatus()
      .then((res) => {
        if (!alive || !res.ok || !res.data) return;
        const comp = (res.data.companion_state as Record<string, unknown>) || {};
        setDesktopTts(Boolean(comp.tts));
        setQqVoice(Boolean(comp.qq_voice));
        setQqVoiceProb(Number(comp.qq_voice_probability ?? 5));
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [overview]);

  const charName = companion.active_character?.name || "Suzu";
  const currentCostume = companion.active_character?.current_costume || "";
  const userAddress = companion.active_character?.user_address || "Master";
  const mind = companion.mind || {};
  const hb = companion.heartbeat;
  const energyPct = Math.round(Math.max(0, Math.min(1, Number(mind.energy ?? 0.72))) * 100);
  const closenessPct = Math.round(Math.max(0, Math.min(1, Number(mind.closeness ?? 0.65))) * 100);
  const emotionKey = String(mind.emotion || "neutral").toLowerCase();
  const emotionText = EMOTION_LABELS[emotionKey] || emotionKey;
  const healthyCount = health.filter(
    (h) => h.state === "healthy" || h.state === "ok"
  ).length;
  const healthSummaryTooltip = health
    .map((h) => `${h.label}: ${h.state}${h.summary ? ` (${h.summary})` : ""}`)
    .join(" | ");
  const pluginEnabled = companion.plugin_stats?.enabled ?? 0;
  const pluginTotal = companion.plugin_stats?.total ?? 0;

  const runQuickAction = async (
    key: string,
    action: string,
    payload: Record<string, unknown>,
    successMsg: string
  ) => {
    setBusyAction(key);
    try {
      const res = await api.remoteControl(action, payload);
      setToast(res.ok ? res.message || successMsg : `操作失败：${res.error || "未知错误"}`);
      onRefresh();
    } catch {
      setToast("请求失败，请检查后端连接");
    } finally {
      setBusyAction(null);
      window.setTimeout(() => setToast(""), 4000);
    }
  };

  return (
    <div className="space-y-4">
      {toast && (
        <div className="rounded-xl border px-4 py-2.5 text-xs font-medium badge-ok flex items-center justify-between">
          <span>{toast}</span>
          <button onClick={() => setToast("")} className="opacity-70 hover:opacity-100">
            ✕
          </button>
        </div>
      )}

      {/* Companion Hero Banner */}
      <section className="glass-card hero-companion-card rounded-3xl p-5 sm:p-6">
        <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-5">
          <div className="flex items-start gap-4 min-w-0">
            <CharacterBadge badge={charBadge} name={charName} size="lg" />
            <div className="min-w-0 space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-xl font-bold tracking-tight text-main">{charName}</h2>
                {currentCostume && (
                  <span className="px-2.5 py-0.5 rounded-full text-[11px] font-medium soft-panel text-sub">
                    {currentCostume}
                  </span>
                )}
                <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold accent-pill">
                  此刻 · {emotionText}
                </span>
                <span className="px-2.5 py-0.5 rounded-full text-[11px] border badge-ok">
                  相伴 {fmtUptime(system.uptime_sec)}
                </span>
                {companion.dnd_mode && (
                  <span className="px-2.5 py-0.5 rounded-full text-[11px] border badge-warn">
                    🔕 安静免打扰
                  </span>
                )}
              </div>
              <div className="text-xs text-sub leading-relaxed max-w-2xl">
                {mind.daily_scene ? (
                  <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-xl soft-panel text-main">
                    <Sparkles className="w-3.5 h-3.5 shrink-0" style={{ color: "var(--accent)" }} />
                    <span>今日小日常：「{mind.daily_scene}」</span>
                  </span>
                ) : mind.inner_note ? (
                  `「${mind.inner_note}」`
                ) : (
                  `正静静陪在 ${userAddress} 身边 · 今日已主动问候 ${hb.proactive_count_today}/${hb.daily_cap} 次，${pluginEnabled}/${pluginTotal} 项能力就绪。`
                )}
              </div>

              {/* Affective mini bars */}
              <div className="flex flex-wrap items-center gap-5 pt-1">
                <div className="flex items-center gap-2 text-[11px]">
                  <span className="text-muted">精力</span>
                  <div className="w-24 h-1.5 rounded-full soft-panel overflow-hidden">
                    <div
                      className="h-full rounded-full"
                      style={{ width: `${energyPct}%`, background: "var(--accent-2)" }}
                    />
                  </div>
                  <span className="font-mono text-main">{energyPct}%</span>
                </div>
                <div className="flex items-center gap-2 text-[11px]">
                  <span className="text-muted">亲密感</span>
                  <div className="w-24 h-1.5 rounded-full soft-panel overflow-hidden">
                    <div
                      className="h-full rounded-full"
                      style={{ width: `${closenessPct}%`, background: "var(--accent)" }}
                    />
                  </div>
                  <span className="font-mono text-main">{closenessPct}%</span>
                </div>
                <div
                  className="text-[11px] text-muted cursor-help"
                  title={healthSummaryTooltip}
                >
                  健康组件{" "}
                  <span
                    className={`font-mono font-semibold ${
                      healthyCount === health.length ? "text-emerald-500" : "text-amber-500"
                    }`}
                  >
                    {healthyCount}/{health.length}
                  </span>
                </div>
              </div>
            </div>
          </div>

          {/* Quick Control Pills */}
          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              disabled={busyAction !== null}
              onClick={async () => {
                setBusyAction("tts");
                try {
                  const next = !desktopTts;
                  const res = await api.runCompanionAction({ action: "tts", enabled: next });
                  if (res.ok) {
                    setDesktopTts(next);
                    setToast(next ? "🔊 已开启桌面 Live2D 语音" : "🔇 已静音桌面 Live2D 语音（不影响 QQ 语音）");
                    onRefresh();
                  } else {
                    setToast(`操作失败：${res.error || "未知错误"}`);
                  }
                } finally {
                  setBusyAction(null);
                  window.setTimeout(() => setToast(""), 4000);
                }
              }}
              className={`flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold border transition ${
                desktopTts ? "badge-ok" : "soft-panel text-sub hover:text-main"
              }`}
              title="仅控制本地 Live2D 桌宠语音播报，与 QQ 线上语音独立"
            >
              {desktopTts ? <Volume2 className="w-3.5 h-3.5" /> : <VolumeX className="w-3.5 h-3.5" />}
              {desktopTts ? "桌面语音：开" : "桌面语音：关"}
            </button>

            <button
              disabled={busyAction !== null}
              onClick={async () => {
                setBusyAction("qq_voice");
                try {
                  const next = !qqVoice;
                  const res = await api.runCompanionAction({ action: "qq_voice", enabled: next });
                  if (res.ok) {
                    setQqVoice(next);
                    setToast(res.message || (next ? "🐧 已开启 QQ 线上语音回复" : "🐧 已关闭 QQ 线上语音回复"));
                    onRefresh();
                  } else {
                    setToast(`操作失败：${res.error || "未知错误"}`);
                  }
                } finally {
                  setBusyAction(null);
                  window.setTimeout(() => setToast(""), 4000);
                }
              }}
              className={`flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold border transition ${
                qqVoice ? "badge-ok" : "soft-panel text-sub hover:text-main"
              }`}
              title="独立控制 QQ 线上语音回复（不受桌面静音影响）"
            >
              <MessageCircle className="w-3.5 h-3.5" />
              {qqVoice ? `QQ 语音：开 (${qqVoiceProb}%)` : "QQ 语音：关"}
            </button>

            <button
              disabled={busyAction !== null}
              onClick={() =>
                runQuickAction(
                  "dnd",
                  "set_dnd",
                  { enabled: !companion.dnd_mode },
                  companion.dnd_mode ? "已关闭免打扰" : "已开启免打扰"
                )
              }
              className={`flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold border transition ${
                companion.dnd_mode ? "badge-warn" : "soft-panel text-sub hover:text-main"
              }`}
            >
              {companion.dnd_mode ? <BellOff className="w-3.5 h-3.5" /> : <Bell className="w-3.5 h-3.5" />}
              {companion.dnd_mode ? "免打扰：开" : "免打扰：关"}
            </button>

            <button
              disabled={busyAction !== null}
              onClick={() =>
                runQuickAction(
                  "hb",
                  "update_heartbeat",
                  { heartbeat_enabled: !hb.enabled },
                  hb.enabled ? "已暂停主动心跳" : "已开启主动心跳"
                )
              }
              className={`flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold border transition ${
                hb.enabled ? "badge-ok" : "soft-panel text-muted hover:text-main"
              }`}
            >
              <HeartPulse className="w-3.5 h-3.5" />
              {hb.enabled ? "主动心跳：开" : "主动心跳：关"}
            </button>

            <button
              disabled={busyAction !== null}
              onClick={() =>
                runQuickAction(
                  "eval",
                  "trigger_heartbeat",
                  {},
                  "✨ 已触发一次主动心跳评估"
                )
              }
              className="flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold accent-btn shadow-md hover:opacity-90 transition disabled:opacity-50"
            >
              <Sparkles className="w-3.5 h-3.5" />
              {busyAction === "eval" ? "评估中..." : "立即评估心跳"}
            </button>
          </div>
        </div>
      </section>

      {/* KPI Strip (6 Cards) */}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        <div className="glass-card rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-muted">
            <span>请求数（{rangeLabel}）</span>
            <Activity className="w-3.5 h-3.5" style={{ color: "var(--accent)" }} />
          </div>
          <div className="text-2xl font-bold text-main mt-2">{kpi.calls.toLocaleString()}</div>
          <div className="text-[11px] text-muted mt-1">
            成功率 {(kpi.success_rate * 100).toFixed(1)}% · 失败 {kpi.fail_calls}
          </div>
        </div>

        <div className="glass-card rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-muted">
            <span>近 30m 吞吐</span>
            <Zap className="w-3.5 h-3.5" style={{ color: "var(--accent-2)" }} />
          </div>
          <div className="text-2xl font-bold text-main mt-2">{fmtCompact(kpi.tpm_30m)}</div>
          <div className="text-[11px] text-muted mt-1">
            TPM · RPM {kpi.rpm_30m.toFixed(1)} ({kpi.calls_30m} 次)
          </div>
        </div>

        <div className="glass-card rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-muted">
            <span>KV 缓存命中</span>
            <Layers className="w-3.5 h-3.5 text-amber-400" />
          </div>
          <div className="text-2xl font-bold text-main mt-2">
            {(kpi.cache_hit_rate * 100).toFixed(1)}%
          </div>
          <div className="text-[11px] text-muted mt-1">
            命中 {fmtCompact(kpi.cached_tokens)} / 输入 {fmtCompact(kpi.prompt_tokens)}
          </div>
        </div>

        <div className="glass-card rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-muted">
            <span>估算成本</span>
            <Coins className="w-3.5 h-3.5 text-amber-400" />
          </div>
          <div className="text-xl font-bold text-main mt-2 truncate">
            {fmtCurrencyMap(kpi.cost_by_currency)}
          </div>
          <div className="text-[11px] text-muted mt-1">
            总 Token {fmtCompact(kpi.total_tokens)}
          </div>
        </div>

        <div className="glass-card rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs text-muted">
            <span>平均延迟</span>
            <Clock className="w-3.5 h-3.5 text-violet-400" />
          </div>
          <div className="text-2xl font-bold text-main mt-2">
            {(kpi.avg_duration_ms / 1000).toFixed(2)}s
          </div>
          <div className="text-[11px] text-muted mt-1">
            已配模型 {system.configured_model_count} 个
          </div>
        </div>

        <button
          onClick={() => onNavigate("plugins")}
          className="glass-card rounded-2xl p-4 text-left hover:opacity-95 transition group"
        >
          <div className="flex items-center justify-between text-xs text-muted">
            <span>能力插件</span>
            <Puzzle className="w-3.5 h-3.5" style={{ color: "var(--accent)" }} />
          </div>
          <div className="text-2xl font-bold text-main mt-2">
            {pluginEnabled}
            <span className="text-sm font-normal text-muted"> / {pluginTotal}</span>
          </div>
          <div className="text-[11px] mt-1 flex items-center gap-1" style={{ color: "var(--accent)" }}>
            管理与热重载 <ArrowRight className="w-3 h-3 group-hover:translate-x-0.5 transition" />
          </div>
        </button>
      </div>

      {/* Middle Bento: Left Observability (7 cols) · Right Companion & Memory (5 cols) */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        <div className="xl:col-span-7 space-y-4">
          <TrafficChart data={overview.traffic_series} rangeLabel={rangeLabel} theme={theme} />
          <HealthTimeline timeline={overview.health_timeline} />
        </div>

        <div className="xl:col-span-5 space-y-4">
          {/* Open Loops */}
          <div className="glass-card rounded-2xl p-4">
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-main">
                <Heart className="w-4 h-4 text-rose-400" />
                心头挂念清单 (Open Loops)
              </div>
              <button
                onClick={() => onNavigate("heartbeat")}
                className="text-[11px] hover:underline"
                style={{ color: "var(--accent)" }}
              >
                配置心跳 →
              </button>
            </div>
            <div className="space-y-2 max-h-40 overflow-y-auto pr-1">
              {companion.open_loops.length === 0 ? (
                <div className="text-xs text-muted py-4 text-center soft-panel rounded-xl">
                  暂无未了结的挂念事项 · {charName} 很安心
                </div>
              ) : (
                companion.open_loops.map((lp) => (
                  <div
                    key={lp.id}
                    className="flex items-center justify-between gap-2 px-3 py-2 rounded-xl soft-panel text-xs"
                  >
                    <span className="text-main truncate">{lp.topic}</span>
                    <span className="text-[10px] text-muted shrink-0">
                      {lp.emotion_tone} · 已问 {lp.notified_count} 次
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* L1 Core Memory Preview */}
          <div className="glass-card rounded-2xl p-4">
            <div className="flex items-center justify-between mb-2.5">
              <div className="flex items-center gap-2 text-sm font-semibold text-main">
                <Brain className="w-4 h-4" style={{ color: "var(--accent-2)" }} />
                L1 核心记忆块快照
              </div>
              <span className="text-[10px] text-muted">始终常驻上下文前缀</span>
            </div>
            <pre className="soft-panel rounded-xl p-3 text-[11px] leading-relaxed text-sub whitespace-pre-wrap max-h-36 overflow-y-auto font-sans">
              {companion.core_memory_preview?.trim() ||
                "（尚未生成核心记忆快照，与角色对话或运行 Sleep-Time 巩固后将自动填充）"}
            </pre>
          </div>

          {/* Model Channel Health */}
          <div className="glass-card rounded-2xl p-4">
            <div className="flex items-center justify-between mb-2.5">
              <div className="flex items-center gap-2 text-sm font-semibold text-main">
                <Cpu className="w-4 h-4" style={{ color: "var(--accent)" }} />
                模型渠道健康与冷却
              </div>
              <button
                onClick={() => onNavigate("models")}
                className="text-[11px] hover:underline"
                style={{ color: "var(--accent)" }}
              >
                5 槽位路由 →
              </button>
            </div>
            <div className="space-y-1.5 max-h-40 overflow-y-auto pr-1">
              {model_health.length === 0 ? (
                <div className="text-xs text-muted py-4 text-center">暂无已配置模型</div>
              ) : (
                model_health.slice(0, 6).map((m) => (
                  <div
                    key={m.model_key}
                    className="flex items-center justify-between px-3 py-2 rounded-xl soft-panel text-xs"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span
                        className={`w-2 h-2 rounded-full shrink-0 ${
                          m.status === "healthy"
                            ? "bg-emerald-400"
                            : m.status === "cooldown"
                            ? "bg-amber-400 animate-pulse"
                            : "bg-rose-500"
                        }`}
                      />
                      <span className="text-main truncate font-medium">{m.model_key}</span>
                    </div>
                    <span className="text-[11px] font-mono text-muted shrink-0">
                      {m.cooldown_remaining_sec > 0
                        ? `冷却 ${m.cooldown_remaining_sec}s`
                        : m.calls > 0
                        ? `${(m.success_rate * 100).toFixed(0)}% · ${m.avg_duration_ms}ms`
                        : "待命"}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Bottom Health / Recent Failures Bar */}
      {recent_failures.length === 0 ? (
        <div className="glass-card rounded-2xl px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-xs text-main">
            <CheckCircle2 className="w-4 h-4 text-emerald-400" />
            <span className="font-semibold">运行健康</span>
            <span className="text-muted">
              当前时间范围内无失败模型调用 · {health.map((h) => `${h.label}:${h.summary}`).join(" · ")}
            </span>
          </div>
          <button
            onClick={() => onNavigate("usage")}
            className="text-xs font-medium hover:underline"
            style={{ color: "var(--accent)" }}
          >
            查看详细 Token 构成与账单 →
          </button>
        </div>
      ) : (
        <div className="glass-card rounded-2xl p-4">
          <div className="flex items-center justify-between mb-2.5">
            <div className="flex items-center gap-2 text-sm font-semibold text-main">
              <AlertTriangle className="w-4 h-4 text-rose-400" />
              最近失败请求（{recent_failures.length}）
            </div>
            <button
              onClick={() => onNavigate("requests")}
              className="text-xs hover:underline"
              style={{ color: "var(--accent)" }}
            >
              查看全部请求明细 →
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
            {recent_failures.slice(0, 4).map((f) => (
              <div key={f.id} className="soft-panel rounded-xl px-3 py-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-main">{f.model_key}</span>
                  <span className="text-[11px] text-muted font-mono">
                    {new Date(f.ts * 1000).toLocaleTimeString("zh-CN", { hour12: false })} ·{" "}
                    {f.duration_ms}ms
                  </span>
                </div>
                <div className="text-[11px] text-rose-400 truncate mt-0.5" title={f.error}>
                  {f.caller} · {f.error || "unknown error"}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
