import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  CalendarDays,
  CheckCircle2,
  CloudSun,
  Code2,
  Coins,
  Compass,
  Flame,
  KeyRound,
  MapPin,
  Newspaper,
  Play,
  Plus,
  RefreshCw,
  Save,
  Sparkles,
  Tv,
  Wand2,
  Wrench,
  AlertCircle,
} from "lucide-react";
import {
  api,
  type InfoSourceEndpoint,
  type InfoSourceQueryResult,
  type InfoSourcesOverviewData,
} from "../api";

interface Props {
  onOverviewRefresh?: () => void;
}

type SubTab = "query" | "manage";

interface QuickCapDef {
  id: string;
  label: string;
  desc: string;
  icon: React.FC<{ className?: string }>;
  kind: "weather" | "fx" | "list" | "simple";
}

const QUICK_CAPS: QuickCapDef[] = [
  { id: "weather_now", label: "实况天气", desc: "当前气温、体感与风力", icon: CloudSun, kind: "weather" },
  { id: "weather_7d", label: "未来天气", desc: "近 7 日温差与降雨预报", icon: CloudSun, kind: "weather" },
  { id: "today_anime", label: "今日新番", desc: "当天播出的番剧清单", icon: Tv, kind: "list" },
  { id: "holiday", label: "近期节假日", desc: "法定假日与调休倒计时", icon: CalendarDays, kind: "list" },
  { id: "exchange_rate", label: "参考汇率", desc: "实时外币汇率与换算", icon: Coins, kind: "fx" },
  { id: "world_news", label: "世界早报", desc: "每日 60 秒要闻摘要", icon: Newspaper, kind: "list" },
  { id: "it_news", label: "科技资讯", desc: "近期科技与开源动态", icon: Compass, kind: "list" },
  { id: "bili_hot", label: "B 站热搜", desc: "当下热门讨论话题", icon: Flame, kind: "list" },
  { id: "hitokoto", label: "每日一言", desc: "随机灵感短句", icon: Sparkles, kind: "simple" },
  { id: "lunar", label: "农历黄历", desc: "农历日期与节气", icon: CalendarDays, kind: "simple" },
];

const CURRENCIES = ["USD", "CNY", "JPY", "EUR", "HKD", "GBP", "TWD", "KRW"];

const EMPTY_ENDPOINT: InfoSourceEndpoint = {
  id: "",
  name: "",
  method: "GET",
  path: "",
  params: {},
  cache_ttl_sec: 600,
};

function formatUnknownItem(item: unknown, idx: number): { title: string; subtitle?: string; badge?: string } {
  if (typeof item === "string") return { title: item };
  if (item && typeof item === "object") {
    const row = item as Record<string, unknown>;
    const title = String(
      row.title || row.name_cn || row.name || row.keyword || row.show_name || row.hitokoto || row.date || `#${idx + 1}`
    );
    const subParts: string[] = [];
    if (row.air_time || row.time) subParts.push(String(row.air_time || row.time));
    if (row.date && row.date !== title) subParts.push(String(row.date));
    if (row.wea || row.weather) subParts.push(String(row.wea || row.weather));
    if (row.tem1 || row.tem2 || row.temp_max || row.temp_min) {
      const lo = row.tem2 ?? row.temp_min ?? "";
      const hi = row.tem1 ?? row.temp_max ?? "";
      subParts.push(`${lo}~${hi}℃`);
    }
    if (row.from || row.source) subParts.push(String(row.from || row.source));
    if (row.url) subParts.push(String(row.url));
    let badge: string | undefined;
    if (typeof row.days_left === "number") {
      badge = row.days_left === 0 ? "今天" : `${row.days_left} 天后`;
    } else if (row.is_off_day === 0) {
      badge = "调休上班";
    } else if (row.episode) {
      badge = `第 ${row.episode} 集`;
    }
    return { title, subtitle: subParts.filter(Boolean).join(" · "), badge };
  }
  return { title: String(item ?? "") };
}

