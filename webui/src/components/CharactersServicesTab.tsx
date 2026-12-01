import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Play, RefreshCw, Server, Sparkles, Square, Users } from "lucide-react";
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

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [chRes, svcRes] = await Promise.all([
        api.listCharacters().catch(() => ({ ok: false, data: undefined })),
        api.listExternalServices().catch(() => ({ ok: false, data: undefined })),
      ]);
      if (chRes.ok && chRes.data?.characters) {
        setCharacters(chRes.data.characters);
      }
      if (svcRes.ok && svcRes.data?.services) {
        setServices(svcRes.data.services);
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
