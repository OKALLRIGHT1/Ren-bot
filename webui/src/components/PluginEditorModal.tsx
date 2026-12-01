import React, { useEffect, useState } from "react";
import {
  Info,
  Lock,
  Plus,
  Save,
  Shield,
  Sliders,
  Unlock,
  X,
} from "lucide-react";
import {
  api,
  type PluginConfigData,
  type PluginConfigField,
  type PluginItem,
} from "../api";

interface Props {
  plugin: PluginItem;
  onClose: () => void;
  onSaved: (message: string) => void;
}

type SectionId = "params" | "access" | "meta";

interface AccessControlDraft {
  allow_local: boolean;
  allow_remote_qq: boolean;
  allow_qq_owner: boolean;
  allow_qq_others: boolean;
  allow_group_without_at: boolean;
}

export const PluginEditorModal: React.FC<Props> = ({ plugin, onClose, onSaved }) => {
  const [section, setSection] = useState<SectionId>("params");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const [rawData, setRawData] = useState<PluginConfigData | null>(null);
  const [settingsValues, setSettingsValues] = useState<Record<string, unknown>>({});
  const [aliases, setAliases] = useState<string[]>([]);
  const [aliasInput, setAliasInput] = useState("");
  const [timeoutSec, setTimeoutSec] = useState<number>(30);
  const [access, setAccess] = useState<AccessControlDraft>({
    allow_local: true,
    allow_remote_qq: true,
    allow_qq_owner: true,
    allow_qq_others: false,
    allow_group_without_at: false,
  });
  const [meta, setMeta] = useState({
    name: plugin.name,
    description: plugin.description,
    example_arg: "",
    trigger: plugin.trigger,
    type: plugin.type || "react",
  });
  const [unlockProto, setUnlockProto] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    api
      .getPluginConfig(plugin.trigger)
      .then((res) => {
        if (!active) return;
        if (!res.ok || !res.data) {
          setError(`读取配置失败：${res.error || "未知错误"}`);
          return;
        }
        const data = res.data;
        const cfg = (data.config || {}) as Record<string, unknown>;
        setRawData(data);

        const initVals: Record<string, unknown> = { ...(data.form || {}) };
        for (const f of data.schema?.fields || []) {
          if (!(f.name in initVals)) {
            initVals[f.name] = f.default ?? "";
          }
        }
        setSettingsValues(initVals);

        const rawAliases = Array.isArray(cfg.aliases) ? cfg.aliases : plugin.aliases || [];
        setAliases(rawAliases.map((a) => String(a).trim()).filter(Boolean));
        setTimeoutSec(Number(cfg.timeout_sec ?? 30) || 30);

        const ac = (cfg.access_control && typeof cfg.access_control === "object"
          ? cfg.access_control
          : {}) as Record<string, unknown>;
        setAccess({
          allow_local: ac.allow_local !== undefined ? Boolean(ac.allow_local) : true,
          allow_remote_qq: ac.allow_remote_qq !== undefined ? Boolean(ac.allow_remote_qq) : true,
          allow_qq_owner: ac.allow_qq_owner !== undefined ? Boolean(ac.allow_qq_owner) : true,
          allow_qq_others: Boolean(ac.allow_qq_others),
          allow_group_without_at: Boolean(ac.allow_group_without_at),
        });

        setMeta({
          name: String(cfg.name || plugin.name || plugin.trigger),
          description: String(cfg.description || plugin.description || ""),
          example_arg: String(cfg.example_arg || ""),
          trigger: String(cfg.trigger || plugin.trigger),
          type: String(cfg.type || plugin.type || "react"),
        });

        if ((data.schema?.fields || []).length === 0) {
          setSection("access");
        }
      })
      .catch(() => {
        if (active) setError("请求插件配置接口失败");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [plugin]);

  const buildMergedConfig = (): Record<string, unknown> => {
    const baseCfg = { ...((rawData?.config || {}) as Record<string, unknown>) };
    const origSettings =
      baseCfg.settings && typeof baseCfg.settings === "object"
        ? ({ ...(baseCfg.settings as Record<string, unknown>) } as Record<string, unknown>)
        : {};

    for (const [k, val] of Object.entries(settingsValues)) {
      const existing = origSettings[k];
      if (existing && typeof existing === "object" && !Array.isArray(existing)) {
        const rec = existing as Record<string, unknown>;
        const stype = String(rec.type || "").toLowerCase();
        if (stype === "status" || stype === "readonly") continue;
        origSettings[k] = { ...rec, default: val };
      } else {
        origSettings[k] = val;
      }
    }

    return {
      ...baseCfg,
      name: meta.name.trim() || plugin.name,
      description: meta.description.trim(),
      example_arg: meta.example_arg.trim(),
      trigger: unlockProto ? meta.trigger.trim() || plugin.trigger : plugin.trigger,
      type: unlockProto ? meta.type : String(baseCfg.type || plugin.type || "react"),
      aliases,
      timeout_sec: Math.max(1, Math.min(300, Number(timeoutSec) || 30)),
      access_control: { ...access },
      settings: origSettings,
    };
  };

  const addAliases = () => {
    const parts = aliasInput
      .split(/[,，\n]/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (parts.length === 0) return;
    setAliases((prev) => Array.from(new Set([...prev, ...parts])));
    setAliasInput("");
  };

  const handleSave = async () => {
    setSaving(true);
    setError("");
    try {
      if (!meta.name.trim()) {
        setError("显示名称不能为空");
        setSection("meta");
        setSaving(false);
        return;
      }
      const payloadCfg = buildMergedConfig();
      const res = await api.savePluginConfig(plugin.trigger, payloadCfg);
      if (res.ok) {
        onSaved(`✅ 已保存插件「${meta.name.trim() || plugin.name}」的编辑并热生效`);
      } else {
        setError(`保存失败：${res.error || "未知错误"}`);
      }
    } catch {
      setError("保存插件配置请求失败");
    } finally {
      setSaving(false);
    }
  };

  const renderFieldInput = (field: PluginConfigField) => {
    const val = settingsValues[field.name];
    const setVal = (next: unknown) =>
      setSettingsValues((prev) => ({ ...prev, [field.name]: next }));

    if (field.readonly) {
      return (
        <div className="soft-panel rounded-xl px-3 py-2 text-xs font-mono text-muted">
          {String(val ?? "-")}
        </div>
      );
    }
    const ftype = (field.type || "").toLowerCase();
    if (ftype === "bool" || ftype === "boolean" || typeof val === "boolean") {
      return (
        <label className="flex items-center gap-2 text-xs text-sub cursor-pointer">
          <input
            type="checkbox"
            checked={Boolean(val)}
            onChange={(e) => setVal(e.target.checked)}
            className="w-4 h-4 accent-sky-500"
          />
          <span>{Boolean(val) ? "已开启" : "已关闭"}</span>
        </label>
      );
    }
    if (field.options && field.options.length > 0) {
      return (
        <select
          value={String(val ?? "")}
          onChange={(e) => setVal(e.target.value)}
          className="w-full themed-input rounded-xl px-3 py-2 text-xs"
        >
          {field.options.map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
      );
    }
    if (ftype === "int" || ftype === "integer" || ftype === "float" || ftype === "number") {
      return (
        <input
          type="number"
          step={ftype === "float" || ftype === "number" ? "any" : "1"}
          value={val === undefined || val === null ? "" : String(val)}
          onChange={(e) => setVal(e.target.value === "" ? "" : Number(e.target.value))}
          className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono"
        />
      );
    }
    if (Array.isArray(val) || (val && typeof val === "object")) {
      return (
        <textarea
          rows={3}
          value={typeof val === "string" ? val : JSON.stringify(val, null, 2)}
          onChange={(e) => {
            try {
              setVal(JSON.parse(e.target.value));
            } catch {
              setVal(e.target.value);
            }
          }}
          className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono"
        />
      );
    }
    return (
      <input
        type={field.secret ? "password" : "text"}
        value={String(val ?? "")}
        onChange={(e) => setVal(e.target.value)}
        placeholder={field.secret && field.has_value ? "已配置密钥（保留 ******** 不改动）" : ""}
        className="w-full themed-input rounded-xl px-3 py-2 text-xs"
      />
    );
  };

  const fields = rawData?.schema?.fields || [];

  const navItems: Array<{
    id: SectionId;
    label: string;
    desc: string;
    icon: React.FC<{ className?: string }>;
  }> = [
    { id: "params", label: "功能参数", desc: `${fields.length} 个配置项`, icon: Sliders },
    { id: "access", label: "触发与权限", desc: "别名、超时、QQ 权限", icon: Shield },
    { id: "meta", label: "基础信息", desc: "名称、说明、协议", icon: Info },
  ];

  return (
    <div className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="glass-card rounded-2xl w-full max-w-4xl h-[82vh] flex flex-col overflow-hidden">
        {/* Top Bar */}
        <div className="px-5 py-3.5 border-b themed-divider flex items-center justify-between gap-3 shrink-0">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="text-sm font-bold text-main truncate">
                编辑插件 · {meta.name || plugin.name}
              </span>
              <span className="px-2 py-0.5 rounded-md text-[10px] font-mono accent-pill">
                {plugin.trigger}
              </span>
            </div>
            <div className="text-[11px] text-muted truncate mt-0.5">
              {meta.description || "调整参数、触发词、QQ 通道权限与基础信息"}
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg soft-panel text-muted hover:text-main shrink-0"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body Split-View */}
        <div className="flex-1 min-h-0 flex flex-col md:flex-row">
          {/* Left Nav */}
          <aside className="md:w-52 shrink-0 border-b md:border-b-0 md:border-r themed-divider p-3 flex md:flex-col gap-1 overflow-x-auto">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = section === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => setSection(item.id)}
                  className={`flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-left transition shrink-0 ${
                    active ? "nav-active" : "nav-idle"
                  }`}
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  <div className="min-w-0">
                    <div className="text-xs font-semibold truncate">{item.label}</div>
                    <div className="text-[10px] opacity-75 truncate hidden md:block">
                      {item.desc}
                    </div>
                  </div>
                </button>
              );
            })}
          </aside>

          {/* Right Canvas */}
          <div className="flex-1 min-w-0 overflow-y-auto p-5 space-y-4">
            {error && (
              <div className="rounded-xl border badge-err px-3.5 py-2.5 text-xs">{error}</div>
            )}

            {loading ? (
              <div className="py-16 text-center text-xs text-muted">正在加载插件完整配置...</div>
            ) : (
              <>
                {/* 1. Functional Params */}
                {section === "params" && (
                  <div className="space-y-4">
                    {fields.length === 0 ? (
                      <div className="soft-panel rounded-2xl p-8 text-center space-y-1.5">
                        <div className="text-xs font-semibold text-main">
                          该插件没有单独的功能参数
                        </div>
                        <div className="text-[11px] text-muted">
                          可以在左侧「触发与权限」中调整快捷触发词、超时限制和 QQ 调用权限。
                        </div>
                      </div>
                    ) : (
                      fields.map((field) => (
                        <div key={field.name} className="soft-panel rounded-xl p-3.5 space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <label className="text-xs font-semibold text-main">
                              {field.label || field.name}
                            </label>
                            <span className="text-[10px] font-mono text-muted">{field.name}</span>
                          </div>
                          {field.description && (
                            <div className="text-[11px] text-muted">{field.description}</div>
                          )}
                          {renderFieldInput(field)}
                        </div>
                      ))
                    )}
                  </div>
                )}

                {/* 2. Triggers & Permissions */}
                {section === "access" && (
                  <div className="space-y-4">
                    {/* Aliases */}
                    <div className="soft-panel rounded-2xl p-4 space-y-3">
                      <div>
                        <div className="text-xs font-bold text-main">快捷触发词（Aliases）</div>
                        <div className="text-[11px] text-muted mt-0.5">
                          命中任意一词即可唤起此能力（支持逗号分隔一次添加多个）
                        </div>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {aliases.length === 0 ? (
                          <span className="text-[11px] text-muted italic">
                            暂无额外触发词，目前仅识别主触发词「{plugin.trigger}」
                          </span>
                        ) : (
                          aliases.map((a) => (
                            <span
                              key={a}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs accent-pill"
                            >
                              {a}
                              <button
                                onClick={() => setAliases((prev) => prev.filter((x) => x !== a))}
                                className="hover:opacity-70"
                              >
                                ×
                              </button>
                            </span>
                          ))
                        )}
                      </div>
                      <div className="flex gap-2">
                        <input
                          value={aliasInput}
                          onChange={(e) => setAliasInput(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              addAliases();
                            }
                          }}
                          placeholder="输入新触发词，回车或点击添加..."
                          className="flex-1 themed-input rounded-xl px-3 py-1.5 text-xs"
                        />
                        <button
                          type="button"
                          onClick={addAliases}
                          className="px-3 py-1.5 rounded-xl text-xs font-semibold accent-pill flex items-center gap-1"
                        >
                          <Plus className="w-3.5 h-3.5" />
                          添加
                        </button>
                      </div>
                    </div>

                    {/* Timeout & Local */}
                    <div className="soft-panel rounded-2xl p-4 space-y-3">
                      <div className="text-xs font-bold text-main">调用限制与本地权限</div>
                      <div className="flex items-center justify-between gap-4">
                        <div>
                          <div className="text-xs font-medium text-main">执行超时限制（秒）</div>
                          <div className="text-[11px] text-muted">
                            单次调用超过该时长后强制中止，防止长时间卡住对话
                          </div>
                        </div>
                        <input
                          type="number"
                          min={1}
                          max={300}
                          value={timeoutSec}
                          onChange={(e) => setTimeoutSec(Number(e.target.value) || 30)}
                          className="w-24 themed-input rounded-xl px-3 py-1.5 text-xs font-mono text-center"
                        />
                      </div>

                      <div className="pt-2.5 border-t themed-divider flex items-center justify-between gap-4">
                        <div>
                          <div className="text-xs font-medium text-main">允许桌面本地触发</div>
                          <div className="text-[11px] text-muted">
                            麦克风语音、桌面聊天气泡与屏幕插话均可调用此能力
                          </div>
                        </div>
                        <input
                          type="checkbox"
                          checked={access.allow_local}
                          onChange={(e) =>
                            setAccess((prev) => ({ ...prev, allow_local: e.target.checked }))
                          }
                          className="w-4 h-4 accent-sky-500"
                        />
                      </div>
                    </div>

                    {/* QQ Channel Permissions */}
                    <div className="soft-panel rounded-2xl p-4 space-y-3">
                      <div className="flex items-center justify-between gap-4">
                        <div>
                          <div className="text-xs font-bold text-main">允许 QQ 远程消息触发</div>
                          <div className="text-[11px] text-muted">
                            关闭后下方 QQ 细粒度权限全部停用
                          </div>
                        </div>
                        <input
                          type="checkbox"
                          checked={access.allow_remote_qq}
                          onChange={(e) =>
                            setAccess((prev) => ({ ...prev, allow_remote_qq: e.target.checked }))
                          }
                          className="w-4 h-4 accent-sky-500"
                        />
                      </div>

                      <div
                        className={`grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-2 border-t themed-divider ${
                          access.allow_remote_qq ? "" : "opacity-45 pointer-events-none"
                        }`}
                      >
                        {[
                          { key: "allow_qq_owner" as const, label: "Master 私聊 / 群聊" },
                          { key: "allow_qq_others" as const, label: "其他联系人" },
                          { key: "allow_group_without_at" as const, label: "群聊免 @ 触发" },
                        ].map((item) => (
                          <label
                            key={item.key}
                            className="themed-input rounded-xl px-3 py-2.5 flex items-center justify-between gap-2 text-xs cursor-pointer"
                          >
                            <span className="text-sub">{item.label}</span>
                            <input
                              type="checkbox"
                              checked={access[item.key]}
                              onChange={(e) =>
                                setAccess((prev) => ({ ...prev, [item.key]: e.target.checked }))
                              }
                              className="w-4 h-4 accent-sky-500"
                            />
                          </label>
                        ))}
                      </div>
                    </div>
                  </div>
                )}

                {/* 3. Basic Metadata */}
                {section === "meta" && (
                  <div className="space-y-4">
                    <div className="soft-panel rounded-2xl p-4 space-y-3">
                      <div className="text-xs font-bold text-main">展示给用户与模型的信息</div>
                      <label className="block space-y-1">
                        <span className="text-[11px] text-muted">显示名称</span>
                        <input
                          value={meta.name}
                          onChange={(e) => setMeta((m) => ({ ...m, name: e.target.value }))}
                          className="w-full themed-input rounded-xl px-3 py-2 text-xs"
                        />
                      </label>
                      <label className="block space-y-1">
                        <span className="text-[11px] text-muted">示例调用参数（供大模型参考）</span>
                        <input
                          value={meta.example_arg}
                          onChange={(e) => setMeta((m) => ({ ...m, example_arg: e.target.value }))}
                          placeholder="如：查询明天上海天气"
                          className="w-full themed-input rounded-xl px-3 py-2 text-xs"
                        />
                      </label>
                      <label className="block space-y-1">
                        <span className="text-[11px] text-muted">
                          功能描述（显示在卡片中，也决定模型何时调用）
                        </span>
                        <textarea
                          rows={3}
                          value={meta.description}
                          onChange={(e) => setMeta((m) => ({ ...m, description: e.target.value }))}
                          className="w-full themed-input rounded-xl px-3 py-2 text-xs"
                        />
                      </label>
                    </div>

                    <div className="soft-panel rounded-2xl p-4 space-y-3">
                      <div className="flex items-center justify-between">
                        <div>
                          <div className="text-xs font-bold text-main">底层协议标识</div>
                          <div className="text-[11px] text-muted">
                            平时锁定，改错会导致工具路由不匹配
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => setUnlockProto((v) => !v)}
                          className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] border ${
                            unlockProto ? "badge-warn" : "themed-input text-muted"
                          }`}
                        >
                          {unlockProto ? (
                            <>
                              <Unlock className="w-3 h-3" /> 已解锁
                            </>
                          ) : (
                            <>
                              <Lock className="w-3 h-3" /> 解锁修改
                            </>
                          )}
                        </button>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <label className="space-y-1">
                          <span className="text-[11px] text-muted">主触发词 (trigger)</span>
                          <input
                            disabled={!unlockProto}
                            value={meta.trigger}
                            onChange={(e) => setMeta((m) => ({ ...m, trigger: e.target.value }))}
                            className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono disabled:opacity-50"
                          />
                        </label>
                        <label className="space-y-1">
                          <span className="text-[11px] text-muted">执行模式 (type)</span>
                          <select
                            disabled={!unlockProto}
                            value={meta.type}
                            onChange={(e) => setMeta((m) => ({ ...m, type: e.target.value }))}
                            className="w-full themed-input rounded-xl px-3 py-2 text-xs font-mono disabled:opacity-50"
                          >
                            <option value="react">react</option>
                            <option value="direct">direct</option>
                            <option value="observe">observe</option>
                            <option value="delegate">delegate</option>
                          </select>
                        </label>
                      </div>
                    </div>
                  </div>
                )}

              </>
            )}
          </div>
        </div>

        {/* Footer */}
        <div className="px-5 py-3.5 border-t themed-divider flex items-center justify-between gap-3 shrink-0">
          <span className="text-[11px] text-muted">
            保存后自动生效并热重载，无需重启主程序
          </span>
          <div className="flex items-center gap-2">
            <button
              onClick={onClose}
              className="px-3.5 py-1.5 rounded-xl text-xs soft-panel text-sub hover:text-main"
            >
              取消
            </button>
            <button
              disabled={loading || saving}
              onClick={handleSave}
              className="flex items-center gap-1.5 px-4 py-1.5 rounded-xl text-xs font-semibold accent-btn hover:opacity-90 disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              {saving ? "保存中..." : "保存插件编辑"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