export const InfoCenterTab: React.FC<Props> = ({ onOverviewRefresh }) => {
  const [subTab, setSubTab] = useState<SubTab>("query");
  const [overview, setOverview] = useState<InfoSourcesOverviewData | null>(null);
  const [providerId, setProviderId] = useState("alapi");
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // Quick config states
  const [defaultCity, setDefaultCity] = useState("");
  const [savingCity, setSavingCity] = useState(false);
  const [tokenInput, setTokenInput] = useState("");
  const [savingToken, setSavingToken] = useState(false);

  // Quick query states
  const [selectedCap, setSelectedCap] = useState<string>("weather_now");
  const [queryCity, setQueryCity] = useState("");
  const [queryLimit, setQueryLimit] = useState(8);
  const [fxBase, setFxBase] = useState("USD");
  const [fxTarget, setFxTarget] = useState("CNY");
  const [fxAmount, setFxAmount] = useState("100");
  const [querying, setQuerying] = useState(false);
  const [resultsByCap, setResultsByCap] = useState<Record<string, InfoSourceQueryResult>>({});
  const [showRawJson, setShowRawJson] = useState(false);
  const queryResult = resultsByCap[selectedCap] || null;

  // Manage endpoints states
  const [selectedEndpointId, setSelectedEndpointId] = useState("");
  const [endpointForm, setEndpointForm] = useState<InfoSourceEndpoint>(EMPTY_ENDPOINT);
  const [paramsText, setParamsText] = useState("{}");
  const [testParamsText, setTestParamsText] = useState("{}");
  const [draftText, setDraftText] = useState("");
  const [draftOpen, setDraftOpen] = useState(false);
  const [buildingDraft, setBuildingDraft] = useState(false);
  const [savingEndpoint, setSavingEndpoint] = useState(false);
  const [testingEndpoint, setTestingEndpoint] = useState(false);
  const [testResult, setTestResult] = useState<InfoSourceQueryResult | null>(null);

  // Add/edit provider panel
  const [providerEditorOpen, setProviderEditorOpen] = useState(false);
  const [providerForm, setProviderForm] = useState({ id: "", name: "", base_url: "", token_param: "token" });
  const [savingProvider, setSavingProvider] = useState(false);

  const loadOverview = useCallback(async (targetProvider = "") => {
    setLoading(true);
    try {
      const res = await api.getInfoSourcesOverview(targetProvider);
      if (res.ok && res.data) {
        setOverview(res.data);
        setProviderId(res.data.provider_id);
        setDefaultCity(res.data.default_city || "");
        setProviderForm({
          id: res.data.provider.id,
          name: res.data.provider.name,
          base_url: res.data.provider.base_url,
          token_param: res.data.provider.token_param,
        });
      } else {
        setNotice({ kind: "err", text: `加载信息查询中心失败：${res.error || "未知错误"}` });
      }
    } catch (err) {
      setNotice({ kind: "err", text: `加载信息查询中心失败：${String(err)}` });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadOverview("");
  }, [loadOverview]);

  const capMap = useMemo(() => {
    const map = new Map<string, boolean>();
    for (const item of overview?.capabilities || []) {
      map.set(item.id, item.available);
    }
    return map;
  }, [overview]);

  const activeCapDef = useMemo(
    () => QUICK_CAPS.find((c) => c.id === selectedCap) || QUICK_CAPS[0],
    [selectedCap]
  );

  const handleSaveCity = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingCity(true);
    setNotice(null);
    try {
      const res = await api.saveInfoSourceSettings(defaultCity.trim());
      if (res.ok) {
        setNotice({
          kind: "ok",
          text: defaultCity.trim()
            ? `默认天气城市已保存为「${defaultCity.trim()}」，对话查天气与角色每日小日常天气已即时生效`
            : "已清空默认天气城市",
        });
        await loadOverview(providerId);
        onOverviewRefresh?.();
      } else {
        setNotice({ kind: "err", text: `保存城市失败：${res.error || "未知错误"}` });
      }
    } finally {
      setSavingCity(false);
    }
  };

  const handleSaveToken = async (action: "replace" | "clear") => {
    if (action === "replace" && !tokenInput.trim()) {
      setNotice({ kind: "err", text: "请先输入新的 API Token" });
      return;
    }
    setSavingToken(true);
    setNotice(null);
    try {
      const payload = action === "clear" ? { action: "clear" as const } : { action: "replace" as const, value: tokenInput.trim() };
      const res = await api.updateInfoSourceToken(providerId, payload);
      if (res.ok) {
        setTokenInput("");
        setNotice({
          kind: "ok",
          text: action === "clear" ? `已清除 ${providerId} 的 API Token` : `已保存 ${providerId} 的 API Token 并刷新信息源`,
        });
        await loadOverview(providerId);
      } else {
        setNotice({ kind: "err", text: `更新 Token 失败：${res.error || "未知错误"}` });
      }
    } finally {
      setSavingToken(false);
    }
  };

  const handleRunQuickQuery = async (capOverride?: string) => {
    const cap = capOverride || selectedCap;
    const def = QUICK_CAPS.find((c) => c.id === cap) || activeCapDef;
    setSelectedCap(cap);
    setQuerying(true);
    setNotice(null);
    try {
      const payload: Parameters<typeof api.queryInfoSource>[0] = { capability: cap };
      if (def.kind === "weather") {
        const city = (queryCity || defaultCity).trim();
        if (city) payload.city = city;
      } else if (def.kind === "list") {
        payload.limit = queryLimit;
      } else if (def.kind === "fx") {
        payload.base = fxBase;
        payload.target = fxTarget;
        const amt = Number(fxAmount);
        if (!Number.isNaN(amt) && amt > 0) payload.amount = amt;
      }
      const res = await api.queryInfoSource(payload);
      if (res.ok && res.data) {
        setResultsByCap((prev) => ({ ...prev, [cap]: res.data! }));
      } else {
        setResultsByCap((prev) => ({
          ...prev,
          [cap]: {
            ok: false,
            provider: "",
            capability: cap,
            summary: "",
            error: res.error || "查询失败",
            data: null,
          },
        }));
      }
    } catch (err) {
      setResultsByCap((prev) => ({
        ...prev,
        [cap]: {
          ok: false,
          provider: "",
          capability: cap,
          summary: "",
          error: String(err),
          data: null,
        },
      }));
    } finally {
      setQuerying(false);
    }
  };

  const handleSelectEndpoint = async (epId: string) => {
    setSelectedEndpointId(epId);
    setTestResult(null);
    try {
      const res = await api.getInfoSourceEndpoint(epId, providerId);
      if (res.ok && res.data) {
        setEndpointForm(res.data);
        setParamsText(JSON.stringify(res.data.params || {}, null, 2));
        setTestParamsText(JSON.stringify(res.data.params || {}, null, 2));
      } else {
        setNotice({ kind: "err", text: `读取接口配置失败：${res.error || "not_found"}` });
      }
    } catch (err) {
      setNotice({ kind: "err", text: `读取接口配置失败：${String(err)}` });
    }
  };

  const handleNewEndpoint = () => {
    setSelectedEndpointId("");
    setEndpointForm({ ...EMPTY_ENDPOINT });
    setParamsText("{}");
    setTestParamsText("{}");
    setTestResult(null);
  };

  const handleBuildDraft = async () => {
    if (!draftText.trim()) return;
    setBuildingDraft(true);
    setNotice(null);
    try {
      const res = await api.buildInfoSourceDraft(draftText);
      if (res.ok && res.data) {
        setEndpointForm(res.data);
        setParamsText(JSON.stringify(res.data.params || {}, null, 2));
        setTestParamsText(JSON.stringify(res.data.params || {}, null, 2));
        setDraftOpen(false);
        setNotice({ kind: "ok", text: `已根据文档自动生成草稿「${res.data.id || res.data.name}」，可测试后保存` });
      } else {
        setNotice({ kind: "err", text: `解析文档失败：${res.error || "未知错误"}` });
      }
    } finally {
      setBuildingDraft(false);
    }
  };

  const parseJsonObject = (raw: string, label: string): Record<string, unknown> | null => {
    const trimmed = raw.trim();
    if (!trimmed) return {};
    try {
      const parsed = JSON.parse(trimmed);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        setNotice({ kind: "err", text: `${label} 必须是 JSON 对象（例如 {"city": "上海"}）` });
        return null;
      }
      return parsed as Record<string, unknown>;
    } catch (err) {
      setNotice({ kind: "err", text: `${label} JSON 格式有误：${String(err)}` });
      return null;
    }
  };

  const handleSaveEndpoint = async (e: React.FormEvent) => {
    e.preventDefault();
    const params = parseJsonObject(paramsText, "默认参数");
    if (!params) return;
    setSavingEndpoint(true);
    setNotice(null);
    try {
      const res = await api.saveInfoSourceEndpoint({
        provider_id: providerId,
        id: endpointForm.id.trim(),
        name: endpointForm.name.trim() || endpointForm.id.trim(),
        method: endpointForm.method.toUpperCase(),
        path: endpointForm.path.trim(),
        params,
        cache_ttl_sec: Math.max(0, Number(endpointForm.cache_ttl_sec) || 0),
      });
      if (res.ok && res.data) {
        setSelectedEndpointId(res.data.id);
        setEndpointForm(res.data);
        setNotice({ kind: "ok", text: `接口「${res.data.id}」已保存并热生效` });
        await loadOverview(providerId);
      } else {
        setNotice({ kind: "err", text: `保存接口失败：${res.error || "未知错误"}` });
      }
    } finally {
      setSavingEndpoint(false);
    }
  };

  const handleTestEndpoint = async () => {
    const defaultParams = parseJsonObject(paramsText, "默认参数");
    const testParams = parseJsonObject(testParamsText, "测试参数");
    if (!defaultParams || !testParams) return;
    setTestingEndpoint(true);
    setNotice(null);
    try {
      const res = await api.testInfoSourceEndpoint({
        provider_id: providerId,
        id: endpointForm.id.trim(),
        endpoint: {
          ...endpointForm,
          id: endpointForm.id.trim() || "draft_test",
          name: endpointForm.name.trim() || endpointForm.id.trim() || "Draft Test",
          method: endpointForm.method.toUpperCase(),
          path: endpointForm.path.trim(),
          params: defaultParams,
          cache_ttl_sec: Math.max(0, Number(endpointForm.cache_ttl_sec) || 0),
        },
        params: testParams,
      });
      if (res.ok && res.data) {
        setTestResult(res.data);
      } else {
        setTestResult({
          ok: false,
          provider: providerId,
          capability: endpointForm.id,
          summary: "",
          error: res.error || "测试失败",
          data: null,
        });
      }
    } finally {
      setTestingEndpoint(false);
    }
  };

  const handleSaveProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingProvider(true);
    setNotice(null);
    try {
      const res = await api.saveInfoSourceProvider({
        id: providerForm.id.trim(),
        name: providerForm.name.trim() || providerForm.id.trim(),
        base_url: providerForm.base_url.trim(),
        token_param: providerForm.token_param.trim(),
      });
      if (res.ok && res.data) {
        setNotice({ kind: "ok", text: `信息源「${res.data.name} (${res.data.id})」已保存` });
        setProviderEditorOpen(false);
        await loadOverview(res.data.id);
      } else {
        setNotice({ kind: "err", text: `保存信息源失败：${res.error || "未知错误"}` });
      }
    } finally {
      setSavingProvider(false);
    }
  };

  const renderQueryResultBody = (res: InfoSourceQueryResult) => {
    if (!res.ok) {
      return (
        <div className="rounded-xl border px-4 py-3 text-xs badge-err flex items-start gap-2">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <div>
            <div className="font-semibold">查询未成功</div>
            <div className="mt-0.5 opacity-90">{res.error || "未返回有效数据"}</div>
          </div>
        </div>
      );
    }

    const d = res.data;
    const isList = Array.isArray(d);
    const isObj = Boolean(d && typeof d === "object" && !isList);

    return (
      <div className="space-y-3">
        {res.summary && (
          <div className="soft-panel rounded-xl px-4 py-3 text-sm font-medium text-main whitespace-pre-wrap leading-relaxed">
            {res.summary}
          </div>
        )}

        {isList && d.length > 0 && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            {d.map((item, i) => {
              const card = formatUnknownItem(item, i);
              const imgUrl =
                item && typeof item === "object" && typeof (item as Record<string, unknown>).image === "string"
                  ? String((item as Record<string, unknown>).image)
                  : "";
              return (
                <div key={i} className="soft-panel rounded-xl px-3.5 py-2.5 flex items-start justify-between gap-3">
                  <div className="flex items-start gap-2.5 min-w-0">
                    {imgUrl && (
                      <img
                        src={imgUrl}
                        alt={card.title}
                        loading="lazy"
                        className="w-10 h-14 rounded-lg object-cover shrink-0 border themed-divider"
                      />
                    )}
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-main leading-snug break-words">
                        <span className="text-muted font-mono mr-1.5">{i + 1}.</span>
                        {card.title}
                      </div>
                      {card.subtitle && (
                        <div className="text-[11px] text-muted mt-1 break-all">{card.subtitle}</div>
                      )}
                    </div>
                  </div>
                  {card.badge && (
                    <span className="shrink-0 text-[10px] px-2 py-0.5 rounded-full badge-ok font-medium">
                      {card.badge}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {isObj && !res.summary && (
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
            {Object.entries(d as Record<string, unknown>)
              .filter(([, v]) => v !== null && v !== undefined && typeof v !== "object")
              .slice(0, 12)
              .map(([k, v]) => (
                <div key={k} className="soft-panel rounded-xl px-3 py-2">
                  <div className="text-[10px] text-muted font-mono">{k}</div>
                  <div className="text-xs font-semibold text-main mt-0.5 break-words">{String(v)}</div>
                </div>
              ))}
          </div>
        )}

        <div>
          <button
            type="button"
            onClick={() => setShowRawJson((v) => !v)}
            className="text-[11px] text-muted hover:text-main flex items-center gap-1 transition"
          >
            <Code2 className="w-3.5 h-3.5" />
            {showRawJson ? "收起原始 JSON" : "查看原始 JSON 数据"}
          </button>
          {showRawJson && (
            <pre className="mt-2 p-3 rounded-xl soft-panel text-[11px] font-mono text-sub overflow-x-auto max-h-72">
              {JSON.stringify(d, null, 2)}
            </pre>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      {notice && (
        <div
          className={`rounded-xl border px-4 py-2.5 text-xs font-medium ${
            notice.kind === "ok" ? "badge-ok" : "badge-err"
          }`}
        >
          {notice.text}
        </div>
      )}

      {/* Top Row: Default City + Token Status */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        <form onSubmit={handleSaveCity} className="xl:col-span-6 glass-card rounded-2xl p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-main">
              <MapPin className="w-4 h-4" style={{ color: "var(--accent)" }} />
              默认天气城市（对话查天气 &amp; 角色每日小日常联动）
            </div>
            <span
              className={`text-[10px] px-2 py-0.5 rounded-full font-medium ${
                overview?.default_city ? "badge-ok" : "soft-panel text-muted"
              }`}
            >
              {overview?.default_city ? `当前：${overview.default_city}` : "未设置"}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={defaultCity}
              onChange={(e) => setDefaultCity(e.target.value)}
              placeholder="例如：上海、北京、杭州、深圳"
              className="flex-1 themed-input rounded-xl px-3 py-2 text-xs"
            />
            <button
              type="submit"
              disabled={savingCity}
              className="px-3.5 py-2 rounded-xl text-xs font-semibold text-white flex items-center gap-1.5 transition disabled:opacity-50"
              style={{ background: "var(--accent)" }}
            >
              <Save className="w-3.5 h-3.5" />
              {savingCity ? "保存中..." : "保存城市"}
            </button>
          </div>
          <p className="text-[11px] text-muted">
            设置后，发送 `/api 天气` 或角色后台生成每日小日常时会自动获取该城市的实况天气。
          </p>
        </form>

        <div className="xl:col-span-6 glass-card rounded-2xl p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-main">
              <KeyRound className="w-4 h-4" style={{ color: "var(--accent)" }} />
              信息源凭据（{overview?.provider?.name || providerId}）
            </div>
            <span
              className={`text-[10px] px-2 py-0.5 rounded-full font-medium ${
                overview?.has_token ? "badge-ok" : "soft-panel text-muted"
              }`}
            >
              {overview?.has_token ? "已配置 Token" : "未配置 Token"}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <select
              value={providerId}
              onChange={(e) => {
                const next = e.target.value;
                setProviderId(next);
                setSelectedEndpointId("");
                loadOverview(next);
              }}
              className="themed-input rounded-xl px-2.5 py-2 text-xs w-32 shrink-0"
            >
              {(overview?.providers || [{ id: "alapi", name: "ALAPI" }]).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <input
              type="password"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder={overview?.has_token ? "已保存（输入新 Token 覆盖）" : "粘贴 API Token"}
              className="flex-1 themed-input rounded-xl px-3 py-2 text-xs font-mono"
            />
            <button
              type="button"
              disabled={savingToken}
              onClick={() => handleSaveToken("replace")}
              className="px-3 py-2 rounded-xl text-xs font-semibold text-white transition disabled:opacity-50"
              style={{ background: "var(--accent)" }}
            >
              保存
            </button>
            {overview?.has_token && (
              <button
                type="button"
                disabled={savingToken}
                onClick={() => handleSaveToken("clear")}
                className="px-2.5 py-2 rounded-xl text-xs soft-panel text-sub hover:text-main transition"
              >
                清空
              </button>
            )}
          </div>
          <p className="text-[11px] text-muted">
            Token 安全加密存储在本地密钥库中，不会回显明文；公共数据源（新番/汇率/部分天气）无 Token 也可使用。
          </p>
        </div>
      </div>

      {/* Sub-tab Switcher */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div className="inline-flex p-1 rounded-xl soft-panel gap-1">
          <button
            type="button"
            onClick={() => setSubTab("query")}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition ${
              subTab === "query" ? "nav-active" : "nav-idle"
            }`}
          >
            <Compass className="w-3.5 h-3.5" />
            在线快捷查询
          </button>
          <button
            type="button"
            onClick={() => setSubTab("manage")}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition ${
              subTab === "manage" ? "nav-active" : "nav-idle"
            }`}
          >
            <Wrench className="w-3.5 h-3.5" />
            数据源与接口管理（{overview?.endpoints.length ?? 0}）
          </button>
        </div>

        <button
          type="button"
          onClick={() => loadOverview(providerId)}
          className="px-3 py-1.5 rounded-xl soft-panel text-xs text-sub hover:text-main flex items-center gap-1.5 transition"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新状态
        </button>
      </div>

      {/* SUB-TAB 1: Quick Live Query */}
      {subTab === "query" && (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
          <div className="xl:col-span-5 glass-card rounded-2xl p-4 space-y-3">
            <div className="text-xs font-semibold text-main">选择查询能力</div>
            <div className="grid grid-cols-2 gap-2">
              {QUICK_CAPS.map((cap) => {
                const Icon = cap.icon;
                const available = capMap.get(cap.id) ?? true;
                const active = selectedCap === cap.id;
                return (
                  <button
                    key={cap.id}
                    type="button"
                    onClick={() => {
                      setSelectedCap(cap.id);
                      setShowRawJson(false);
                    }}
                    className={`rounded-xl p-3 text-left transition border ${
                      active
                        ? "nav-active border-transparent"
                        : "soft-panel border-transparent hover:border-white/10"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="flex items-center gap-1.5 text-xs font-semibold">
                        <Icon className="w-3.5 h-3.5 shrink-0" />
                        {cap.label}
                      </span>
                      <span
                        className={`w-2 h-2 rounded-full ${
                          available ? "bg-emerald-400" : "bg-amber-400/60"
                        }`}
                        title={available ? "可用" : "需配置数据源"}
                      />
                    </div>
                    <div className="text-[10px] opacity-75 mt-1 truncate">{cap.desc}</div>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="xl:col-span-7 glass-card rounded-2xl p-5 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div>
                <div className="text-sm font-semibold text-main flex items-center gap-2">
                  {activeCapDef.label}
                  <span className="text-[10px] font-mono px-2 py-0.5 rounded-md soft-panel text-muted">
                    {activeCapDef.id}
                  </span>
                </div>
                <div className="text-[11px] text-muted mt-0.5">{activeCapDef.desc}</div>
              </div>
              <button
                type="button"
                disabled={querying}
                onClick={() => handleRunQuickQuery()}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-white flex items-center gap-1.5 transition disabled:opacity-50"
                style={{ background: "var(--accent)" }}
              >
                <Play className="w-3.5 h-3.5" />
                {querying ? "查询中..." : "立即查询"}
              </button>
            </div>

            {/* Dynamic parameter bar */}
            {activeCapDef.kind === "weather" && (
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  value={queryCity}
                  onChange={(e) => setQueryCity(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && handleRunQuickQuery()}
                  placeholder={
                    defaultCity ? `留空默认查「${defaultCity}」，也可输入其他城市` : "输入城市名，例如：上海"
                  }
                  className="flex-1 themed-input rounded-xl px-3 py-2 text-xs"
                />
              </div>
            )}

            {activeCapDef.kind === "list" && (
              <div className="flex items-center gap-3 text-xs text-sub">
                <span>返回条数</span>
                <input
                  type="number"
                  min={1}
                  max={50}
                  value={queryLimit}
                  onChange={(e) => setQueryLimit(Math.max(1, Math.min(50, Number(e.target.value) || 8)))}
                  className="w-20 themed-input rounded-xl px-2.5 py-1.5 text-xs font-mono"
                />
              </div>
            )}

            {activeCapDef.kind === "fx" && (
              <div className="flex items-center flex-wrap gap-2">
                <input
                  type="number"
                  value={fxAmount}
                  onChange={(e) => setFxAmount(e.target.value)}
                  className="w-24 themed-input rounded-xl px-2.5 py-1.5 text-xs font-mono"
                  placeholder="金额"
                />
                <select
                  value={fxBase}
                  onChange={(e) => setFxBase(e.target.value)}
                  className="themed-input rounded-xl px-2.5 py-1.5 text-xs font-mono"
                >
                  {CURRENCIES.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
                <span className="text-xs text-muted">→</span>
                <select
                  value={fxTarget}
                  onChange={(e) => setFxTarget(e.target.value)}
                  className="themed-input rounded-xl px-2.5 py-1.5 text-xs font-mono"
                >
                  {CURRENCIES.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
              </div>
            )}

            {/* Result Area */}
            {queryResult ? (
              <div className="space-y-3 pt-1">
                <div className="flex items-center justify-between text-[11px] text-muted">
                  <span className="flex items-center gap-1.5">
                    {queryResult.ok && <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />}
                    来源：<strong className="text-sub">{queryResult.provider || "—"}</strong>
                  </span>
                  <span>{queryResult.cached ? "命中本地缓存" : "实时拉取"}</span>
                </div>
                {renderQueryResultBody(queryResult)}
              </div>
            ) : (
              <div className="soft-panel rounded-xl py-12 text-center text-xs text-muted">
                点击右上角「立即查询」即可实时拉取并预览数据
              </div>
            )}
          </div>
        </div>
      )}

      {/* SUB-TAB 2: Endpoint & Provider Manager */}
      {subTab === "manage" && (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
          {/* Left: Provider & Endpoint list */}
          <div className="xl:col-span-4 glass-card rounded-2xl p-4 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="text-xs font-semibold text-main">接口端点列表</div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setProviderEditorOpen((v) => !v)}
                  className="px-2.5 py-1 rounded-lg soft-panel text-[11px] text-sub hover:text-main transition"
                >
                  配置源
                </button>
                <button
                  type="button"
                  onClick={handleNewEndpoint}
                  className="px-2.5 py-1 rounded-lg text-[11px] font-semibold text-white flex items-center gap-1"
                  style={{ background: "var(--accent)" }}
                >
                  <Plus className="w-3 h-3" />
                  新建
                </button>
              </div>
            </div>

            {providerEditorOpen && (
              <form onSubmit={handleSaveProvider} className="soft-panel rounded-xl p-3 space-y-2">
                <div className="text-[11px] font-semibold text-main">新增 / 编辑信息源 Provider</div>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="text"
                    value={providerForm.id}
                    onChange={(e) => setProviderForm((f) => ({ ...f, id: e.target.value }))}
                    placeholder="ID (如 alapi)"
                    className="themed-input rounded-lg px-2.5 py-1.5 text-xs font-mono"
                    required
                  />
                  <input
                    type="text"
                    value={providerForm.name}
                    onChange={(e) => setProviderForm((f) => ({ ...f, name: e.target.value }))}
                    placeholder="显示名称"
                    className="themed-input rounded-lg px-2.5 py-1.5 text-xs"
                  />
                </div>
                <input
                  type="text"
                  value={providerForm.base_url}
                  onChange={(e) => setProviderForm((f) => ({ ...f, base_url: e.target.value }))}
                  placeholder="Base URL，如 https://v3.alapi.cn"
                  className="w-full themed-input rounded-lg px-2.5 py-1.5 text-xs font-mono"
                />
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={providerForm.token_param}
                    onChange={(e) => setProviderForm((f) => ({ ...f, token_param: e.target.value }))}
                    placeholder="Token 参数名 (默认 token)"
                    className="flex-1 themed-input rounded-lg px-2.5 py-1.5 text-xs font-mono"
                  />
                  <button
                    type="submit"
                    disabled={savingProvider}
                    className="px-3 py-1.5 rounded-lg text-xs font-semibold text-white"
                    style={{ background: "var(--accent)" }}
                  >
                    {savingProvider ? "保存中" : "保存源"}
                  </button>
                </div>
              </form>
            )}

            <div className="text-[11px] text-muted font-mono truncate">
              Base: {overview?.provider?.base_url || "(未设置)"}
            </div>

            <div className="space-y-1.5 max-h-[420px] overflow-y-auto pr-1">
              {(overview?.endpoints || []).map((ep) => {
                const active = selectedEndpointId === ep.id;
                return (
                  <button
                    key={ep.id}
                    type="button"
                    onClick={() => handleSelectEndpoint(ep.id)}
                    className={`w-full rounded-xl px-3 py-2.5 text-left transition ${
                      active ? "nav-active" : "soft-panel hover:opacity-90"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold truncate">{ep.name || ep.id}</span>
                      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-black/15 shrink-0">
                        {ep.method}
                      </span>
                    </div>
                    <div className="text-[10px] font-mono opacity-75 mt-0.5 truncate">
                      {ep.id} · {ep.path}
                    </div>
                  </button>
                );
              })}
              {(!overview?.endpoints || overview.endpoints.length === 0) && (
                <div className="soft-panel rounded-xl py-8 text-center text-xs text-muted">
                  该信息源暂无接口端点，点右上角「新建」添加
                </div>
              )}
            </div>
          </div>

          {/* Right: Endpoint Editor + Draft Parser + Live Test */}
          <div className="xl:col-span-8 glass-card rounded-2xl p-5 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="text-sm font-semibold text-main">
                {selectedEndpointId ? `编辑接口：${selectedEndpointId}` : "新建接口端点"}
              </div>
              <button
                type="button"
                onClick={() => setDraftOpen((v) => !v)}
                className="px-3 py-1.5 rounded-xl soft-panel text-xs text-sub hover:text-main flex items-center gap-1.5 transition"
              >
                <Wand2 className="w-3.5 h-3.5" style={{ color: "var(--accent)" }} />
                {draftOpen ? "收起文档解析" : "粘贴文档自动生成草稿"}
              </button>
            </div>

            {draftOpen && (
              <div className="soft-panel rounded-xl p-3.5 space-y-2.5">
                <div className="text-xs font-medium text-main">
                  粘贴接口文档说明（例如 ALAPI 页面复制的接口地址、请求方式、参数表）
                </div>
                <textarea
                  rows={4}
                  value={draftText}
                  onChange={(e) => setDraftText(e.target.value)}
                  placeholder="直接粘贴接口文档文本..."
                  className="w-full themed-input rounded-xl p-2.5 text-xs font-mono"
                />
                <div className="flex justify-end">
                  <button
                    type="button"
                    disabled={buildingDraft || !draftText.trim()}
                    onClick={handleBuildDraft}
                    className="px-3.5 py-1.5 rounded-xl text-xs font-semibold text-white flex items-center gap-1.5 disabled:opacity-50"
                    style={{ background: "var(--accent)" }}
                  >
                    <Wand2 className="w-3.5 h-3.5" />
                    {buildingDraft ? "解析中..." : "解析填入表单"}
                  </button>
                </div>
              </div>
            )}

            <form onSubmit={handleSaveEndpoint} className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="space-y-1">
                  <span className="text-[11px] text-muted block">能力 / 端点 ID</span>
                  <input
                    type="text"
                    value={endpointForm.id}
                    onChange={(e) => setEndpointForm((f) => ({ ...f, id: e.target.value }))}
                    placeholder="例如：weather_now / lunar"
                    className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono"
                    required
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[11px] text-muted block">显示名称</span>
                  <input
                    type="text"
                    value={endpointForm.name}
                    onChange={(e) => setEndpointForm((f) => ({ ...f, name: e.target.value }))}
                    placeholder="例如：ALAPI 实时天气"
                    className="w-full themed-input rounded-xl px-3 py-2 text-xs"
                  />
                </label>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-12 gap-3">
                <label className="sm:col-span-3 space-y-1">
                  <span className="text-[11px] text-muted block">HTTP 方法</span>
                  <select
                    value={endpointForm.method}
                    onChange={(e) => setEndpointForm((f) => ({ ...f, method: e.target.value }))}
                    className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono"
                  >
                    <option value="GET">GET</option>
                    <option value="POST">POST</option>
                  </select>
                </label>
                <label className="sm:col-span-6 space-y-1">
                  <span className="text-[11px] text-muted block">接口路径 Path</span>
                  <input
                    type="text"
                    value={endpointForm.path}
                    onChange={(e) => setEndpointForm((f) => ({ ...f, path: e.target.value }))}
                    placeholder="/api/tianqi"
                    className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono"
                    required
                  />
                </label>
                <label className="sm:col-span-3 space-y-1">
                  <span className="text-[11px] text-muted block">缓存 TTL（秒）</span>
                  <input
                    type="number"
                    min={0}
                    value={endpointForm.cache_ttl_sec}
                    onChange={(e) =>
                      setEndpointForm((f) => ({ ...f, cache_ttl_sec: Number(e.target.value) || 0 }))
                    }
                    className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono"
                  />
                </label>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="space-y-1">
                  <span className="text-[11px] text-muted block">默认请求参数（JSON）</span>
                  <textarea
                    rows={4}
                    value={paramsText}
                    onChange={(e) => setParamsText(e.target.value)}
                    className="w-full themed-input rounded-xl p-2.5 text-xs font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[11px] text-muted block">在线测试覆盖参数（JSON）</span>
                  <textarea
                    rows={4}
                    value={testParamsText}
                    onChange={(e) => setTestParamsText(e.target.value)}
                    className="w-full themed-input rounded-xl p-2.5 text-xs font-mono"
                  />
                </label>
              </div>

              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  disabled={testingEndpoint || !endpointForm.path.trim()}
                  onClick={handleTestEndpoint}
                  className="px-4 py-2 rounded-xl soft-panel text-xs font-semibold text-main flex items-center gap-1.5 transition disabled:opacity-50"
                >
                  <Play className="w-3.5 h-3.5" />
                  {testingEndpoint ? "测试中..." : "测试接口"}
                </button>
                <button
                  type="submit"
                  disabled={savingEndpoint}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-white flex items-center gap-1.5 transition disabled:opacity-50"
                  style={{ background: "var(--accent)" }}
                >
                  <Save className="w-3.5 h-3.5" />
                  {savingEndpoint ? "保存中..." : "保存配置"}
                </button>
              </div>
            </form>

            {testResult && (
              <div className="space-y-2 pt-2 border-t themed-divider">
                <div className="text-xs font-semibold text-main">接口测试结果</div>
                <pre className="p-3 rounded-xl soft-panel text-[11px] font-mono text-sub overflow-x-auto max-h-64">
                  {JSON.stringify(testResult, null, 2)}
                </pre>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
