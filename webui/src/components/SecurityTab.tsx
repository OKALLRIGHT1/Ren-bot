import React, { useEffect, useState } from "react";
import { Copy, KeyRound, RefreshCw, Shield, Globe } from "lucide-react";
import { api, type AuthStatus, type RemoteAccessConfig } from "../api";

interface Props {
  auth: AuthStatus;
}

export const SecurityTab: React.FC<Props> = ({ auth }) => {
  const [cfg, setCfg] = useState<RemoteAccessConfig | null>(null);
  const [customToken, setCustomToken] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    const res = await api.getRemoteConfig();
    setCfg(res);
  };

  useEffect(() => {
    load().catch(() => {});
  }, []);

  const copyToken = () => {
    if (!cfg?.token) return;
    navigator.clipboard.writeText(cfg.token);
    setMsg("✅ 已复制远程访问令牌");
  };

  const regenerate = async () => {
    if (!window.confirm("重新生成令牌后，所有已登录的远程浏览器都会立刻下线，确定继续？")) return;
    const res = await api.saveRemoteConfig({ regenerate_token: true });
    setCfg(res);
    setMsg("🔑 已重新生成远程访问令牌");
  };

  const saveCustom = async () => {
    const res = await api.saveRemoteConfig({ custom_token: customToken.trim() });
    if (res.ok) {
      setCfg(res);
      setCustomToken("");
      setMsg("✅ 已更新自定义远程令牌");
    } else {
      setMsg("⚠️ 令牌长度至少需要 8 个字符");
    }
  };

  const toggleListenAll = async () => {
    if (!cfg) return;
    const res = await api.saveRemoteConfig({ remote_enabled: !cfg.remote_enabled });
    setCfg(res);
    setMsg("已保存监听配置（切换 127.0.0.1 / 0.0.0.0 需重启主程序生效）");
  };

  return (
    <div className="space-y-4">
      {msg && (
        <div className="rounded-xl border px-4 py-2.5 text-xs font-medium badge-ok">
          {msg}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass-card rounded-2xl p-5 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-main">
            <Shield className="w-4 h-4" style={{ color: "var(--accent)" }} />
            远程访问与令牌安全
          </div>

          <div className="rounded-xl soft-panel p-3.5 text-xs space-y-1.5">
            <div className="flex justify-between">
              <span className="text-muted">当前会话来源</span>
              <span className={auth.is_local ? "text-emerald-500 font-semibold" : "text-amber-500 font-semibold"}>
                {auth.is_local ? "本地直连 (127.0.0.1)" : "远程 / 穿透连接（已通过令牌鉴权）"}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted">后端监听地址</span>
              <span className="font-mono text-main">
                {cfg ? `${cfg.listen_host}:${cfg.listen_port}` : "..."}
              </span>
            </div>
          </div>

          <div>
            <div className="text-xs text-muted mb-1.5">当前远程登录令牌</div>
            <div className="flex gap-2">
              <input
                readOnly
                value={cfg?.token || ""}
                className="flex-1 themed-input rounded-xl px-3 py-2 text-xs font-mono"
              />
              <button
                onClick={copyToken}
                className="px-3 py-2 rounded-xl soft-panel hover:opacity-90 text-xs text-main flex items-center gap-1"
              >
                <Copy className="w-3.5 h-3.5" />
                复制
              </button>
              <button
                onClick={regenerate}
                className="px-3 py-2 rounded-xl border badge-warn text-xs flex items-center gap-1"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                重置
              </button>
            </div>
          </div>

          <div className="flex gap-2">
            <input
              type="password"
              value={customToken}
              onChange={(e) => setCustomToken(e.target.value)}
              placeholder="可选：输入自定义强密码令牌（≥8位）"
              className="flex-1 themed-input rounded-xl px-3 py-2 text-xs"
            />
            <button
              onClick={saveCustom}
              className="px-4 py-2 rounded-xl accent-btn font-semibold text-xs flex items-center gap-1"
            >
              <KeyRound className="w-3.5 h-3.5" />
              保存
            </button>
          </div>

          <div className="flex items-center justify-between p-3.5 rounded-xl soft-panel">
            <div>
              <div className="text-xs font-semibold text-main">局域网/公网直连监听 (0.0.0.0)</div>
              <div className="text-[11px] text-muted">
                如果走本机 frpc / Cloudflare Tunnel，保持关闭（仅监听 127.0.0.1）更安全
              </div>
            </div>
            <button
              onClick={toggleListenAll}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold ${
                cfg?.remote_enabled ? "accent-btn" : "soft-panel text-sub"
              }`}
            >
              {cfg?.remote_enabled ? "0.0.0.0" : "仅本机"}
            </button>
          </div>
        </div>

        <div className="glass-card rounded-2xl p-5 space-y-3 text-xs text-sub">
          <div className="flex items-center gap-2 text-sm font-semibold text-main">
            <Globe className="w-4 h-4" style={{ color: "var(--accent-2)" }} />
            内网穿透 / 公网远程接入指南
          </div>
          <p className="text-muted leading-relaxed">
            后端会同时校验客户端 IP、HTTP Host 头与反代转发头（X-Forwarded-For / CF-Connecting-IP）。
            即使 frp 或 Cloudflare Tunnel 跑在本机，通过公网域名访问也必然强制要求令牌登录。
          </p>
          <div className="space-y-2">
            <div className="text-[11px] font-semibold" style={{ color: "var(--accent)" }}>
              方式 1：Cloudflare Tunnel（推荐，自带 HTTPS）
            </div>
            <pre className="soft-panel rounded-xl p-3 font-mono text-[11px] text-main overflow-x-auto">
              {`cloudflared tunnel --url http://127.0.0.1:${cfg?.listen_port || 8097}`}
            </pre>
            <div className="text-[11px] font-semibold" style={{ color: "var(--accent-2)" }}>
              方式 2：frp 客户端配置片段 (frpc.toml)
            </div>
            <pre className="soft-panel rounded-xl p-3 font-mono text-[11px] text-main overflow-x-auto">
{`[[proxies]]
name = "suzu-webui"
type = "http"
localIP = "127.0.0.1"
localPort = ${cfg?.listen_port || 8097}
customDomains = ["suzu.your-domain.com"]`}
            </pre>
          </div>
        </div>
      </div>
    </div>
  );
};
