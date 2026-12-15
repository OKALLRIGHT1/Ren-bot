import React, { useCallback, useEffect, useState } from "react";
import { MessageSquare, RefreshCw, Save, Trash2, Users } from "lucide-react";
import { api } from "../api";

export const QqGatewayTab: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const [gateway, setGateway] = useState<Record<string, unknown>>({});
  const [ownerIdsText, setOwnerIdsText] = useState("");
  const [profiles, setProfiles] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [gw, pf] = await Promise.all([api.getQqGateway(), api.listQqProfiles()]);
      if (gw.ok && gw.data) {
        setGateway(gw.data);
        const owners = gw.data.napcat_owner_user_ids;
        setOwnerIdsText(Array.isArray(owners) ? owners.join(", ") : String(owners || ""));
      }
      if (pf.ok) setProfiles(pf.data?.profiles || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSaveGateway = async (e: React.FormEvent) => {
    e.preventDefault();
    setNotice("");
    setError("");
    const ownerIds = ownerIdsText
      .split(/[,，;\s]+/)
      .map((x) => x.trim())
      .filter(Boolean);
    const res = await api.saveQqGateway({
      ...gateway,
      napcat_owner_user_ids: ownerIds,
    });
    if (res.ok) {
      setNotice("✅ QQ / NapCat 网关配置已保存");
      void load();
    } else {
      setError(`保存失败：${res.error || "未知错误"}`);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm font-semibold text-main">
          <MessageSquare className="w-4 h-4" style={{ color: "var(--accent)" }} />
          QQ / NapCat 网关与角色档案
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

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        <form onSubmit={handleSaveGateway} className="xl:col-span-7 glass-card rounded-2xl p-5 space-y-4">
          <div className="text-xs font-semibold text-main">NapCat 网关参数</div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {[
              { key: "napcat_enabled", label: "启用 NapCat QQ 网关" },
              { key: "napcat_reply_enabled", label: "允许自动回复" },
              { key: "napcat_allow_private", label: "允许私聊" },
              { key: "napcat_allow_group", label: "允许群聊" },
              { key: "napcat_group_require_at", label: "群聊仅在 @ 时回复" },
            ].map((item) => (
              <label key={item.key} className="soft-panel rounded-xl px-3 py-2.5 flex items-center justify-between gap-2 text-xs cursor-pointer">
                <span className="text-main">{item.label}</span>
                <input
                  type="checkbox"
                  checked={Boolean(gateway[item.key])}
                  onChange={(e) => setGateway((g) => ({ ...g, [item.key]: e.target.checked }))}
                  className="rounded accent-sky-500"
                />
              </label>
            ))}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="space-y-1">
              <label className="text-[11px] text-muted">Webhook 监听主机</label>
              <input
                value={String(gateway.napcat_webhook_host || "127.0.0.1")}
                onChange={(e) => setGateway((g) => ({ ...g, napcat_webhook_host: e.target.value }))}
                className="w-full px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none font-mono"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[11px] text-muted">Webhook 端口</label>
              <input
                type="number"
                value={Number(gateway.napcat_webhook_port || 8095)}
                onChange={(e) => setGateway((g) => ({ ...g, napcat_webhook_port: Number(e.target.value) }))}
                className="w-full px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none font-mono"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[11px] text-muted">NapCat OneBot API 地址</label>
              <input
                value={String(gateway.napcat_api_base || "http://127.0.0.1:3000")}
                onChange={(e) => setGateway((g) => ({ ...g, napcat_api_base: e.target.value }))}
                className="w-full px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none font-mono"
              />
            </div>
            <div className="space-y-1">
              <label className="text-[11px] text-muted">Webhook 路径</label>
              <input
                value={String(gateway.napcat_webhook_path || "/chat/napcat")}
                onChange={(e) => setGateway((g) => ({ ...g, napcat_webhook_path: e.target.value }))}
                className="w-full px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none font-mono"
              />
            </div>
          </div>

          <div className="space-y-1">
            <label className="text-[11px] text-muted">主人 QQ 号列表（逗号分隔）</label>
            <input
              value={ownerIdsText}
              onChange={(e) => setOwnerIdsText(e.target.value)}
              placeholder="例如：123456789"
              className="w-full px-3 py-1.5 rounded-xl soft-panel text-xs text-main outline-none font-mono"
            />
          </div>

          <button
            type="submit"
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold text-white"
            style={{ background: "var(--accent)" }}
          >
            <Save className="w-3.5 h-3.5" />
            保存网关配置
          </button>
        </form>

        <div className="xl:col-span-5 glass-card rounded-2xl p-5 space-y-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-main">
            <Users className="w-4 h-4" style={{ color: "var(--accent)" }} />
            QQ 角色档案（{profiles.length} 个）
          </div>
          {profiles.length === 0 ? (
            <div className="py-10 text-center text-xs text-muted">
              当前未配置 QQ 角色档案（第一轮测试已剥离 QQ 配置）
            </div>
          ) : (
            <div className="space-y-2">
              {profiles.map((p, idx) => {
                const pid = String(p.id || idx);
                return (
                  <div key={pid} className="soft-panel rounded-xl p-3 flex items-center justify-between gap-2 text-xs">
                    <div className="min-w-0">
                      <div className="font-semibold text-main truncate">{String(p.name || p.nickname || pid)}</div>
                      <div className="text-[11px] text-muted truncate">
                        QQ: {String(p.qq || p.uin || "-")} · {String(p.signature || "")}
                      </div>
                    </div>
                    <button
                      onClick={async () => {
                        await api.deleteQqProfile(pid);
                        void load();
                      }}
                      className="p-1.5 text-muted hover:text-rose-400"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
