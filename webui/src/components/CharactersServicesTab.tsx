import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Play, RefreshCw, Save, Server, Sparkles, Square, Users, Volume2, VolumeX } from "lucide-react";
import { api, type CharacterItem, type ExternalServiceItem } from "../api";

interface Props {
  onOverviewRefresh: () => void;
}

export const CharactersServicesTab: React.FC<Props> = ({ onOverviewRefresh }) => {
  const [characters, setCharacters] = useState<CharacterItem[]>([]);
  const [services, setServices] = useState<ExternalServiceItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState("");
  const [msg, setMsg] = useState("");

  // TTS Dual Switches & Provider Config
  const [ttsCfg, setTtsCfg] = useState<Record<string, unknown>>({
    desktop_tts_enabled: false,
    qq_voice_reply_enabled: false,
    qq_voice_reply_probability: 5,
    provider: "auto",
    edge_voice: "zh-CN-XiaoyiNeural",
    edge_rate: "+0%",
    cloud_api_base: "https://api.siliconflow.cn/v1",
    cloud_api_key_masked: "",
    has_cloud_api_key: false,
    cloud_model: "FunAudioLLM/CosyVoice2-0.5B",
    cloud_voice: "",
    cloud_speed: 1.0,
    gpt_api_base: "",
  });
  const [cloudKeyInput, setCloudKeyInput] = useState("");
  const [testText, setTestText] = useState("你好呀，这是当前语音合成模型的测试声音。");
  const [testAudioUrl, setTestAudioUrl] = useState("");
  const [testMeta, setTestMeta] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [chRes, svcRes, ttsRes] = await Promise.all([
        api.listCharacters().catch(() => ({ ok: false, data: undefined })),
        api.listExternalServices().catch(() => ({ ok: false, data: undefined })),
        api.getTtsConfig().catch(() => ({ ok: false, data: undefined })),
      ]);
      if (chRes.ok && chRes.data?.characters) {
        setCharacters(chRes.data.characters);
      }
      if (svcRes.ok && svcRes.data?.services) {
        setServices(svcRes.data.services);
      }
      if (ttsRes.ok && ttsRes.data) {
        setTtsCfg((prev) => ({ ...prev, ...ttsRes.data }));
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleActivateChar = async (ch: CharacterItem) => {
    setBusyId(`char:${ch.id}`);
    setMsg("");
    try {
      const res = await api.activateCharacter(ch.id);
      if (res.ok) {
        setMsg(`🎭 已切换当前角色为「${ch.name}」`);
        await load();
        onOverviewRefresh();
      } else {
        setMsg(`切换角色失败：${res.error || "未知错误"}`);
      }
    } finally {
      setBusyId("");
    }
  };

  const handleServiceAction = async (svc: ExternalServiceItem, mode: "ensure" | "stop") => {
    setBusyId(`svc:${mode}:${svc.id}`);
    setMsg("");
    try {
      const res =
        mode === "ensure"
          ? await api.ensureExternalService(svc.id)
          : await api.stopExternalService(svc.id);
      setMsg(
        res.ok
          ? res.data?.message || `${mode === "ensure" ? "已启动" : "已停止"} ${svc.label}`
          : `操作失败：${res.data?.message || res.error || "未知错误"}`
      );
      await load();
      onOverviewRefresh();
    } finally {
      setBusyId("");
    }
  };

  return (
    <div className="space-y-5">
      {msg && (
        <div className="rounded-xl border px-4 py-2.5 text-xs font-medium badge-ok flex items-center justify-between">
          <span>{msg}</span>
          <button onClick={() => setMsg("")} className="opacity-70 hover:opacity-100">✕</button>
        </div>
      )}

      {/* Characters Section */}
      <section className="glass-card rounded-2xl p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold text-main">
            <Users className="w-4 h-4" style={{ color: "var(--accent)" }} />
            角色切换与设定（{characters.length}）
          </div>
          <button
            onClick={load}
            className="p-2 rounded-xl soft-panel text-sub hover:text-main"
            title="刷新"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
          {characters.map((ch) => (
            <div
              key={ch.id}
              className={`soft-panel rounded-2xl p-4 flex flex-col justify-between gap-3 ${
                ch.is_active ? "ring-1 ring-inset" : ""
              }`}
              style={ch.is_active ? { borderColor: "var(--accent)" } : undefined}
            >
              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-bold text-main">{ch.name}</span>
                    {ch.is_active && (
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold border badge-ok flex items-center gap-1">
                        <CheckCircle2 className="w-3 h-3" />
                        当前陪伴中
                      </span>
                    )}
                  </div>
                  <span className="text-[10px] text-muted font-mono">{ch.costume_count} 套服装</span>
                </div>
                <div className="text-[11px] text-muted">
                  称呼：{ch.user_address || "Master"} · 当前服装：{ch.current_costume || "默认"}
                </div>
                <p className="text-xs text-sub line-clamp-2 pt-1">
                  {ch.description || "暂无角色简介"}
                </p>
              </div>

              <div className="pt-2 border-t themed-divider flex justify-end">
                {ch.is_active ? (
                  <span className="text-[11px] text-muted flex items-center gap-1">
                    <Sparkles className="w-3 h-3" style={{ color: "var(--accent)" }} />
                    已激活
                  </span>
                ) : (
                  <button
                    disabled={busyId !== ""}
                    onClick={() => handleActivateChar(ch)}
                    className="px-3 py-1.5 rounded-xl text-xs font-semibold accent-pill hover:opacity-90 disabled:opacity-50"
                  >
                    {busyId === `char:${ch.id}` ? "切换中..." : "切换为此角色"}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* TTS Dual Switches & Engine Config Section */}
      <section className="glass-card rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-main">
            <Volume2 className="w-4 h-4" style={{ color: "var(--accent)" }} />
            语音合成（TTS）双端开关与模型配置
          </div>
          <span className="text-[11px] text-muted">
            当前活跃后端：
            <strong className="font-mono text-main">
              {String((ttsCfg.status as Record<string, unknown> | undefined)?.display || ttsCfg.provider || "edge")}
            </strong>
          </span>
        </div>

        {/* Independent Dual Switches */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div className="soft-panel rounded-2xl p-4 flex items-center justify-between gap-3">
            <div>
              <div className="text-xs font-semibold text-main">🔊 线下桌面 Live2D 语音</div>
              <div className="text-[11px] text-sub mt-0.5">仅控制本地 Live2D 桌宠播报，静音不影响 QQ 语音</div>
            </div>
            <button
              type="button"
              disabled={busyId !== ""}
              onClick={async () => {
                const next = !Boolean(ttsCfg.desktop_tts_enabled);
                setBusyId("tts:desktop");
                try {
                  const res = await api.saveTtsConfig({ desktop_tts_enabled: next });
                  if (res.ok && res.data) {
                    setTtsCfg((prev) => ({ ...prev, ...res.data }));
                    setMsg(next ? "🔊 已开启桌面 Live2D 语音" : "🔇 已静音桌面 Live2D 语音（QQ 语音不受影响）");
                    onOverviewRefresh();
                  } else {
                    setMsg(`操作失败：${res.error || "未知错误"}`);
                  }
                } finally {
                  setBusyId("");
                }
              }}
              className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold border transition shrink-0 ${
                ttsCfg.desktop_tts_enabled ? "badge-ok" : "soft-panel text-sub hover:text-main"
              }`}
            >
              {ttsCfg.desktop_tts_enabled ? "已开启" : "已静音"}
            </button>
          </div>

          <div className="soft-panel rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-xs font-semibold text-main">🐧 QQ 线上语音回复（独立开关）</div>
              <div className="text-[11px] text-sub mt-0.5">桌面静音或主电脑关机时，QQ 仍可按概率独立发语音</div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <div className="flex items-center gap-1 text-[11px] text-sub">
                <span>概率</span>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={Number(ttsCfg.qq_voice_reply_probability ?? 5)}
                  onChange={(e) =>
                    setTtsCfg((prev) => ({
                      ...prev,
                      qq_voice_reply_probability: Math.max(0, Math.min(100, Number(e.target.value) || 0)),
                    }))
                  }
                  className="w-14 px-2 py-1 rounded-lg themed-input text-xs font-mono text-center"
                />
                <span>%</span>
              </div>
              <button
                type="button"
                disabled={busyId !== ""}
                onClick={async () => {
                  const next = !Boolean(ttsCfg.qq_voice_reply_enabled);
                  setBusyId("tts:qq");
                  try {
                    const res = await api.saveTtsConfig({
                      qq_voice_reply_enabled: next,
                      qq_voice_reply_probability: Number(ttsCfg.qq_voice_reply_probability ?? 5),
                    });
                    if (res.ok && res.data) {
                      setTtsCfg((prev) => ({ ...prev, ...res.data }));
                      setMsg(next ? "🐧 已开启 QQ 线上语音回复" : "🐧 已关闭 QQ 线上语音回复");
                      onOverviewRefresh();
                    } else {
                      setMsg(`操作失败：${res.error || "未知错误"}`);
                    }
                  } finally {
                    setBusyId("");
                  }
                }}
                className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold border transition ${
                  ttsCfg.qq_voice_reply_enabled ? "badge-ok" : "soft-panel text-sub hover:text-main"
                }`}
              >
                {ttsCfg.qq_voice_reply_enabled ? "已开启" : "已关闭"}
              </button>
            </div>
          </div>
        </div>

        {/* Provider & Model Config Form */}
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setBusyId("tts:save");
            setMsg("");
            try {
              const payload: Record<string, unknown> = {
                desktop_tts_enabled: Boolean(ttsCfg.desktop_tts_enabled),
                qq_voice_reply_enabled: Boolean(ttsCfg.qq_voice_reply_enabled),
                qq_voice_reply_probability: Number(ttsCfg.qq_voice_reply_probability ?? 5),
                provider: String(ttsCfg.provider || "auto"),
                edge_voice: String(ttsCfg.edge_voice || ""),
                edge_rate: String(ttsCfg.edge_rate || "+0%"),
                cloud_api_base: String(ttsCfg.cloud_api_base || ""),
                cloud_model: String(ttsCfg.cloud_model || ""),
                cloud_voice: String(ttsCfg.cloud_voice || ""),
                cloud_speed: Number(ttsCfg.cloud_speed ?? 1.0),
                gpt_api_base: String(ttsCfg.gpt_api_base || ""),
              };
              if (cloudKeyInput.trim()) {
                payload.cloud_api_key = cloudKeyInput.trim();
              }
              const res = await api.saveTtsConfig(payload);
              if (res.ok && res.data) {
                setTtsCfg((prev) => ({ ...prev, ...res.data }));
                setCloudKeyInput("");
                setMsg("✅ TTS 模型与双端开关配置已保存并热生效");
                onOverviewRefresh();
              } else {
                setMsg(`保存失败：${res.error || "未知错误"}`);
              }
            } finally {
              setBusyId("");
            }
          }}
          className="soft-panel rounded-2xl p-4 space-y-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="text-xs font-semibold text-main">TTS 引擎模式</label>
            <div className="flex flex-wrap gap-1.5 text-[11px]">
              <button
                type="button"
                onClick={() =>
                  setTtsCfg((p) => ({
                    ...p,
                    provider: "openai_compatible",
                    cloud_api_base: "https://api.siliconflow.cn/v1",
                    cloud_model: "FunAudioLLM/CosyVoice2-0.5B",
                  }))
                }
                className="px-2.5 py-1 rounded-lg soft-panel text-sub hover:text-main"
              >
                预设：SiliconFlow CosyVoice2
              </button>
              <button
                type="button"
                onClick={() =>
                  setTtsCfg((p) => ({
                    ...p,
                    provider: "fish_audio",
                    cloud_api_base: "https://api.fish.audio",
                    cloud_model: "s1",
                  }))
                }
                className="px-2.5 py-1 rounded-lg soft-panel text-sub hover:text-main"
              >
                预设：Fish Audio
              </button>
              <button
                type="button"
                onClick={() =>
                  setTtsCfg((p) => ({
                    ...p,
                    provider: "edge",
                    edge_voice: "zh-CN-XiaoyiNeural",
                    edge_rate: "+0%",
                  }))
                }
                className="px-2.5 py-1 rounded-lg soft-panel text-sub hover:text-main"
              >
                预设：Edge-TTS 免费中文
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div>
              <label className="block text-[11px] text-sub mb-1">合成引擎</label>
              <select
                value={String(ttsCfg.provider || "auto")}
                onChange={(e) => setTtsCfg((p) => ({ ...p, provider: e.target.value }))}
                className="w-full px-3 py-2 rounded-xl themed-input text-xs"
              >
                <option value="auto">自动（优先角色 GPT-SoVITS，不可用回退 Edge）</option>
                <option value="edge">Edge-TTS（微软云端免费，0 算力）</option>
                <option value="openai_compatible">OpenAI 兼容 / SiliconFlow CosyVoice（云端克隆）</option>
                <option value="fish_audio">Fish Audio（云端克隆）</option>
                <option value="gptsovits">GPT-SoVITS（本地 / 远端服务）</option>
              </select>
            </div>

            <div>
              <label className="block text-[11px] text-sub mb-1">Edge 兜底音色</label>
              <input
                type="text"
                value={String(ttsCfg.edge_voice || "")}
                onChange={(e) => setTtsCfg((p) => ({ ...p, edge_voice: e.target.value }))}
                placeholder="zh-CN-XiaoyiNeural"
                className="w-full px-3 py-2 rounded-xl themed-input text-xs font-mono"
              />
            </div>

            <div>
              <label className="block text-[11px] text-sub mb-1">Edge 语速</label>
              <input
                type="text"
                value={String(ttsCfg.edge_rate || "+0%")}
                onChange={(e) => setTtsCfg((p) => ({ ...p, edge_rate: e.target.value }))}
                placeholder="+0% / +10% / -5%"
                className="w-full px-3 py-2 rounded-xl themed-input text-xs font-mono"
              />
            </div>
          </div>

          {(ttsCfg.provider === "openai_compatible" || ttsCfg.provider === "fish_audio") && (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3 pt-1">
              <div>
                <label className="block text-[11px] text-sub mb-1">API Base URL</label>
                <input
                  type="text"
                  value={String(ttsCfg.cloud_api_base || "")}
                  onChange={(e) => setTtsCfg((p) => ({ ...p, cloud_api_base: e.target.value }))}
                  placeholder={
                    ttsCfg.provider === "fish_audio"
                      ? "https://api.fish.audio"
                      : "https://api.siliconflow.cn/v1"
                  }
                  className="w-full px-3 py-2 rounded-xl themed-input text-xs font-mono"
                />
              </div>

              <div>
                <label className="block text-[11px] text-sub mb-1">
                  API Key{" "}
                  {Boolean(ttsCfg.has_cloud_api_key) && (
                    <span className="text-emerald-400 font-mono">
                      （已保存：{String(ttsCfg.cloud_api_key_masked || "***")}）
                    </span>
                  )}
                </label>
                <input
                  type="password"
                  value={cloudKeyInput}
                  onChange={(e) => setCloudKeyInput(e.target.value)}
                  placeholder={
                    ttsCfg.has_cloud_api_key ? "留空保持已保存密钥不变" : "填入你的 API Key"
                  }
                  className="w-full px-3 py-2 rounded-xl themed-input text-xs font-mono"
                />
              </div>

              <div>
                <label className="block text-[11px] text-sub mb-1">模型名（Model）</label>
                <input
                  type="text"
                  value={String(ttsCfg.cloud_model || "")}
                  onChange={(e) => setTtsCfg((p) => ({ ...p, cloud_model: e.target.value }))}
                  placeholder={
                    ttsCfg.provider === "fish_audio" ? "s1" : "FunAudioLLM/CosyVoice2-0.5B"
                  }
                  className="w-full px-3 py-2 rounded-xl themed-input text-xs font-mono"
                />
              </div>

              <div className="md:col-span-2">
                <label className="block text-[11px] text-sub mb-1">
                  {ttsCfg.provider === "fish_audio"
                    ? "参考音色 Reference ID（Fish Audio Voice ID）"
                    : "音色 / 克隆 Voice URI（如 speech:your-voice:... 或预设音色）"}
                </label>
                <input
                  type="text"
                  value={String(ttsCfg.cloud_voice || "")}
                  onChange={(e) => setTtsCfg((p) => ({ ...p, cloud_voice: e.target.value }))}
                  placeholder={
                    ttsCfg.provider === "fish_audio"
                      ? "填入在 Fish Audio 创建的 Reference ID"
                      : "填入 SiliconFlow 预设或上传参考音频生成的 voice URI"
                  }
                  className="w-full px-3 py-2 rounded-xl themed-input text-xs font-mono"
                />
              </div>

              <div>
                <label className="block text-[11px] text-sub mb-1">语速倍率 (0.5–2.0)</label>
                <input
                  type="number"
                  step="0.05"
                  min={0.5}
                  max={2.0}
                  value={Number(ttsCfg.cloud_speed ?? 1.0)}
                  onChange={(e) => setTtsCfg((p) => ({ ...p, cloud_speed: Number(e.target.value) || 1.0 }))}
                  className="w-full px-3 py-2 rounded-xl themed-input text-xs font-mono"
                />
              </div>
            </div>
          )}

          {(ttsCfg.provider === "auto" || ttsCfg.provider === "gptsovits") && (
            <div>
              <label className="block text-[11px] text-sub mb-1">
                GPT-SoVITS 服务地址（留空则走默认 `127.0.0.1:9880`，未启动时自动回退 Edge-TTS）
              </label>
              <input
                type="text"
                value={String(ttsCfg.gpt_api_base || "")}
                onChange={(e) => setTtsCfg((p) => ({ ...p, gpt_api_base: e.target.value }))}
                placeholder="http://127.0.0.1:9880"
                className="w-full px-3 py-2 rounded-xl themed-input text-xs font-mono"
              />
            </div>
          )}

          <div className="pt-2 border-t themed-divider flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2 flex-1 min-w-[240px]">
              <input
                type="text"
                value={testText}
                onChange={(e) => setTestText(e.target.value)}
                placeholder="输入试听测试文本..."
                className="flex-1 min-w-[180px] px-3 py-1.5 rounded-xl themed-input text-xs"
              />
              <button
                type="button"
                disabled={busyId !== ""}
                onClick={async () => {
                  setBusyId("tts:test");
                  setTestMeta("");
                  setTestAudioUrl("");
                  try {
                    const res = await api.testTts(testText);
                    if (res.ok && res.data?.audio_data_url) {
                      setTestAudioUrl(String(res.data.audio_data_url));
                      setTestMeta(
                        `合成成功 · 后端 ${String(res.data.backend || "")} · 耗时 ${String(res.data.elapsed_ms || 0)}ms · 时长 ${String(res.data.duration_sec || 0)}s`
                      );
                    } else {
                      setMsg(`试听失败：${res.error || "未知错误"}`);
                    }
                  } finally {
                    setBusyId("");
                  }
                }}
                className="flex items-center gap-1 px-3 py-1.5 rounded-xl text-xs font-semibold soft-panel text-main hover:opacity-90 disabled:opacity-50"
              >
                <Play className="w-3.5 h-3.5" />
                {busyId === "tts:test" ? "合成中..." : "试听测试"}
              </button>
            </div>

            <button
              type="submit"
              disabled={busyId !== ""}
              className="flex items-center gap-1.5 px-4 py-1.5 rounded-xl text-xs font-semibold accent-btn disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              {busyId === "tts:save" ? "保存中..." : "保存 TTS 配置"}
            </button>
          </div>

          {testAudioUrl && (
            <div className="pt-2 flex flex-wrap items-center gap-3">
              <audio controls autoPlay src={testAudioUrl} className="h-8" />
              <span className="text-[11px] text-sub">{testMeta}</span>
            </div>
          )}
        </form>
      </section>

      {/* External Services Section */}
      <section className="glass-card rounded-2xl p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold text-main">
            <Server className="w-4 h-4" style={{ color: "var(--accent-2)" }} />
            外部托管服务（Ollama / GPT-SoVITS / NapCat）
          </div>
          <span className="text-[11px] text-muted">实时端口与健康探测</span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {services.map((svc) => {
            const starting = busyId === `svc:ensure:${svc.id}`;
            const stopping = busyId === `svc:stop:${svc.id}`;
            return (
              <div key={svc.id} className="soft-panel rounded-2xl p-4 flex flex-col justify-between gap-3">
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-sm font-bold text-main">{svc.label}</span>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border ${
                        svc.running ? "badge-ok" : "badge-warn"
                      }`}
                    >
                      {svc.running ? "在线运行" : "未运行"}
                    </span>
                  </div>
                  <div className="text-[11px] font-mono text-muted">
                    {svc.live_host || svc.host}:{svc.live_port || svc.port}
                    {svc.pid ? ` · PID ${svc.pid}` : ""}
                  </div>
                  <p className="text-[11px] text-sub leading-relaxed">{svc.message}</p>
                </div>

                <div className="pt-2.5 border-t themed-divider flex items-center justify-between gap-2">
                  <span className="text-[10px] text-muted">
                    随启：{svc.autostart_enabled ? "开" : "关"}
                  </span>
                  <div className="flex gap-1.5">
                    {!svc.running ? (
                      <button
                        disabled={busyId !== ""}
                        onClick={() => handleServiceAction(svc, "ensure")}
                        className="flex items-center gap-1 px-3 py-1.5 rounded-xl text-xs font-semibold accent-btn disabled:opacity-50"
                      >
                        <Play className="w-3 h-3" />
                        {starting ? "拉起中..." : "拉起"}
                      </button>
                    ) : (
                      <button
                        disabled={busyId !== ""}
                        onClick={() => handleServiceAction(svc, "stop")}
                        className="flex items-center gap-1 px-3 py-1.5 rounded-xl text-xs font-semibold border badge-err disabled:opacity-50"
                      >
                        <Square className="w-3 h-3" />
                        {stopping ? "停止中..." : "停止"}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
};
