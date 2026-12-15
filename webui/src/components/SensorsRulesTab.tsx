import React, { useCallback, useEffect, useState } from "react";
import { Clock, Cpu, Eye, Mic, Monitor, RefreshCw, Save, Sliders } from "lucide-react";
import { api } from "../api";

type SubView = "sedentary" | "rules" | "asr" | "prompts";

export const SensorsRulesTab: React.FC = () => {
  const [sub, setSub] = useState<SubView>("sedentary");
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  // Sedentary
  const [sed, setSed] = useState<Record<string, unknown>>({});
  const [workSession, setWorkSession] = useState<Record<string, unknown>>({});
  const [deviceRouting, setDeviceRouting] = useState<Record<string, unknown>>({});
  const [metricsPreview, setMetricsPreview] = useState("");
  const [routingBusy, setRoutingBusy] = useState(false);

  // App rules
  const [rules, setRules] = useState<Array<Record<string, unknown>>>([]);
  const [testApp, setTestApp] = useState("");
  const [testRes, setTestRes] = useState("");

  // ASR
  const [asrSettings, setAsrSettings] = useState<Record<string, unknown>>({});
  const [wakeWordsText, setWakeWordsText] = useState("");

  // Prompts
  const [prompts, setPrompts] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      if (sub === "sedentary") {
        const [s, rt] = await Promise.all([api.getSedentary(), api.getRuntimeStatus()]);
        if (s.ok && s.data) setSed(s.data);
        if (rt.ok && rt.data) {
          setWorkSession((rt.data.work_session as Record<string, unknown>) || {});
          setDeviceRouting((rt.data.device_routing as Record<string, unknown>) || {});
        }
      } else if (sub === "rules") {
        const res = await api.getAppRules();
        if (res.ok && res.data) {
          setRules(Array.isArray(res.data.rules) ? (res.data.rules as Array<Record<string, unknown>>) : []);
        }
      } else if (sub === "asr") {
        const res = await api.getAsr();
        if (res.ok && res.data) {
          setAsrSettings((res.data.settings as Record<string, unknown>) || {});
          const ww = res.data.wake_words;
          setWakeWordsText(Array.isArray(ww) ? ww.join(", ") : "");
        }
      } else {
        const res = await api.getSensorPrompts();
        if (res.ok && res.data) {
          const raw = (res.data.prompts as Record<string, unknown>) || {};
          const next: Record<string, string> = {};
          Object.entries(raw).forEach(([k, v]) => {
            next[k] = String(v ?? "");
          });
          setPrompts(next);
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

  const activeSec = Number(workSession.active_seconds || workSession.duration_sec || 0);
  const activeMin = Math.floor(activeSec / 60);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1.5">
          {(
            [
              { id: "sedentary", label: "久坐提醒与计时", icon: Clock },
              { id: "rules", label: "应用分类规则", icon: Sliders },
              { id: "asr", label: "语音识别 (ASR)", icon: Mic },
              { id: "prompts", label: "感知提示词", icon: Eye },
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

      {sub === "sedentary" && (
        <div className="surface-card rounded-2xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Monitor className="w-4 h-4 text-sky-400" />
              <span className="text-sm font-semibold text-main">
                跨机默认电脑（机器数据、控制与截图共用）
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
              <span
                className={`px-2 py-0.5 rounded-full border ${
                  deviceRouting.client_connected
                    ? "badge-ok"
                    : "border-slate-500/30 bg-slate-500/10 text-sub"
                }`}
              >
                主电脑 {String(deviceRouting.client_host || "未连接")}：
                {deviceRouting.client_connected ? "在线" : "离线"}
              </span>
              <span className="px-2 py-0.5 rounded-full border border-slate-500/30 bg-slate-500/10 text-sub">
                小主机：{String(deviceRouting.brain_host || "Brain")}
              </span>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-1.5">
              {(
                [
                  { id: "auto", label: "自动（主电脑在线优先，离线切小主机）" },
                  { id: "client", label: `仅主电脑 (${String(deviceRouting.client_host || "Client")})` },
                  { id: "brain", label: `仅小主机 (${String(deviceRouting.brain_host || "Brain")})` },
                ] as const
              ).map((opt) => {
                const active = String(deviceRouting.default_target || "auto") === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    disabled={routingBusy}
                    onClick={async () => {
                      setRoutingBusy(true);
                      setError("");
                      setNotice("");
                      try {
                        const res = await api.runCompanionAction({
                          action: "device_target",
                          target: opt.id,
                        });
                        if (res.ok) {
                          if (res.data?.device_routing) {
                            setDeviceRouting(res.data.device_routing as Record<string, unknown>);
                          }
                          setNotice(res.message || "默认设备已更新");
                        } else {
                          setError(res.error || "切换默认设备失败");
                        }
                      } catch (e) {
                        setError(e instanceof Error ? e.message : String(e));
                      } finally {
                        setRoutingBusy(false);
                      }
                    }}
                    className={`px-3 py-1.5 rounded-xl text-xs font-medium transition ${
                      active ? "text-white shadow-sm" : "soft-panel text-sub hover:text-main"
                    }`}
                    style={active ? { background: "var(--accent)" } : undefined}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>

            <button
              type="button"
              disabled={routingBusy}
              onClick={async () => {
                setRoutingBusy(true);
                setError("");
                try {
                  const res = await api.runCompanionAction({ action: "device_metrics" });
                  if (res.ok) {
                    setMetricsPreview(String(res.message || ""));
                    if (res.data?.device_routing) {
                      setDeviceRouting(res.data.device_routing as Record<string, unknown>);
                    }
                  } else {
                    setError(res.error || "读取硬件状态失败");
                  }
                } catch (e) {
                  setError(e instanceof Error ? e.message : String(e));
                } finally {
                  setRoutingBusy(false);
                }
              }}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs soft-panel text-main hover:opacity-90"
            >
              <Cpu className="w-3.5 h-3.5" />
              实时查看默认电脑硬件
            </button>
          </div>

          <div className="text-[11px] text-sub">
            主电脑客户端授权：硬件与控制 {deviceRouting.client_metrics_enabled ? "已开启" : "未开启"} ·
            远程主动截屏 {deviceRouting.client_screen_enabled ? "已开启" : "未开启"}（聊天或 QQ 中说“看看小主机内存”或“截主电脑屏”可单次覆盖默认设置）。
          </div>

          {metricsPreview && (
            <pre className="rounded-xl soft-panel p-3 text-xs text-main whitespace-pre-wrap overflow-x-auto">
              {metricsPreview}
            </pre>
          )}
        </div>
      )}

      {sub === "sedentary" && (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setNotice("");
              const res = await api.saveSedentary(sed);
              if (res.ok) setNotice("✅ 久坐提醒设置已保存");
              else setError(res.error || "保存失败");
            }}
            className="xl:col-span-8 glass-card rounded-2xl p-5 space-y-4"
          >
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              {[
                { key: "sedentary_reminder_minutes", label: "提醒阈值（分钟）" },
                { key: "sedentary_break_minutes", label: "建议休息（分钟）" },
                { key: "sedentary_cooldown_minutes", label: "提醒冷却（分钟）" },
              ].map((f) => (
                <div key={f.key} className="space-y-1">
                  <label className="text-[11px] text-muted">{f.label}</label>
                  <input
                    type="number"
                    value={Number(sed[f.key] ?? 0)}
                    onChange={(e) => setSed((s) => ({ ...s, [f.key]: Number(e.target.value) }))}
                    className="w-full px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
                  />
                </div>
              ))}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <label className="soft-panel rounded-xl px-3 py-2.5 flex items-center justify-between text-xs cursor-pointer">
                <span className="text-main">启用久坐提醒弹窗</span>
                <input
                  type="checkbox"
                  checked={Boolean(sed.sedentary_popup_enabled)}
                  onChange={(e) => setSed((s) => ({ ...s, sedentary_popup_enabled: e.target.checked }))}
                  className="rounded accent-sky-500"
                />
              </label>
              <label className="soft-panel rounded-xl px-3 py-2.5 flex items-center justify-between text-xs cursor-pointer">
                <span className="text-main">在客户端显示久坐计时</span>
                <input
                  type="checkbox"
                  checked={Boolean(sed.sedentary_status_visible)}
                  onChange={(e) => setSed((s) => ({ ...s, sedentary_status_visible: e.target.checked }))}
                  className="rounded accent-sky-500"
                />
              </label>
            </div>
            <div className="space-y-1">
              <label className="text-[11px] text-muted">提醒标题</label>
              <input
                value={String(sed.sedentary_popup_title || "")}
                onChange={(e) => setSed((s) => ({ ...s, sedentary_popup_title: e.target.value }))}
                className="w-full px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[11px] text-muted">提醒文案模板</label>
              <textarea
                rows={3}
                value={String(sed.sedentary_popup_message || "")}
                onChange={(e) => setSed((s) => ({ ...s, sedentary_popup_message: e.target.value }))}
                className="w-full px-3 py-2 rounded-xl soft-panel text-xs text-main outline-none"
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="submit"
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold text-white"
                style={{ background: "var(--accent)" }}
              >
                <Save className="w-3.5 h-3.5" />
                保存久坐设置
              </button>
              <button
                type="button"
                onClick={async () => {
                  const res = await api.previewSedentary();
                  setNotice(res.ok ? "已发送久坐弹窗预览到桌宠" : `预览失败：${res.error || ""}`);
                }}
                className="px-4 py-2 rounded-xl soft-panel text-xs text-main"
              >
                预览久坐弹窗
              </button>
            </div>
          </form>

          <div className="xl:col-span-4 glass-card rounded-2xl p-5 space-y-3 h-fit">
            <div className="text-xs font-semibold text-main">当前活跃会话（来自 Live2D 上报）</div>
            <div className="soft-panel rounded-xl p-4 space-y-1.5 text-xs">
              <div className="text-muted text-[11px]">已连续活跃</div>
              <div className="text-2xl font-bold text-main">{activeMin} 分钟</div>
              <div className="text-[11px] text-sub">
                应用：{String(workSession.app_name || "等待桌宠上报")}
              </div>
              <div className="text-[11px] text-muted">
                来源：{String(workSession.source || "-")}
              </div>
            </div>
          </div>
        </div>
      )}

      {sub === "rules" && (
        <div className="glass-card rounded-2xl p-5 space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <input
              value={testApp}
              onChange={(e) => setTestApp(e.target.value)}
              placeholder="输入进程/应用名测试分类，例如 code.exe"
              className="flex-1 min-w-[200px] px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
            />
            <button
              onClick={async () => {
                if (!testApp.trim()) return;
                const res = await api.testAppRules(testApp.trim());
                if (res.ok && res.data) {
                  setTestRes(`命中分类：${String(res.data.category || "other")}（规则：${String(res.data.matched_rule || "默认")}）`);
                }
              }}
              className="px-4 py-1.5 rounded-xl text-xs font-semibold text-white"
              style={{ background: "var(--accent)" }}
            >
              测试分类
            </button>
          </div>
          {testRes && <div className="soft-panel rounded-xl px-3 py-2 text-xs text-main">{testRes}</div>}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2 max-h-[480px] overflow-y-auto pr-1">
            {rules.map((r, idx) => (
              <div key={idx} className="soft-panel rounded-xl p-3 text-xs space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-main">{String(r.name || r.pattern || r.keyword || `规则 #${idx + 1}`)}</span>
                  <span className="px-2 py-0.5 rounded-md bg-sky-500/15 text-sky-400 text-[11px]">
                    {String(r.category || "other")}
                  </span>
                </div>
                <div className="text-[11px] text-muted truncate">
                  {Array.isArray(r.keywords) ? (r.keywords as string[]).join(", ") : String(r.match || r.process || "")}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {sub === "asr" && (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setNotice("");
            const wakeWords = wakeWordsText
              .split(/[,，\n]+/)
              .map((w) => w.trim())
              .filter(Boolean);
            const res = await api.saveAsr({ settings: asrSettings, wake_words: wakeWords });
            if (res.ok) setNotice("✅ ASR 语音识别配置已保存");
            else setError(res.error || "保存失败");
          }}
          className="glass-card rounded-2xl p-5 space-y-4 max-w-3xl"
        >
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {Object.entries(asrSettings).map(([k, v]) => (
              <div key={k} className="space-y-1">
                <label className="text-[11px] text-muted font-mono">{k}</label>
                {typeof v === "boolean" ? (
                  <label className="soft-panel rounded-xl px-3 py-2 flex items-center justify-between text-xs cursor-pointer">
                    <span className="text-main">{v ? "已开启" : "已关闭"}</span>
                    <input
                      type="checkbox"
                      checked={v}
                      onChange={(e) => setAsrSettings((s) => ({ ...s, [k]: e.target.checked }))}
                    />
                  </label>
                ) : (
                  <input
                    value={String(v ?? "")}
                    onChange={(e) => setAsrSettings((s) => ({ ...s, [k]: e.target.value }))}
                    className="w-full px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none"
                  />
                )}
              </div>
            ))}
          </div>
          <div className="space-y-1">
            <label className="text-[11px] text-muted">唤醒词（逗号分隔）</label>
            <textarea
              rows={2}
              value={wakeWordsText}
              onChange={(e) => setWakeWordsText(e.target.value)}
              className="w-full px-3 py-2 rounded-xl soft-panel text-xs text-main outline-none"
            />
          </div>
          <button
            type="submit"
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold text-white"
            style={{ background: "var(--accent)" }}
          >
            <Save className="w-3.5 h-3.5" />
            保存 ASR 配置
          </button>
        </form>
      )}

      {sub === "prompts" && (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setNotice("");
            const res = await api.saveSensorPrompts(prompts);
            if (res.ok) setNotice("✅ 感知提示词已保存");
            else setError(res.error || "保存失败");
          }}
          className="glass-card rounded-2xl p-5 space-y-4"
        >
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            {Object.entries(prompts).map(([k, v]) => (
              <div key={k} className="space-y-1">
                <label className="text-[11px] text-muted font-mono">{k}</label>
                <textarea
                  rows={3}
                  value={v}
                  onChange={(e) => setPrompts((p) => ({ ...p, [k]: e.target.value }))}
                  className="w-full px-3 py-2 rounded-xl soft-panel text-xs text-main outline-none"
                />
              </div>
            ))}
          </div>
          <button
            type="submit"
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold text-white"
            style={{ background: "var(--accent)" }}
          >
            <Save className="w-3.5 h-3.5" />
            保存全部感知提示词
          </button>
        </form>
      )}
    </div>
  );
};
