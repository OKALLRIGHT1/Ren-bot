import React, { useState } from "react";
import { Lock, ShieldCheck, KeyRound, AlertCircle } from "lucide-react";
import { api } from "../api";

interface Props {
  onSuccess: () => void;
}

export const LoginView: React.FC<Props> = ({ onSuccess }) => {
  const [token, setToken] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token.trim()) {
      setError("请输入远程访问令牌");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const res = await api.login(token.trim());
      if (res.ok) {
        onSuccess();
      } else {
        setError(res.message || "访问令牌无效或尝试次数过多");
      }
    } catch {
      setError("连接后端失败，请确认主程序已启动");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center px-4">
      <div className="glass-card w-full max-w-md rounded-2xl p-8">
        <div className="flex items-center gap-3 mb-6">
          <div className="w-11 h-11 rounded-xl accent-pill flex items-center justify-center">
            <ShieldCheck className="w-6 h-6" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-main">Suzu V2 Console</h1>
            <p className="text-xs text-muted">远程访问鉴权 · 非本地连接必须使用令牌登录</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-sub mb-2">
              访问令牌 (Access Token)
            </label>
            <div className="relative">
              <KeyRound className="w-4 h-4 text-muted absolute left-3.5 top-1/2 -translate-y-1/2" />
              <input
                type="password"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="粘贴桌面端「设置 → Web 控制台」中的远程令牌"
                autoFocus
                className="w-full themed-input rounded-xl pl-10 pr-4 py-3 text-sm transition"
              />
            </div>
          </div>

          {error && (
            <div className="flex items-start gap-2 text-xs border badge-err rounded-xl px-3.5 py-2.5">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full flex items-center justify-center gap-2 accent-btn disabled:opacity-60 font-semibold text-sm py-3 rounded-xl transition shadow-lg hover:opacity-95"
          >
            <Lock className="w-4 h-4" />
            {loading ? "验证令牌中..." : "登录控制台"}
          </button>
        </form>

        <div className="mt-6 pt-5 border-t themed-divider text-[11px] text-muted space-y-1.5">
          <p>• 会话采用 HttpOnly + SameSite=Lax + HMAC-SHA256 签名保护。</p>
          <p>• 经由 frp / Cloudflare Tunnel / 反向代理访问也会强制走令牌鉴权。</p>
        </div>
      </div>
    </div>
  );
};
