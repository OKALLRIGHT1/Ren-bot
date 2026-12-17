import React, { useCallback, useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Save,
  Server,
  Sparkles,
  Square,
  Trash2,
  Users,
  Volume2,
} from "lucide-react";
import { api, type CharacterItem, type ExternalServiceItem } from "../api";

interface TtsSourceItem {
  id: string;
  name: string;
  type: "edge" | "openai_compatible" | "fish_audio" | "gptsovits" | "custom_http";
  enabled: boolean;
  voice?: string;
  rate?: string;
  api_base?: string;
  api_key?: string;
  api_key_masked?: string;
  has_api_key?: boolean;
  model?: string;
  speed?: number;
  method?: string;
  headers_json?: string;
  body_template?: string;
}

const SOURCE_TYPE_LABELS: Record<TtsSourceItem["type"], string> = {
  openai_compatible: "OpenAI 兼容 / CosyVoice",
  fish_audio: "Fish Audio",
  edge: "Edge-TTS",
  gptsovits: "GPT-SoVITS",
  custom_http: "自定义 HTTP",
};

interface Props {
  onOverviewRefresh: () => void;
}

export const CharactersServicesTab: React.FC<Props> = ({ onOverviewRefresh }) => {
  const [characters, setCharacters] = useState<CharacterItem[]>([]);
  const [services, setServices] = useState<ExternalServiceItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState("");
  const [msg, setMsg] = useState("");

  // TTS Dual Switches & Ordered Source Chain
  const [ttsCfg, setTtsCfg] = useState<Record<string, unknown>>({
    desktop_tts_enabled: false,
    qq_voice_reply_enabled: false,
    qq_voice_reply_probability: 5,
    status: {},
  });
  const [ttsSources, setTtsSources] = useState<TtsSourceItem[]>([]);
  const [editingSource, setEditingSource] = useState<TtsSourceItem | null>(null);
  const [isNewSource, setIsNewSource] = useState(false);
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
        if (Array.isArray(ttsRes.data.sources)) {
          setTtsSources(ttsRes.data.sources as TtsSourceItem[]);
        }
      }
    } finally {
      setLoading(false);
    }
  }, []);

  const persistSources = async (nextList: TtsSourceItem[], successMsg: string) => {
    setBusyId("tts:save");
    setMsg("");
    try {
      const res = await api.saveTtsConfig({
        desktop_tts_enabled: Boolean(ttsCfg.desktop_tts_enabled),
        qq_voice_reply_enabled: Boolean(ttsCfg.qq_voice_reply_enabled),
        qq_voice_reply_probability: Number(ttsCfg.qq_voice_reply_probability ?? 5),
        sources: nextList,
      });
      if (res.ok && res.data) {
        setTtsCfg((prev) => ({ ...prev, ...res.data }));
        if (Array.isArray(res.data.sources)) {
          setTtsSources(res.data.sources as TtsSourceItem[]);
        }
        setMsg(successMsg);
        onOverviewRefresh();
      } else {
        setMsg(`保存失败：${res.error || "未知错误"}`);
      }
    } finally {
      setBusyId("");
    }
  };

  const runTtsTest = async (sourceId?: string) => {
    setBusyId(sourceId ? `tts:test:${sourceId}` : "tts:test");
    setTestMeta("");
    setTestAudioUrl("");
    setMsg("");
    try {
      const res = await api.testTts(testText, sourceId);
      if (res.ok && res.data?.audio_data_url) {
        setTestAudioUrl(String(res.data.audio_data_url));
        const fallbackNote = res.data.reason ? ` · 已回退（${String(res.data.reason)}）` : "";
        setTestMeta(
          `合成成功 · 来源「${String(res.data.backend || "")}」· 耗时 ${String(res.data.elapsed_ms || 0)}ms · 时长 ${String(res.data.duration_sec || 0)}s${fallbackNote}`
        );
      } else {
        setMsg(`试听失败：${res.error || "未知错误"}`);
      }
    } finally {
      setBusyId("");
    }
  };

  const openNewSourceTemplate = (preset: "siliconflow" | "fish" | "edge" | "gptsovits" | "custom") => {
    const uid = `tts_${Date.now().toString(36)}`;
    const base: TtsSourceItem = {
      id: uid,
      name: "",
      type: "openai_compatible",
      enabled: true,
      voice: "",
      rate: "+0%",
      api_base: "",
      api_key: "",
      model: "",
      speed: 1.0,
      method: "POST",
      headers_json: "",
      body_template: "",
    };
    if (preset === "siliconflow") {
      base.name = "SiliconFlow CosyVoice2";
      base.type = "openai_compatible";
      base.api_base = "https://api.siliconflow.cn/v1";
      base.model = "FunAudioLLM/CosyVoice2-0.5B";
    } else if (preset === "fish") {
      base.name = "Fish Audio";
      base.type = "fish_audio";
      base.api_base = "https://api.fish.audio";
      base.model = "s1";
    } else if (preset === "edge") {
      base.name = "Edge-TTS";
      base.type = "edge";
      base.voice = "zh-CN-XiaoyiNeural";
      base.rate = "+0%";
    } else if (preset === "gptsovits") {
      base.name = "GPT-SoVITS 服务";
      base.type = "gptsovits";
      base.api_base = "http://127.0.0.1:9880";
    } else {
      base.name = "自定义 TTS 接口";
      base.type = "custom_http";
      base.api_base = "http://127.0.0.1:8000/tts";
      base.body_template = '{"text": "{text}", "voice": "{voice}"}';
    }
    setIsNewSource(true);
    setEditingSource(base);
  };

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

        {/* Ordered TTS Source Chain */}
        <div className="soft-panel rounded-2xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-xs font-semibold text-main">
                TTS 来源列表与优先级顺序（从上到下依次尝试，失败自动回退下一项）
              </div>
              <div className="text-[11px] text-sub mt-0.5">
                自由添加来源、勾选启用哪些、用上下按钮调整优先级，修改后立即保存生效
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5 text-[11px]">
              <button
                type="button"
                onClick={() => openNewSourceTemplate("siliconflow")}
                className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl soft-panel text-main hover:opacity-90"
              >
                <Plus className="w-3 h-3" />
                SiliconFlow / OpenAI
              </button>
              <button
                type="button"
                onClick={() => openNewSourceTemplate("fish")}
                className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl soft-panel text-main hover:opacity-90"
              >
                <Plus className="w-3 h-3" />
                Fish Audio
              </button>
              <button
                type="button"
                onClick={() => openNewSourceTemplate("edge")}
                className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl soft-panel text-main hover:opacity-90"
              >
                <Plus className="w-3 h-3" />
                Edge-TTS
              </button>
              <button
                type="button"
                onClick={() => openNewSourceTemplate("gptsovits")}
                className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl soft-panel text-main hover:opacity-90"
              >
                <Plus className="w-3 h-3" />
                GPT-SoVITS
              </button>
              <button
                type="button"
                onClick={() => openNewSourceTemplate("custom")}
                className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl accent-pill font-semibold hover:opacity-90"
              >
                <Plus className="w-3 h-3" />
                自定义 HTTP
              </button>
            </div>
          </div>

          <div className="space-y-2">
            {ttsSources.length === 0 && (
              <div className="text-xs text-muted py-4 text-center">
                暂无 TTS 来源，请点击右上角按钮添加。
              </div>
            )}
            {ttsSources.map((src, idx) => {
              const summaryParts = [
                src.model ? `模型 ${src.model}` : "",
                src.voice ? `音色 ${src.voice}` : "",
                src.api_base ? src.api_base : "",
                src.has_api_key ? `Key ${src.api_key_masked || "***"}` : "",
              ].filter(Boolean);
              return (
                <div
                  key={src.id}
                  className={`rounded-xl border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 transition ${
                    src.enabled ? "surface-card" : "soft-panel opacity-65"
                  }`}
                >
                  <div className="flex items-center gap-3 min-w-0 flex-1">
                    <span className="px-2 py-0.5 rounded-lg text-[11px] font-mono font-bold soft-panel text-main shrink-0">
                      #{idx + 1}
                    </span>
                    <input
                      type="checkbox"
                      checked={Boolean(src.enabled)}
                      disabled={busyId !== ""}
                      onChange={() => {
                        const next = ttsSources.map((s, i) =>
                          i === idx ? { ...s, enabled: !s.enabled } : s
                        );
                        setTtsSources(next);
                        void persistSources(
                          next,
                          `${!src.enabled ? "✅ 已启用" : "⏸ 已停用"} TTS 来源「${src.name}」`
                        );
                      }}
                      className="w-4 h-4 accent-sky-500 cursor-pointer shrink-0"
                      title="勾选启用/停用此来源"
                    />
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-xs font-semibold text-main truncate">{src.name}</span>
                        <span className="px-2 py-0.5 rounded-full text-[10px] soft-panel text-sub">
                          {SOURCE_TYPE_LABELS[src.type] || src.type}
                        </span>
                      </div>
                      <div className="text-[11px] text-sub font-mono truncate mt-0.5">
                        {summaryParts.join(" · ") || "默认参数"}
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      type="button"
                      disabled={idx === 0 || busyId !== ""}
                      onClick={() => {
                        if (idx === 0) return;
                        const next = [...ttsSources];
                        [next[idx - 1], next[idx]] = [next[idx], next[idx - 1]];
                        setTtsSources(next);
                        void persistSources(next, `⬆️ 已将「${src.name}」上移至第 ${idx} 位`);
                      }}
                      className="p-1.5 rounded-lg soft-panel text-sub hover:text-main disabled:opacity-35"
                      title="上移优先级"
                    >
                      <ArrowUp className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={idx === ttsSources.length - 1 || busyId !== ""}
                      onClick={() => {
                        if (idx >= ttsSources.length - 1) return;
                        const next = [...ttsSources];
                        [next[idx], next[idx + 1]] = [next[idx + 1], next[idx]];
                        setTtsSources(next);
                        void persistSources(next, `⬇️ 已将「${src.name}」下移至第 ${idx + 2} 位`);
                      }}
                      className="p-1.5 rounded-lg soft-panel text-sub hover:text-main disabled:opacity-35"
                      title="下移优先级"
                    >
                      <ArrowDown className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={busyId !== ""}
                      onClick={() => void runTtsTest(src.id)}
                      className="px-2 py-1 rounded-lg soft-panel text-[11px] text-main hover:opacity-90 disabled:opacity-40"
                      title="单独试听此来源"
                    >
                      {busyId === `tts:test:${src.id}` ? "试听中..." : "试听"}
                    </button>
                    <button
                      type="button"
                      disabled={busyId !== ""}
                      onClick={() => {
                        setIsNewSource(false);
                        setEditingSource({ ...src, api_key: "" });
                      }}
                      className="p-1.5 rounded-lg soft-panel text-sub hover:text-main"
                      title="编辑此来源"
                    >
                      <Pencil className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={busyId !== ""}
                      onClick={() => {
                        const next = ttsSources.filter((s) => s.id !== src.id);
                        setTtsSources(next);
                        void persistSources(next, `🗑️ 已删除 TTS 来源「${src.name}」`);
                      }}
                      className="p-1.5 rounded-lg soft-panel text-rose-400 hover:opacity-90"
                      title="删除此来源"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Inline Add / Edit Source Editor */}
          {editingSource && (
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                const cleanItem: TtsSourceItem = {
                  ...editingSource,
                  name: editingSource.name.trim() || SOURCE_TYPE_LABELS[editingSource.type],
                };
                const next = isNewSource
                  ? [...ttsSources, cleanItem]
                  : ttsSources.map((s) => (s.id === cleanItem.id ? cleanItem : s));
                setTtsSources(next);
                setEditingSource(null);
                await persistSources(
                  next,
                  isNewSource ? `✅ 已添加 TTS 来源「${cleanItem.name}」` : `✅ 已更新 TTS 来源「${cleanItem.name}」`
                );
              }}
              className="rounded-2xl border p-4 space-y-3 surface-card"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-main">
                  {isNewSource ? "新增 TTS 来源" : `编辑 TTS 来源：${editingSource.name}`}
                </span>
                <button
                  type="button"
                  onClick={() => setEditingSource(null)}
                  className="text-xs text-sub hover:text-main"
                >
                  取消
                </button>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <div>
                  <label className="block text-[11px] text-sub mb-1">来源名称</label>
                  <input
                    type="text"
                    required
                    value={editingSource.name}
                    onChange={(e) => setEditingSource({ ...editingSource, name: e.target.value })}
                    placeholder="例如：SiliconFlow 高松灯"
                    className="w-full px-3 py-1.5 rounded-xl themed-input text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-sub mb-1">协议类型</label>
                  <select
                    value={editingSource.type}
                    onChange={(e) =>
                      setEditingSource({
                        ...editingSource,
                        type: e.target.value as TtsSourceItem["type"],
                      })
                    }
                    className="w-full px-3 py-1.5 rounded-xl themed-input text-xs"
                  >
                    <option value="openai_compatible">OpenAI 兼容 / SiliconFlow CosyVoice</option>
                    <option value="fish_audio">Fish Audio</option>
                    <option value="edge">Edge-TTS（微软云端免费）</option>
                    <option value="gptsovits">GPT-SoVITS</option>
                    <option value="custom_http">自定义 HTTP（任意 JSON/GET 接口）</option>
                  </select>
                </div>
                <div className="flex items-end pb-1">
                  <label className="flex items-center gap-2 text-xs text-main cursor-pointer">
                    <input
                      type="checkbox"
                      checked={editingSource.enabled}
                      onChange={(e) => setEditingSource({ ...editingSource, enabled: e.target.checked })}
                      className="w-4 h-4 accent-sky-500"
                    />
                    启用此来源
                  </label>
                </div>
              </div>

              {editingSource.type === "edge" && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] text-sub mb-1">Edge 音色</label>
                    <input
                      type="text"
                      value={editingSource.voice || ""}
                      onChange={(e) => setEditingSource({ ...editingSource, voice: e.target.value })}
                      placeholder="zh-CN-XiaoyiNeural / ja-JP-NanamiNeural"
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-sub mb-1">语速</label>
                    <input
                      type="text"
                      value={editingSource.rate || "+0%"}
                      onChange={(e) => setEditingSource({ ...editingSource, rate: e.target.value })}
                      placeholder="+0% / +10% / -5%"
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                </div>
              )}

              {editingSource.type === "gptsovits" && (
                <div>
                  <label className="block text-[11px] text-sub mb-1">GPT-SoVITS API 地址</label>
                  <input
                    type="text"
                    value={editingSource.api_base || ""}
                    onChange={(e) => setEditingSource({ ...editingSource, api_base: e.target.value })}
                    placeholder="http://127.0.0.1:9880"
                    className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                  />
                </div>
              )}

              {(editingSource.type === "openai_compatible" || editingSource.type === "fish_audio") && (
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                  <div>
                    <label className="block text-[11px] text-sub mb-1">API Base URL</label>
                    <input
                      type="text"
                      value={editingSource.api_base || ""}
                      onChange={(e) => setEditingSource({ ...editingSource, api_base: e.target.value })}
                      placeholder={
                        editingSource.type === "fish_audio"
                          ? "https://api.fish.audio"
                          : "https://api.siliconflow.cn/v1"
                      }
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-sub mb-1">
                      API Key{" "}
                      {editingSource.has_api_key && (
                        <span className="text-emerald-400 font-mono">
                          （已存 {editingSource.api_key_masked || "***"}）
                        </span>
                      )}
                    </label>
                    <input
                      type="password"
                      value={editingSource.api_key || ""}
                      onChange={(e) => setEditingSource({ ...editingSource, api_key: e.target.value })}
                      placeholder={editingSource.has_api_key ? "留空保持原密钥不变" : "填入 API Key"}
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-sub mb-1">模型名（Model）</label>
                    <input
                      type="text"
                      value={editingSource.model || ""}
                      onChange={(e) => setEditingSource({ ...editingSource, model: e.target.value })}
                      placeholder={
                        editingSource.type === "fish_audio" ? "s1 / s3-pro-free" : "FunAudioLLM/CosyVoice2-0.5B"
                      }
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                  <div className="md:col-span-2">
                    <label className="block text-[11px] text-sub mb-1">
                      {editingSource.type === "fish_audio"
                        ? "Reference ID（Fish Audio Voice ID）"
                        : "Voice / 克隆音色 URI"}
                    </label>
                    <input
                      type="text"
                      value={editingSource.voice || ""}
                      onChange={(e) => setEditingSource({ ...editingSource, voice: e.target.value })}
                      placeholder={
                        editingSource.type === "fish_audio"
                          ? "填入 Reference ID"
                          : "如 speech:your-voice:... 或预设音色"
                      }
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-sub mb-1">语速倍率 (0.5–2.0)</label>
                    <input
                      type="number"
                      step="0.05"
                      min={0.5}
                      max={2.0}
                      value={Number(editingSource.speed ?? 1.0)}
                      onChange={(e) =>
                        setEditingSource({ ...editingSource, speed: Number(e.target.value) || 1.0 })
                      }
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                </div>
              )}

              {editingSource.type === "custom_http" && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div className="md:col-span-2">
                    <label className="block text-[11px] text-sub mb-1">完整请求 URL（返回 MP3/WAV 音频流）</label>
                    <input
                      type="text"
                      required
                      value={editingSource.api_base || ""}
                      onChange={(e) => setEditingSource({ ...editingSource, api_base: e.target.value })}
                      placeholder="https://your-tts-server.example/tts"
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-sub mb-1">HTTP 方法</label>
                    <select
                      value={editingSource.method || "POST"}
                      onChange={(e) => setEditingSource({ ...editingSource, method: e.target.value })}
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs"
                    >
                      <option value="POST">POST (JSON)</option>
                      <option value="GET">GET (Query Params)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] text-sub mb-1">
                      Bearer Token（可选）
                      {editingSource.has_api_key && (
                        <span className="text-emerald-400 font-mono">
                          （已存 {editingSource.api_key_masked || "***"}）
                        </span>
                      )}
                    </label>
                    <input
                      type="password"
                      value={editingSource.api_key || ""}
                      onChange={(e) => setEditingSource({ ...editingSource, api_key: e.target.value })}
                      placeholder="可选，留空不改"
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-sub mb-1">音色参数（填进模板 {"{voice}"}）</label>
                    <input
                      type="text"
                      value={editingSource.voice || ""}
                      onChange={(e) => setEditingSource({ ...editingSource, voice: e.target.value })}
                      placeholder="可选"
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-sub mb-1">额外 Headers JSON（可选）</label>
                    <input
                      type="text"
                      value={editingSource.headers_json || ""}
                      onChange={(e) => setEditingSource({ ...editingSource, headers_json: e.target.value })}
                      placeholder='{"X-API-Key": "..."}'
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                  <div className="md:col-span-2">
                    <label className="block text-[11px] text-sub mb-1">
                      POST JSON Body 模板（可用占位符：{"{text}"}、{"{voice}"}、{"{model}"}、{"{emotion}"}、{"{speed}"}）
                    </label>
                    <input
                      type="text"
                      value={editingSource.body_template || ""}
                      onChange={(e) => setEditingSource({ ...editingSource, body_template: e.target.value })}
                      placeholder='{"text": "{text}", "voice": "{voice}"}'
                      className="w-full px-3 py-1.5 rounded-xl themed-input text-xs font-mono"
                    />
                  </div>
                </div>
              )}

              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setEditingSource(null)}
                  className="px-3 py-1.5 rounded-xl text-xs soft-panel text-sub hover:text-main"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={busyId !== ""}
                  className="flex items-center gap-1.5 px-4 py-1.5 rounded-xl text-xs font-semibold accent-btn disabled:opacity-50"
                >
                  <Save className="w-3.5 h-3.5" />
                  保存来源
                </button>
              </div>
            </form>
          )}

          {/* Chain Test Bar */}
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
                onClick={() => void runTtsTest()}
                className="flex items-center gap-1 px-3.5 py-1.5 rounded-xl text-xs font-semibold accent-btn hover:opacity-90 disabled:opacity-50"
              >
                <Play className="w-3.5 h-3.5" />
                {busyId === "tts:test" ? "合成中..." : "按当前顺序试听测试"}
              </button>
            </div>
          </div>

          {testAudioUrl && (
            <div className="pt-2 flex flex-wrap items-center gap-3">
              <audio controls autoPlay src={testAudioUrl} className="h-8" />
              <span className="text-[11px] text-sub">{testMeta}</span>
            </div>
          )}
        </div>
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
