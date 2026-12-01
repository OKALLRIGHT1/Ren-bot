import React, { useMemo, useState } from "react";
import {
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  PlugZap,
  Save,
  Sparkles,
  X,
  XCircle,
} from "lucide-react";
import {
  api,
  type ModelCatalogItem,
  type ModelProbeResult,
  type ModelsCatalogData,
  type ProviderCatalogItem,
} from "../api";

const DEFAULT_PURPOSE_OPTIONS = [
  { id: "chat", label: "聊天" },
  { id: "vision", label: "视觉" },
  { id: "web_search", label: "联网搜索" },
  { id: "image_gen", label: "画图" },
  { id: "embedding", label: "向量" },
];

const API_STYLE_OPTIONS = [
  { value: "", label: "自动推断（留空）" },
  { value: "openai", label: "openai（Chat Completions）" },
  { value: "responses", label: "responses（OpenAI Responses）" },
  { value: "gemini", label: "gemini（OpenAI 兼容 / Gemini）" },
  { value: "gemini_native", label: "gemini_native（Google 原生）" },
];

interface ModelModalProps {
  initial?: ModelCatalogItem | null;
  providers: ProviderCatalogItem[];
  purposeOptions?: Array<{ id: string; label: string }>;
  onClose: () => void;
  onSaved: (data: ModelsCatalogData, message: string) => void;
}

export const ModelEditorModal: React.FC<ModelModalProps> = ({
  initial,
  providers,
  purposeOptions,
  onClose,
  onSaved,
}) => {
  const isEdit = Boolean(initial?.id);
  const options = purposeOptions?.length ? purposeOptions : DEFAULT_PURPOSE_OPTIONS;

  const [id, setId] = useState(initial?.id || "");
  const [model, setModel] = useState(initial?.model || "");
  const [provider, setProvider] = useState(initial?.provider || "");
  const [baseUrl, setBaseUrl] = useState(initial?.base_url || "");
  const [apiKey, setApiKey] = useState("");
  const [clearApiKey, setClearApiKey] = useState(false);
  const [showKey, setShowKey] = useState(false);
  const [apiKeyEnv, setApiKeyEnv] = useState(initial?.api_key_env || "");
  const [apiStyle, setApiStyle] = useState(initial?.api_style || "");
  const [purposes, setPurposes] = useState<string[]>(initial?.purposes || (isEdit ? [] : ["chat"]));
  const [endpointPath, setEndpointPath] = useState(initial?.endpoint_path || "");
  const [editEndpointPath, setEditEndpointPath] = useState(initial?.edit_endpoint_path || "");
  const [apiMode, setApiMode] = useState(initial?.api_mode || "");
  const [embeddingApiUrl, setEmbeddingApiUrl] = useState(initial?.embedding_api_url || "");
  const [embeddingEndpointPath, setEmbeddingEndpointPath] = useState(
    initial?.embedding_endpoint_path || ""
  );
  const [embeddingDimension, setEmbeddingDimension] = useState(
    initial?.embedding_dimension ? String(initial.embedding_dimension) : ""
  );
  const [embeddingProvider, setEmbeddingProvider] = useState(
    initial?.embedding_provider || "openai_compatible"
  );
  const [embeddingTimeout, setEmbeddingTimeout] = useState(
    initial?.embedding_timeout ? String(initial.embedding_timeout) : "12"
  );
  const [notes, setNotes] = useState(initial?.notes || "");

  const [saving, setSaving] = useState(false);
  const [probing, setProbing] = useState(false);
  const [probeResult, setProbeResult] = useState<ModelProbeResult | null>(null);
  const [error, setError] = useState("");

  const selectedProvider = useMemo(
    () => providers.find((p) => p.id === provider) || null,
    [providers, provider]
  );

  const togglePurpose = (pid: string) => {
    setPurposes((prev) =>
      prev.includes(pid) ? prev.filter((item) => item !== pid) : [...prev, pid]
    );
  };

  const buildSecretPayload = () => {
    if (clearApiKey) return { action: "clear" };
    if (apiKey.trim()) return { action: "replace", value: apiKey.trim() };
    return { action: "keep" };
  };

  const handleProbe = async () => {
    setProbing(true);
    setProbeResult(null);
    setError("");
    try {
      const res = await api.probeModel({
        id: id.trim(),
        original_id: initial?.id || "",
        provider: provider.trim(),
        model: model.trim(),
        base_url: baseUrl.trim(),
        api_key: buildSecretPayload(),
        api_key_env: apiKeyEnv.trim(),
        api_style: apiStyle.trim(),
      });
      if (res.ok && res.data) {
        setProbeResult(res.data);
      } else {
        setProbeResult({
          ok: false,
          latency_ms: 0,
          status: 0,
          message: res.error || "测试请求失败",
        });
      }
    } catch (err) {
      setProbeResult({
        ok: false,
        latency_ms: 0,
        status: 0,
        message: err instanceof Error ? err.message : "网络请求失败",
      });
    } finally {
      setProbing(false);
    }
  };

  const handleSave = async () => {
    const cleanId = id.trim();
    if (!cleanId) {
      setError("模型 ID 不能为空");
      return;
    }
    if (!model.trim()) {
      setError("上游模型名不能为空");
      return;
    }
    if (!baseUrl.trim() && !selectedProvider?.base_url) {
      setError("请填写 Base URL，或选择一个已配置 Base URL 的提供商");
      return;
    }

    setSaving(true);
    setError("");
    try {
      const dimNum = Number(embeddingDimension);
      const timeoutNum = Number(embeddingTimeout);
      const payload: Record<string, unknown> = {
        id: cleanId,
        original_id: initial?.id || "",
        model: model.trim(),
        provider: provider.trim(),
        base_url: baseUrl.trim(),
        api_key: buildSecretPayload(),
        api_key_env: apiKeyEnv.trim(),
        api_style: apiStyle.trim(),
        purposes,
        notes: notes.trim(),
      };
      if (purposes.includes("image_gen") || initial?.endpoint_path || initial?.edit_endpoint_path || initial?.api_mode) {
        payload.endpoint_path = endpointPath.trim();
        payload.edit_endpoint_path = editEndpointPath.trim();
        payload.api_mode = apiMode.trim();
      }
      if (
        purposes.includes("embedding") ||
        initial?.embedding_api_url ||
        initial?.embedding_endpoint_path ||
        initial?.embedding_dimension
      ) {
        payload.embedding_api_url = embeddingApiUrl.trim();
        payload.embedding_endpoint_path = embeddingEndpointPath.trim();
        payload.embedding_dimension = Number.isFinite(dimNum) && dimNum > 0 ? Math.floor(dimNum) : null;
        payload.embedding_provider = embeddingProvider.trim();
        payload.embedding_timeout = Number.isFinite(timeoutNum) && timeoutNum > 0 ? Math.floor(timeoutNum) : null;
      }

      const res = await api.upsertModel(payload);
      if (res.ok && res.data) {
        onSaved(
          res.data,
          isEdit
            ? `✅ 模型「${cleanId}」已更新并即时热生效`
            : `✅ 已新增模型「${cleanId}」并即时热生效`
        );
      } else {
        const errCode = res.error || "未知错误";
        setError(
          errCode === "id_exists"
            ? `模型 ID「${cleanId}」已存在，请换一个 ID`
            : `保存失败：${errCode}`
        );
      }
    } finally {
      setSaving(false);
    }
  };

  const showImageFields = purposes.includes("image_gen");
  const showEmbeddingFields = purposes.includes("embedding");

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-sm p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="glass-card rounded-2xl w-full max-w-2xl max-h-[88vh] flex flex-col overflow-hidden shadow-2xl border themed-divider">
        {/* Header */}
        <div className="px-5 py-4 border-b themed-divider flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-2 min-w-0">
            <Sparkles className="w-4 h-4 shrink-0" style={{ color: "var(--accent)" }} />
            <div className="min-w-0">
              <h3 className="text-sm font-bold text-main truncate">
                {isEdit ? `编辑模型 · ${initial?.id}` : "添加新模型"}
              </h3>
              <p className="text-[11px] text-muted truncate">
                修改会直接写入 data/custom_models.json 并即时热重载生效
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-muted hover:text-main hover:opacity-80"
            title="关闭"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="p-5 overflow-y-auto space-y-4 text-xs">
          {error && (
            <div className="rounded-xl border px-3.5 py-2.5 badge-err text-xs font-medium">
              {error}
            </div>
          )}

          {/* Basic Connection */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <label className="block text-[11px] font-semibold text-sub mb-1">
                模型 ID <span className="text-rose-400">*</span>
              </label>
              <input
                value={id}
                onChange={(e) => setId(e.target.value)}
                placeholder="例如: deepseek / gpt-4o"
                className="w-full themed-input rounded-xl px-3 py-2 font-mono text-xs"
              />
              <p className="text-[10px] text-muted mt-1">
                路由和插件引用此 ID；编辑时改名会自动同步更新路由引用
              </p>
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-sub mb-1">
                上游模型名 <span className="text-rose-400">*</span>
              </label>
              <input
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder="例如: deepseek-chat / gemini-2.5-flash"
                className="w-full themed-input rounded-xl px-3 py-2 font-mono text-xs"
              />
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-sub mb-1">
                关联提供商（可选）
              </label>
              <select
                value={provider}
                onChange={(e) => {
                  const nextProv = e.target.value;
                  setProvider(nextProv);
                  if (nextProv && !baseUrl.trim()) {
                    const found = providers.find((p) => p.id === nextProv);
                    if (found?.base_url) setBaseUrl(found.base_url);
                  }
                }}
                className="w-full themed-input rounded-xl px-3 py-2 text-xs"
              >
                <option value="">手动输入（不套用提供商）</option>
                {providers.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.id}
                    {p.has_api_key ? "（已有 Key）" : ""}
                  </option>
                ))}
              </select>
              {selectedProvider && (
                <p className="text-[10px] text-muted mt-1 truncate">
                  提供商地址：{selectedProvider.base_url || "未填"} ·{" "}
                  {selectedProvider.has_api_key ? "可继承提供商 Key" : "提供商未设 Key"}
                </p>
              )}
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-sub mb-1">
                接口风格 (api_style)
              </label>
              <select
                value={
                  API_STYLE_OPTIONS.some((o) => o.value === apiStyle) ? apiStyle : "__custom__"
                }
                onChange={(e) => {
                  if (e.target.value !== "__custom__") setApiStyle(e.target.value);
                }}
                className="w-full themed-input rounded-xl px-3 py-2 text-xs"
              >
                {API_STYLE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
                {!API_STYLE_OPTIONS.some((o) => o.value === apiStyle) && (
                  <option value="__custom__">{apiStyle}（自定义）</option>
                )}
              </select>
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-sub mb-1">
              Base URL {!selectedProvider?.base_url && <span className="text-rose-400">*</span>}
            </label>
            <input
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder={
                selectedProvider?.base_url
                  ? `留空则继承提供商地址 (${selectedProvider.base_url})`
                  : "https://api.example.com/v1 或 https://open.bigmodel.cn/api/paas/v4"
              }
              className="w-full themed-input rounded-xl px-3 py-2 font-mono text-xs"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-[11px] font-semibold text-sub">API Key</label>
                {initial?.has_api_key && (
                  <div className="flex items-center gap-1.5">
                    {!clearApiKey ? (
                      <span className="px-1.5 py-0.5 rounded text-[10px] border badge-ok">
                        已保存
                      </span>
                    ) : (
                      <span className="px-1.5 py-0.5 rounded text-[10px] border badge-warn">
                        保存时清除
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        setClearApiKey((v) => !v);
                        setApiKey("");
                      }}
                      className="text-[10px] text-rose-400 hover:underline"
                    >
                      {clearApiKey ? "撤销清除" : "清除密钥"}
                    </button>
                  </div>
                )}
              </div>
              <div className="relative">
                <input
                  type={showKey ? "text" : "password"}
                  value={apiKey}
                  disabled={clearApiKey}
                  onChange={(e) => {
                    setApiKey(e.target.value);
                    if (clearApiKey) setClearApiKey(false);
                  }}
                  placeholder={
                    clearApiKey
                      ? "将在保存时清空此模型专属密钥"
                      : initial?.has_api_key
                        ? "留空保持原密钥不变，输入新值则替换"
                        : "sk-...（若已选提供商可留空继承）"
                  }
                  className="w-full themed-input rounded-xl pl-3 pr-9 py-2 font-mono text-xs disabled:opacity-50"
                />
                <button
                  type="button"
                  onClick={() => setShowKey((s) => !s)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted hover:text-main"
                  title={showKey ? "隐藏" : "显示"}
                >
                  {showKey ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                </button>
              </div>
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-sub mb-1">
                Key 环境变量（可选）
              </label>
              <input
                value={apiKeyEnv}
                onChange={(e) => setApiKeyEnv(e.target.value)}
                placeholder="例如: DEEPSEEK_API_KEY,OPENAI_API_KEY"
                className="w-full themed-input rounded-xl px-3 py-2 font-mono text-xs"
              />
            </div>
          </div>

          {/* Purposes */}
          <div className="soft-panel rounded-xl p-3.5 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-semibold text-main">模型能力标签</span>
              <span className="text-[10px] text-muted">
                主对话模型勾选「视觉」后可直接看图，不必再配识图槽位
              </span>
            </div>
            <div className="flex flex-wrap gap-2">
              {options.map((opt) => {
                const active = purposes.includes(opt.id);
                return (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => togglePurpose(opt.id)}
                    className={`px-3 py-1.5 rounded-xl text-xs font-medium border transition ${
                      active
                        ? "accent-btn border-transparent shadow-sm"
                        : "themed-input text-sub hover:text-main"
                    }`}
                  >
                    {active ? "✓ " : ""}
                    {opt.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Image Gen Fields */}
          {showImageFields && (
            <div className="soft-panel rounded-xl p-3.5 space-y-3">
              <div className="text-[11px] font-semibold text-main">🎨 生图专用接口（可选）</div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                <div>
                  <label className="block text-[10px] text-muted mb-1">文生图路径</label>
                  <input
                    value={endpointPath}
                    onChange={(e) => setEndpointPath(e.target.value)}
                    placeholder="/v1/images/generations"
                    className="w-full themed-input rounded-lg px-2.5 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[10px] text-muted mb-1">图生图路径</label>
                  <input
                    value={editEndpointPath}
                    onChange={(e) => setEditEndpointPath(e.target.value)}
                    placeholder="/v1/images/edits"
                    className="w-full themed-input rounded-lg px-2.5 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[10px] text-muted mb-1">api_mode</label>
                  <input
                    value={apiMode}
                    onChange={(e) => setApiMode(e.target.value)}
                    placeholder="images / chat"
                    className="w-full themed-input rounded-lg px-2.5 py-1.5 font-mono text-xs"
                  />
                </div>
              </div>
            </div>
          )}

          {/* Embedding Fields */}
          {showEmbeddingFields && (
            <div className="soft-panel rounded-xl p-3.5 space-y-3">
              <div className="text-[11px] font-semibold text-main">📐 向量专用接口（可选）</div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <div>
                  <label className="block text-[10px] text-muted mb-1">完整接口 URL</label>
                  <input
                    value={embeddingApiUrl}
                    onChange={(e) => setEmbeddingApiUrl(e.target.value)}
                    placeholder="https://host/v1/embeddings"
                    className="w-full themed-input rounded-lg px-2.5 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[10px] text-muted mb-1">嵌入路径</label>
                  <input
                    value={embeddingEndpointPath}
                    onChange={(e) => setEmbeddingEndpointPath(e.target.value)}
                    placeholder="/embeddings"
                    className="w-full themed-input rounded-lg px-2.5 py-1.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[10px] text-muted mb-1">向量维度</label>
                  <input
                    type="number"
                    min={0}
                    max={65536}
                    value={embeddingDimension}
                    onChange={(e) => setEmbeddingDimension(e.target.value)}
                    placeholder="例如: 1024 / 1536"
                    className="w-full themed-input rounded-lg px-2.5 py-1.5 font-mono text-xs"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[10px] text-muted mb-1">Provider</label>
                    <select
                      value={embeddingProvider}
                      onChange={(e) => setEmbeddingProvider(e.target.value)}
                      className="w-full themed-input rounded-lg px-2 py-1.5 text-xs"
                    >
                      <option value="openai_compatible">openai_compatible</option>
                      <option value="ollama">ollama</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[10px] text-muted mb-1">超时（秒）</label>
                    <input
                      type="number"
                      min={1}
                      max={300}
                      value={embeddingTimeout}
                      onChange={(e) => setEmbeddingTimeout(e.target.value)}
                      className="w-full themed-input rounded-lg px-2 py-1.5 font-mono text-xs"
                    />
                  </div>
                </div>
              </div>
            </div>
          )}

          <div>
            <label className="block text-[11px] font-semibold text-sub mb-1">备注（可选）</label>
            <input
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="例如: 免费额度 / 日常主聊主力"
              className="w-full themed-input rounded-xl px-3 py-2 text-xs"
            />
          </div>
        </div>

        {/* Footer */}
        <div className="px-5 py-3.5 border-t themed-divider flex flex-wrap items-center justify-between gap-2 shrink-0">
          <div className="flex items-center gap-2 min-w-0">
            <button
              type="button"
              disabled={probing || saving}
              onClick={handleProbe}
              className="px-3 py-1.5 rounded-xl text-xs soft-panel text-sub hover:text-main flex items-center gap-1.5 disabled:opacity-50"
            >
              {probing ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <PlugZap className="w-3.5 h-3.5" />
              )}
              测试连接
            </button>
            {probeResult && (
              <span
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] border truncate max-w-[260px] ${
                  probeResult.ok ? "badge-ok" : "badge-err"
                }`}
                title={probeResult.message}
              >
                {probeResult.ok ? (
                  <CheckCircle2 className="w-3 h-3 shrink-0" />
                ) : (
                  <XCircle className="w-3 h-3 shrink-0" />
                )}
                {probeResult.status ? `${probeResult.status} · ` : ""}
                {probeResult.latency_ms ? `${probeResult.latency_ms}ms · ` : ""}
                {probeResult.message}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-3.5 py-1.5 rounded-xl text-xs soft-panel text-sub hover:text-main"
            >
              取消
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={handleSave}
              className="px-4 py-1.5 rounded-xl text-xs font-semibold accent-btn shadow-md hover:opacity-90 flex items-center gap-1.5 disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              {saving ? "保存中..." : "保存配置"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

interface ProviderModalProps {
  initial?: ProviderCatalogItem | null;
  onClose: () => void;
  onSaved: (data: ModelsCatalogData, message: string) => void;
}

export const ProviderEditorModal: React.FC<ProviderModalProps> = ({
  initial,
  onClose,
  onSaved,
}) => {
  const isEdit = Boolean(initial?.id);
  const [id, setId] = useState(initial?.id || "");
  const [baseUrl, setBaseUrl] = useState(initial?.base_url || "");
  const [apiKey, setApiKey] = useState("");
  const [clearApiKey, setClearApiKey] = useState(false);
  const [showKey, setShowKey] = useState(false);
  const [notes, setNotes] = useState(initial?.notes || "");
  const [saving, setSaving] = useState(false);
  const [probing, setProbing] = useState(false);
  const [probeResult, setProbeResult] = useState<ModelProbeResult | null>(null);
  const [error, setError] = useState("");

  const buildSecretPayload = () => {
    if (clearApiKey) return { action: "clear" };
    if (apiKey.trim()) return { action: "replace", value: apiKey.trim() };
    return { action: "keep" };
  };

  const handleProbe = async () => {
    setProbing(true);
    setProbeResult(null);
    setError("");
    try {
      const res = await api.probeModel({
        provider: initial?.id || id.trim(),
        base_url: baseUrl.trim(),
        api_key: buildSecretPayload(),
      });
      if (res.ok && res.data) {
        setProbeResult(res.data);
      } else {
        setProbeResult({
          ok: false,
          latency_ms: 0,
          status: 0,
          message: res.error || "测试请求失败",
        });
      }
    } finally {
      setProbing(false);
    }
  };

  const handleSave = async () => {
    const cleanId = id.trim();
    if (!cleanId) {
      setError("提供商名称不能为空");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const res = await api.upsertProvider({
        id: cleanId,
        original_id: initial?.id || "",
        base_url: baseUrl.trim(),
        api_key: buildSecretPayload(),
        notes: notes.trim(),
      });
      if (res.ok && res.data) {
        onSaved(
          res.data,
          isEdit
            ? `✅ 提供商「${cleanId}」已更新`
            : `✅ 已添加提供商「${cleanId}」`
        );
      } else {
        const errCode = res.error || "未知错误";
        setError(
          errCode === "id_exists"
            ? `提供商「${cleanId}」已存在`
            : `保存失败：${errCode}`
        );
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-sm p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="glass-card rounded-2xl w-full max-w-lg flex flex-col overflow-hidden shadow-2xl border themed-divider">
        <div className="px-5 py-4 border-b themed-divider flex items-center justify-between gap-3">
          <h3 className="text-sm font-bold text-main">
            {isEdit ? `编辑提供商 · ${initial?.id}` : "添加提供商"}
          </h3>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-muted hover:text-main"
            title="关闭"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-3.5 text-xs">
          {error && (
            <div className="rounded-xl border px-3.5 py-2.5 badge-err text-xs font-medium">
              {error}
            </div>
          )}

          <div>
            <label className="block text-[11px] font-semibold text-sub mb-1">
              提供商名称 <span className="text-rose-400">*</span>
            </label>
            <input
              value={id}
              onChange={(e) => setId(e.target.value)}
              placeholder="例如: SiliconFlow / DeepSeek-Official / OpenRouter"
              className="w-full themed-input rounded-xl px-3 py-2 font-mono text-xs"
            />
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-sub mb-1">Base URL</label>
            <input
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://api.example.com/v1"
              className="w-full themed-input rounded-xl px-3 py-2 font-mono text-xs"
            />
          </div>

          <div>
            <div className="flex items-center justify-between mb-1">
              <label className="text-[11px] font-semibold text-sub">API Key</label>
              {initial?.has_api_key && (
                <div className="flex items-center gap-1.5">
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] border ${
                      clearApiKey ? "badge-warn" : "badge-ok"
                    }`}
                  >
                    {clearApiKey ? "保存时清除" : "已保存"}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setClearApiKey((v) => !v);
                      setApiKey("");
                    }}
                    className="text-[10px] text-rose-400 hover:underline"
                  >
                    {clearApiKey ? "撤销清除" : "清除密钥"}
                  </button>
                </div>
              )}
            </div>
            <div className="relative">
              <input
                type={showKey ? "text" : "password"}
                value={apiKey}
                disabled={clearApiKey}
                onChange={(e) => {
                  setApiKey(e.target.value);
                  if (clearApiKey) setClearApiKey(false);
                }}
                placeholder={
                  initial?.has_api_key ? "留空保持原密钥不变，输入新值则替换" : "sk-..."
                }
                className="w-full themed-input rounded-xl pl-3 pr-9 py-2 font-mono text-xs disabled:opacity-50"
              />
              <button
                type="button"
                onClick={() => setShowKey((s) => !s)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted hover:text-main"
              >
                {showKey ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
              </button>
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-sub mb-1">备注（可选）</label>
            <input
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="例如: 中转站主账号"
              className="w-full themed-input rounded-xl px-3 py-2 text-xs"
            />
          </div>
        </div>

        <div className="px-5 py-3.5 border-t themed-divider flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <button
              type="button"
              disabled={probing || saving}
              onClick={handleProbe}
              className="px-3 py-1.5 rounded-xl text-xs soft-panel text-sub hover:text-main flex items-center gap-1.5 disabled:opacity-50"
            >
              {probing ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <PlugZap className="w-3.5 h-3.5" />
              )}
              测试连接
            </button>
            {probeResult && (
              <span
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] border truncate max-w-[200px] ${
                  probeResult.ok ? "badge-ok" : "badge-err"
                }`}
                title={probeResult.message}
              >
                {probeResult.status ? `${probeResult.status} · ` : ""}
                {probeResult.message}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-3.5 py-1.5 rounded-xl text-xs soft-panel text-sub hover:text-main"
            >
              取消
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={handleSave}
              className="px-4 py-1.5 rounded-xl text-xs font-semibold accent-btn shadow-md hover:opacity-90 flex items-center gap-1.5 disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              {saving ? "保存中..." : "保存"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
