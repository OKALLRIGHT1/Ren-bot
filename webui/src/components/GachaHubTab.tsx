import React, { useCallback, useEffect, useRef, useState } from "react";
import { BannerReport } from "./BannerReport";
import {
  Download,
  ExternalLink,
  Image as ImageIcon,
  Link2,
  Loader2,
  Play,
  QrCode,
  Radio,
  RefreshCw,
  Settings2,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import {
  api,
  type FgoHelperStatus,
  type FgoQrStatus,
  type GachaCaptureStatus,
  type GachaGameId,
  type GachaGameInfo,
  type GachaHubOverviewData,
  type GachaPoolAnalysis,
  type GameQrStatus,
} from "../api";

const DEFAULT_GAMES: GachaGameInfo[] = [
  {
    id: "hsr",
    name: "崩坏：星穹铁道",
    short_name: "星穹铁道",
    top_rarity_label: "5★",
    supports_local_sync: true,
    supports_url_sync: true,
    supports_file_import: true,
    local_sync_hint: "在游戏内打开「跃迁 → 查看详情 → 历史记录」翻 1~2 页后点击本机一键同步",
    url_placeholder: "https://public-operation-hkrpg.mihoyo.com/.../getGachaLog?authkey=...",
    import_hint: "支持 UIGF v4.0 / SRGF v1.0 JSON 文件",
    account_count: 0,
  },
  {
    id: "endfield",
    name: "明日方舟：终末地",
    short_name: "终末地",
    top_rarity_label: "6★",
    supports_local_sync: true,
    supports_url_sync: true,
    supports_file_import: true,
    local_sync_hint: "在 PC 客户端打开「寻访 → 寻访记录」后点击本机一键同步（自动读取 HGWebview.log）",
    url_placeholder: "https://ef-webview.hypergryph.com/api/record/char?...&token=...",
    import_hint: "支持 GachaHub 终末地导出 JSON 或 endfield-gacha JSON 文件",
    account_count: 0,
  },
  {
    id: "fgo",
    name: "Fate/Grand Order",
    short_name: "FGO",
    top_rarity_label: "SSR 5★",
    supports_local_sync: false,
    supports_url_sync: false,
    supports_file_import: true,
    local_sync_hint: "请通过 Reqable/Stream 抓包导出 toplogin 响应体或使用 Chaldea / fgo-stat-exporter 导出 JSON 后导入",
    url_placeholder: "",
    import_hint: "支持 FGO toplogin 抓包响应文件（明文 JSON 或 Base64 编码体）、Chaldea 导出 JSON 或召唤记录 JSON",
    account_count: 0,
  },
];

function pityChipClass(count: number, hardPity: number, isBox?: boolean): string {
  if (isBox || hardPity <= 0) {
    if (count >= 5) return "badge-warn";
    if (count >= 2) return "badge-ok";
    return "soft-panel text-main";
  }
  const ratio = count / Math.max(1, hardPity);
  if (ratio <= 0.45) return "badge-ok";
  if (ratio <= 0.78) return "badge-warn";
  return "badge-err";
}

function luckBadgeClass(tone: string): string {
  if (tone === "emerald" || tone === "sky") return "badge-ok";
  if (tone === "amber" || tone === "orange") return "badge-warn";
  if (tone === "rose") return "badge-err";
  return "soft-panel text-sub";
}

function kpiToneClass(tone: string): string {
  if (tone === "gold" || tone === "amber") return "text-amber-300";
  if (tone === "sky") return "text-sky-400";
  if (tone === "emerald") return "text-emerald-400";
  if (tone === "rose") return "text-rose-400";
  return "text-main";
}

export const GachaHubTab: React.FC = () => {
  const [game, setGame] = useState<GachaGameId>(() => {
    const last = localStorage.getItem("gacha.lastGame");
    return last === "fgo" || last === "hsr" ? last : "endfield";
  });
  const [data, setData] = useState<GachaHubOverviewData | null>(null);
  const [selectedUid, setSelectedUid] = useState("");
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [msg, setMsg] = useState<{ tone: "ok" | "warn" | "err"; text: string } | null>(null);

  // URL paste modal
  const [urlModalOpen, setUrlModalOpen] = useState(false);
  const [pasteUrl, setPasteUrl] = useState("");
  const [fullSync, setFullSync] = useState(false);

  // Report image preview modal
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewMask, setPreviewMask] = useState(false);
  const [previewNonce, setPreviewNonce] = useState(0);

  // FGO CN QR & FGOStatDesktop Helper modal
  const [fgoQrOpen, setFgoQrOpen] = useState(false);
  const [fgoModalMode, setFgoModalMode] = useState<"helper" | "builtin">("helper");
  const [fgoHelperStatus, setFgoHelperStatus] = useState<FgoHelperStatus | null>(null);
  const [helperPathInput, setHelperPathInput] = useState("");
  const [fgoQrServer, setFgoQrServer] = useState<"android" | "ios">("android");
  const [fgoQrStatus, setFgoQrStatus] = useState<FgoQrStatus | null>(null);
  const [fgoQrBusy, setFgoQrBusy] = useState(false);
  const [showProtoEditor, setShowProtoEditor] = useState(false);
  const [protoText, setProtoText] = useState("");
  const [protoMsg, setProtoMsg] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  // Built-in one-click LAN capture proxy modal (HSR / Endfield / FGO CN)
  const [captureOpen, setCaptureOpen] = useState(false);
  const [captureTarget, setCaptureTarget] = useState<"all" | GachaGameId>("all");
  const [captureNetMode, setCaptureNetMode] = useState<"lan" | "tailscale">("lan");
  const [captureStatus, setCaptureStatus] = useState<GachaCaptureStatus | null>(null);
  const [captureBusy, setCaptureBusy] = useState(false);

  // Official QR login modal for HSR (Miyoushe) & Endfield (Hypergryph/Skland)
  const [gameQrOpen, setGameQrOpen] = useState(false);
  const [gameQrTarget, setGameQrTarget] = useState<"hsr" | "endfield">("hsr");
  const [gameQrStatus, setGameQrStatus] = useState<GameQrStatus | null>(null);
  const [gameQrBusy, setGameQrBusy] = useState(false);
  const [gameQrFullSync, setGameQrFullSync] = useState(false);
  const [rememberDevice, setRememberDevice] = useState(false);
  const [qrUid, setQrUid] = useState("");
  const [moreActions, setMoreActions] = useState(false);
  const overviewRequest = useRef(0);

  const [showEmptyPools, setShowEmptyPools] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const load = useCallback(async (targetGame: GachaGameId, uid = localStorage.getItem(`gacha.uid.${targetGame}`) || "") => {
    const request = ++overviewRequest.current;
    setLoading(true);
    try {
      const res = await api.getGachaOverview(targetGame, uid);
      if (request !== overviewRequest.current) return;
      if (res.ok && res.data) {
        setData(res.data);
        setGame(res.data.game || targetGame);
        setSelectedUid(res.data.active_uid || "");
      } else {
        setData(null);
        setMsg({ tone: "err", text: `读取抽卡数据失败：${res.error || "未知错误"}` });
      }
    } catch {
      if (request === overviewRequest.current) {
        setData(null);
        setMsg({tone: "err", text: "读取抽卡记录失败，请检查与主程序的连接。"});
      }
    } finally {
      if (request === overviewRequest.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (data) {
      localStorage.setItem("gacha.lastGame", data.game);
      localStorage.setItem(`gacha.uid.${data.game}`, data.active_uid);
    }
  }, [data]);

  useEffect(() => {
    load(game);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Poll FGO helper & built-in QR status while modal is open
  useEffect(() => {
    if (!fgoQrOpen) return;
    let cancelled = false;
    const pollOnce = async () => {
      try {
        if (fgoModalMode === "helper") {
          const hRes = await api.getFgoHelperStatus();
          if (cancelled || !hRes.ok || !hRes.helper) return;
          setFgoHelperStatus(hRes.helper);
          if (hRes.helper.phase === "complete" && hRes.data) {
            setData(hRes.data);
            setGame("fgo");
            setSelectedUid(hRes.data.active_uid || hRes.helper.imported_uid || "");
            setPreviewNonce((n) => n + 1);
            setMsg({
              tone: "ok",
              text: `✅ 已自动导入 FGO 数据（UID ${hRes.helper.imported_uid}，新增 ${hRes.helper.imported_inserted} 条）并已自动关闭 FGOStatDesktop`,
            });
          }
          return;
        }
        const res = await api.getFgoQrStatus();
        if (cancelled || !res.ok || !res.qr) return;
        setFgoQrStatus(res.qr);
        if (!res.qr.protocol_configured) {
          setShowProtoEditor(true);
        }
        if (res.qr.phase === "complete" && res.data) {
          setData(res.data);
          setGame("fgo");
          setSelectedUid(res.data.active_uid || res.qr.imported_uid || "");
          setPreviewNonce((n) => n + 1);
          setMsg({
            tone: "ok",
            text: `✅ FGO 扫码同步完成：UID ${res.qr.imported_uid}，新增 ${res.qr.imported_inserted} 条记录`,
          });
        }
      } catch {
        // ignore transient poll errors
      }
    };
    pollOnce();
    const timer = window.setInterval(pollOnce, 1500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [fgoQrOpen, fgoModalMode]);

  const handleOpenFgoQr = async () => {
    setProtoMsg(null);
    setFgoQrOpen(true);
    const [hRes, qRes] = await Promise.all([api.getFgoHelperStatus(), api.getFgoQrStatus()]);
    if (hRes.ok && hRes.helper) {
      setFgoHelperStatus(hRes.helper);
      setHelperPathInput(hRes.helper.exe_path || "");
    }
    if (qRes.ok && qRes.qr) {
      setFgoQrStatus(qRes.qr);
      setShowProtoEditor(!qRes.qr.protocol_configured);
      setFgoModalMode(qRes.qr.protocol_configured ? "builtin" : "helper");
    }
  };

  const handleLaunchFgoHelper = async () => {
    setFgoQrBusy(true);
    setProtoMsg(null);
    try {
      const res = await api.launchFgoHelper();
      if (res.helper) setFgoHelperStatus(res.helper);
      if (!res.ok) {
        setProtoMsg({ tone: "err", text: res.error || "唤起 FGOStatDesktop 失败" });
      }
    } finally {
      setFgoQrBusy(false);
    }
  };

  const handleStopFgoHelper = async () => {
    setFgoQrBusy(true);
    try {
      const res = await api.stopFgoHelper();
      if (res.helper) setFgoHelperStatus(res.helper);
    } finally {
      setFgoQrBusy(false);
    }
  };

  const handleSaveHelperPath = async () => {
    setFgoQrBusy(true);
    setProtoMsg(null);
    try {
      const res = await api.saveFgoHelperConfig(helperPathInput.trim());
      if (res.ok && res.helper) {
        setFgoHelperStatus(res.helper);
        setHelperPathInput(res.helper.exe_path || "");
        setProtoMsg({ tone: "ok", text: "✅ 已保存 FGOStatDesktop.exe 路径，现在可以直接点击「唤起扫码工具」" });
      } else {
        setProtoMsg({ tone: "err", text: res.error || "保存路径失败" });
      }
    } finally {
      setFgoQrBusy(false);
    }
  };

  const handleStartFgoQr = async () => {
    setFgoQrBusy(true);
    setProtoMsg(null);
    try {
      const res = await api.startFgoQr(fgoQrServer);
      if (res.qr) setFgoQrStatus(res.qr);
      if (!res.ok) {
        if (res.code === "protocol_missing") {
          setShowProtoEditor(true);
        }
        setProtoMsg({ tone: "err", text: res.error || "生成二维码失败" });
      }
    } finally {
      setFgoQrBusy(false);
    }
  };

  const handleCloseFgoQr = async () => {
    if (fgoHelperStatus?.running) {
      await api.stopFgoHelper();
    }
    if (
      fgoQrStatus &&
      ["generating", "waiting_scan", "waiting_confirm"].includes(fgoQrStatus.phase)
    ) {
      await api.cancelFgoQr();
    }
    setFgoQrOpen(false);
  };

  // Poll built-in LAN capture proxy while modal is open
  useEffect(() => {
    if (!captureOpen) return;
    let cancelled = false;
    const pollOnce = async () => {
      try {
        const res = await api.getGachaCaptureStatus();
        if (cancelled || !res.ok || !res.capture) return;
        setCaptureStatus(res.capture);
        if (res.capture.phase === "complete" && res.data) {
          setData(res.data);
          setGame(res.data.game || (res.capture.captured_game as GachaGameId) || game);
          setSelectedUid(res.data.active_uid || res.capture.captured_uid || "");
          setPreviewNonce((n) => n + 1);
          setMsg({
            tone: res.capture.sync_status === "partial" ? "warn" : "ok",
            text: `${res.capture.captured_summary || res.capture.captured_uid}（抓包代理已自动关闭，记得把手机 Wi-Fi 代理改回关闭）`,
          });
        }
      } catch {
        // ignore transient poll errors
      }
    };
    pollOnce();
    const timer = window.setInterval(pollOnce, 1200);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [captureOpen, game]);

  const handleOpenCapture = async () => {
    setCaptureTarget(game);
    setCaptureOpen(true);
    const res = await api.getGachaCaptureStatus();
    if (res.ok && res.capture) {
      setCaptureStatus(res.capture);
    }
  };

  const handleStartCapture = async () => {
    setCaptureBusy(true);
    try {
      const res = await api.startGachaCapture(captureTarget, 8899);
      if (res.capture) setCaptureStatus(res.capture);
      if (!res.ok) {
        setMsg({ tone: "err", text: `启动抓包代理失败：${res.error || "未知错误"}` });
      }
    } finally {
      setCaptureBusy(false);
    }
  };

  const handleStopCapture = async () => {
    setCaptureBusy(true);
    try {
      const res = await api.stopGachaCapture();
      if (res.capture) setCaptureStatus(res.capture);
    } finally {
      setCaptureBusy(false);
    }
  };

  const handleCloseCapture = async () => {
    if (captureStatus?.running) {
      await api.stopGachaCapture();
    }
    setCaptureOpen(false);
  };

  // Poll HSR / Endfield official QR login status while modal is open
  useEffect(() => {
    if (!gameQrOpen || gameQrBusy) return;
    let cancelled = false;
    let pending = false;
    const pollOnce = async () => {
      if (pending) return;
      pending = true;
      try {
        const res = await api.getGameQrStatus(gameQrTarget);
        if (cancelled || !res.ok || !res.qr) return;
        setGameQrStatus(res.qr);
        if (res.qr.phase === "complete" && res.data) {
          setData(res.data);
          setGame(gameQrTarget);
          setSelectedUid(res.data.active_uid || res.qr.imported_uid || "");
          setPreviewNonce((n) => n + 1);
          setGameQrOpen(false);
          setMsg({
            tone: res.qr.sync_status === "partial" ? "warn" : "ok",
            text: res.qr.sync_message || `${gameQrTarget === "hsr" ? "星穹铁道" : "终末地"}扫码同步完成：UID ${res.qr.imported_uid}，新增 ${res.qr.imported_inserted} 条，累计 ${res.qr.imported_total} 条`,
          });
        }
      } catch {
        // ignore transient poll errors
      } finally {
        pending = false;
      }
    };
    const timer = window.setInterval(pollOnce, 1800);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [gameQrOpen, gameQrTarget, gameQrBusy]);

  const handleOpenGameQr = async (target: "hsr" | "endfield", uid = selectedUid) => {
    setQrUid(uid);
    setGameQrTarget(target);
    setGameQrStatus(null);
    setGameQrOpen(true);
    setGameQrBusy(true);
    try {
      const res = await api.startGameQr(target, gameQrFullSync, target === "endfield" ?
        { uid, use_saved: !!uid, remember_device: rememberDevice } : undefined);
      if (res.qr) setGameQrStatus(res.qr);
      if (!res.ok) {
        setGameQrOpen(false);
        setMsg({ tone: "err", text: `申请扫码二维码失败：${res.error || "未知错误"}` });
      }
    } catch {
      setGameQrOpen(false);
      setMsg({tone: "err", text: "无法连接主程序，请稍后更新记录。"});
    } finally {
      setGameQrBusy(false);
    }
  };

  const handleRestartGameQr = async () => {
    setGameQrBusy(true);
    try {
      const res = await api.startGameQr(gameQrTarget, gameQrFullSync, gameQrTarget === "endfield" ?
        { uid: qrUid, use_saved: false, remember_device: rememberDevice || (!!qrUid && !!data?.device_remembered) } : undefined);
      if (res.qr) setGameQrStatus(res.qr);
    } finally {
      setGameQrBusy(false);
    }
  };

  const handleCloseGameQr = async () => {
    if (
      gameQrStatus &&
      ["generating", "waiting_scan", "waiting_confirm"].includes(gameQrStatus.phase)
    ) {
      await api.cancelGameQr(gameQrTarget);
    }
    setGameQrOpen(false);
  };

  const handleSaveFgoProtocol = async () => {
    if (!protoText.trim()) {
      setProtoMsg({ tone: "err", text: "请先粘贴 game-protocol.json 内容" });
      return;
    }
    setFgoQrBusy(true);
    setProtoMsg(null);
    try {
      const parsed = JSON.parse(protoText.trim());
      const res = await api.saveFgoProtocol(parsed);
      if (res.ok) {
        if (res.qr) setFgoQrStatus(res.qr);
        setShowProtoEditor(false);
        setProtoText("");
        setProtoMsg({ tone: "ok", text: "✅ 协议参数已保存到本地 data/fgo_protocol.json，现在可以点击「生成登录二维码」了" });
      } else {
        setProtoMsg({ tone: "err", text: res.error || "保存失败" });
      }
    } catch (err) {
      setProtoMsg({
        tone: "err",
        text: `JSON 格式无效：${err instanceof Error ? err.message : "请检查格式"}`,
      });
    } finally {
      setFgoQrBusy(false);
    }
  };

  const handleSwitchGame = (nextGame: GachaGameId) => {
    if (nextGame === game) return;
    setMsg(null);
    setGame(nextGame);
    setSelectedUid("");
    setShowEmptyPools(false);
    setMoreActions(false);
    setRememberDevice(false);
    load(nextGame);
  };

  const gamesList = data?.games?.length ? data.games : DEFAULT_GAMES;
  const activeGameInfo = gamesList.find((g) => g.id === game) || DEFAULT_GAMES[0];

  const handleLocalSync = async () => {
    setSyncing(true);
    setMsg(null);
    try {
      const res = await api.syncGacha({ game, mode: "local", full_sync: false });
      if (res.ok && res.data) {
        setData(res.data);
        setGame(res.data.game || game);
        setSelectedUid(res.data.active_uid || "");
        setPreviewNonce((n) => n + 1);
        setMsg({
          tone: res.sync?.status === "partial" ? "warn" : "ok",
          text: res.sync?.message || `新增 ${res.sync?.inserted ?? 0} 条，累计 ${res.sync?.total ?? 0} 条`,
        });
      } else {
        setMsg({ tone: "err", text: `本机同步失败：${res.error || "未知错误"}` });
      }
    } finally {
      setSyncing(false);
    }
  };

  const handleUrlSync = async () => {
    if (!pasteUrl.trim()) {
      setMsg({ tone: "err", text: "请先粘贴完整的抽卡链接（支持星铁 authkey 或终末地 ef-webview token 链接，自动识别游戏）" });
      return;
    }
    setSyncing(true);
    setMsg(null);
    try {
      const res = await api.syncGacha({
        game,
        mode: "url",
        url: pasteUrl.trim(),
        full_sync: fullSync,
      });
      if (res.ok && res.data) {
        setData(res.data);
        const syncedGame = (res.data.game || res.sync?.game || game) as GachaGameId;
        setGame(syncedGame);
        setSelectedUid(res.data.active_uid || "");
        setUrlModalOpen(false);
        setPasteUrl("");
        setPreviewNonce((n) => n + 1);
        setMsg({
          tone: res.sync?.status === "partial" ? "warn" : "ok",
          text: res.sync?.message || `新增 ${res.sync?.inserted ?? 0} 条，累计 ${res.sync?.total ?? 0} 条`,
        });
      } else {
        setMsg({ tone: "err", text: `链接同步失败：${res.error || "未知错误"}` });
      }
    } finally {
      setSyncing(false);
    }
  };

  const handleImportFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setSyncing(true);
    setMsg(null);
    try {
      const text = await file.text();
      let payload: { game: GachaGameId | "auto"; data?: unknown; raw_text?: string };
      try {
        payload = { game, data: JSON.parse(text) };
      } catch {
        // Non-JSON raw FGO toplogin capture (URL-encoded Base64 response body)
        payload = { game, raw_text: text };
      }
      const res = await api.importGacha(payload);
      if (res.ok && res.data) {
        setData(res.data);
        setGame(res.data.game || game);
        setSelectedUid(res.data.active_uid || "");
        setPreviewNonce((n) => n + 1);
        setMsg({
          tone: "ok",
          text: `✅ 导入成功：新增 ${res.import?.total_inserted ?? 0} 条记录（UID ${res.import?.primary_uid || ""}）`,
        });
      } else {
        setMsg({ tone: "err", text: `导入失败：${res.error || "格式不支持"}` });
      }
    } catch (err) {
      setMsg({
        tone: "err",
        text: `读取导入文件失败：${err instanceof Error ? err.message : "文件格式无效"}`,
      });
    } finally {
      setSyncing(false);
    }
  };

  const handleExport = async () => {
    if (!selectedUid) return;
    const res = await api.exportGacha(game, selectedUid);
    if (res.ok && res.data) {
      const blob = new Blob([JSON.stringify(res.data, null, 2)], {
        type: "application/json;charset=utf-8",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `gacha_${game}_${selectedUid}.json`;
      a.click();
      URL.revokeObjectURL(url);
      setMsg({ tone: "ok", text: `✅ 已导出 ${activeGameInfo.short_name} UID ${selectedUid} 的标准 JSON 备份` });
    } else {
      setMsg({ tone: "err", text: `导出失败：${res.error || "未知错误"}` });
    }
  };

  const handleDeleteAccount = async () => {
    if (!selectedUid) return;
    if (!window.confirm(`确定删除本地保存的 ${activeGameInfo.short_name} UID ${selectedUid} 全部记录吗？（建议先导出备份）`)) {
      return;
    }
    const res = await api.deleteGachaAccount(game, selectedUid);
    if (res.ok && res.data) {
      setData(res.data);
      setSelectedUid(res.data.active_uid || "");
      setMsg({ tone: "ok", text: `已删除 UID ${selectedUid} 的本地记录` });
    } else {
      setMsg({ tone: "err", text: `删除失败：${res.error || "未知错误"}` });
    }
  };

  const analysis = data?.analysis || null;
  const StatsContainer = analysis?.banners ? "details" : "div";
  const accounts = data?.accounts || [];
  const visiblePools: GachaPoolAnalysis[] = (analysis?.pools || []).filter(
    (p, idx) => showEmptyPools || p.total > 0 || p.five_stars.length > 0 || idx < 2
  );

  const reportImageUrl = selectedUid
    ? `/gui/gacha/report-image?game=${encodeURIComponent(game)}&uid=${encodeURIComponent(selectedUid)}&mask=${previewMask ? "1" : "0"}&v=${previewNonce}`
    : "";

  return (
    <div className="space-y-4">
      <input
        ref={fileInputRef}
        type="file"
        accept=".json,.txt,.php,application/json,text/plain"
        className="hidden"
        onChange={handleImportFile}
      />

      {msg && (
        <div
          className={`rounded-xl border px-4 py-2.5 text-xs font-medium flex items-center justify-between ${
            msg.tone === "ok" ? "badge-ok" : msg.tone === "warn" ? "badge-warn" : "badge-err"
          }`}
        >
          <span>{msg.text}</span>
          <button onClick={() => setMsg(null)} className="opacity-70 hover:opacity-100 ml-3">
            ✕
          </button>
        </div>
      )}

      {/* Game Switcher Strip */}
      <div className="glass-card rounded-2xl p-2 flex flex-wrap items-center gap-2">
        {gamesList.map((g) => {
          const active = g.id === game;
          return (
            <button
              key={g.id}
              disabled={gameQrOpen || syncing}
              onClick={() => handleSwitchGame(g.id)}
              className={`px-4 py-2 rounded-xl text-xs font-semibold transition flex items-center gap-2 ${
                active ? "accent-btn shadow-md" : "soft-panel text-sub hover:text-main"
              }`}
            >
              <span>{g.name}</span>
              <span
                className={`px-1.5 py-0.5 rounded-md text-[10px] font-mono ${
                  active ? "bg-black/20" : "bg-white/5 text-muted"
                }`}
              >
                {g.account_count}
              </span>
            </button>
          );
        })}
      </div>

      {/* Top Action Toolbar */}
      <div className="glass-card rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-2">
            <Sparkles className="w-4 h-4" style={{ color: "var(--accent)" }} />
            <span className="text-sm font-bold text-main">
              {activeGameInfo.name} · 抽卡分析
            </span>
          </div>

          {accounts.length > 0 && (
            <div className="flex items-center gap-1.5">
              <select
                value={selectedUid}
                disabled={gameQrOpen || syncing}
                onChange={(e) => {
                  setSelectedUid(e.target.value);
                  setRememberDevice(false);
                  load(game, e.target.value);
                }}
                className="themed-input rounded-xl px-3 py-1.5 text-xs font-mono"
              >
                {accounts.map((acc) => (
                  <option key={acc.uid} value={acc.uid}>
                    UID {acc.uid}
                    {acc.nickname ? ` (${acc.nickname})` : ""} · {acc.total_pulls} 条
                    {acc.owner_key && acc.owner_key !== "owner" ? ` [${acc.owner_key}]` : ""}
                  </option>
                ))}
              </select>
              {(moreActions || game === "fgo") && <button disabled={gameQrOpen || syncing}
                onClick={handleDeleteAccount}
                className="p-1.5 rounded-lg text-rose-400 hover:bg-rose-500/10"
                title="删除当前 UID 本地记录"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {(game === "hsr" || game === "endfield") && (
            <button
              disabled={syncing || gameQrOpen || loading}
              onClick={() => handleOpenGameQr(game)}
              className="px-3.5 py-1.5 rounded-xl text-xs font-semibold accent-btn shadow-md hover:opacity-90 flex items-center gap-1.5 disabled:opacity-50"
              title={
                game === "hsr"
                  ? "用手机米游社 App 扫码直接同步星铁全池记录，免抓包免证书"
                  : "用手机森空岛 / 鹰角 App 扫码直接同步终末地寻访记录，免抓包免证书"
              }
            >
              <RefreshCw className="w-3.5 h-3.5" />
              {gameQrOpen ? "正在更新" : "更新记录"}
            </button>
          )}
          {game !== "fgo" && <button className="px-3 py-1.5 rounded-xl text-xs soft-panel text-sub" aria-expanded={moreActions}
            disabled={gameQrOpen} onClick={() => setMoreActions(!moreActions)}>账号与数据管理</button>}
          {(game === "fgo" || (moreActions && !gameQrOpen)) && <>
          {game === "endfield" && <>
            {data?.device_supported && (!data.device_remembered || !selectedUid) && <label className="text-xs text-sub flex items-center gap-1">
              <input type="checkbox" checked={rememberDevice} onChange={e => setRememberDevice(e.target.checked)} /> 在这台电脑记住授权
            </label>}
            {data?.device_remembered && <button className="soft-panel rounded-lg px-2 py-1 text-xs" disabled={gameQrOpen}
              onClick={async () => {
                const reply = await api.forgetEndfieldDevice(selectedUid);
                if (reply.ok && reply.data) { setData(reply.data); setRememberDevice(false); }
                else setMsg({tone:"err", text: reply.error || "未能移除设备授权"});
              }}>忘记此账号的授权</button>}
            <label className="text-xs text-sub"><input type="checkbox" checked={gameQrFullSync}
              onChange={e => setGameQrFullSync(e.target.checked)} /> 全量更新</label>
            {selectedUid && <button disabled={gameQrOpen} className="soft-panel rounded-lg px-2 py-1 text-xs" onClick={() => handleOpenGameQr("endfield", "")}>添加账号</button>}
          </>}
          {activeGameInfo.supports_local_sync && (
            <button
              disabled={syncing}
              onClick={handleLocalSync}
              className="px-3 py-1.5 rounded-xl text-xs font-medium soft-panel text-main hover:opacity-90 flex items-center gap-1.5 disabled:opacity-50"
              title={activeGameInfo.local_sync_hint}
            >
              {syncing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
              本机一键同步
            </button>
          )}
          {activeGameInfo.supports_url_sync && (
            <button
              disabled={syncing}
              onClick={() => setUrlModalOpen(true)}
              className="px-3 py-1.5 rounded-xl text-xs font-medium soft-panel text-main hover:opacity-90 flex items-center gap-1.5 disabled:opacity-50"
            >
              <Link2 className="w-3.5 h-3.5" />
              粘贴链接同步
            </button>
          )}
          <button
            disabled={syncing}
            onClick={handleOpenCapture}
            className={`px-3.5 py-1.5 rounded-xl text-xs flex items-center gap-1.5 disabled:opacity-50 ${
              game === "fgo"
                ? "font-semibold accent-btn shadow-md hover:opacity-90"
                : "font-medium soft-panel text-main hover:opacity-90"
            }`}
            title="开启本机选择性抓包代理，手机连同一 Wi-Fi 打开游戏即可自动同步并立即关闭代理"
          >
            <Radio className="w-3.5 h-3.5" />
            手机一键抓包
          </button>
          {game === "fgo" && (
            <button
              disabled={syncing}
              onClick={handleOpenFgoQr}
              className="px-3 py-1.5 rounded-xl text-xs font-medium soft-panel text-main hover:opacity-90 flex items-center gap-1.5 disabled:opacity-50"
              title="使用 FGOStatDesktop 或内置协议扫码同步"
            >
              <QrCode className="w-3.5 h-3.5" />
              B服扫码工具
            </button>
          )}
          <button
            disabled={syncing}
            onClick={() => fileInputRef.current?.click()}
            className="px-3 py-1.5 rounded-xl text-xs font-medium soft-panel text-main hover:opacity-90 flex items-center gap-1.5 disabled:opacity-50"
            title={activeGameInfo.import_hint}
          >
            <Upload className="w-3.5 h-3.5" />
            {game === "fgo" ? "导入 toplogin / JSON" : "导入备份"}
          </button>
          {selectedUid && (
            <>
              <button
                onClick={handleExport}
                className="px-3 py-1.5 rounded-xl text-xs font-medium soft-panel text-main hover:opacity-90 flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" />
                导出 JSON
              </button>
              <button
                onClick={() => {
                  setPreviewNonce((n) => n + 1);
                  setPreviewOpen(true);
                }}
                className="px-3 py-1.5 rounded-xl text-xs font-medium soft-panel text-main hover:opacity-90 flex items-center gap-1.5"
              >
                <ImageIcon className="w-3.5 h-3.5" />
                战报图预览
              </button>
            </>
          )}
          </>}
        </div>
      </div>

      {gameQrOpen && gameQrTarget === "endfield" && gameQrStatus?.phase === "syncing" &&
        <div role="status" className="glass-card rounded-xl p-3 flex gap-2 text-xs text-sub items-center">
          <Loader2 className="w-4 h-4 animate-spin" />{gameQrStatus.message}
        </div>}
      {/* Main Content */}
      {loading ? (
        <div className="glass-card rounded-2xl p-12 text-center text-xs text-muted flex items-center justify-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin" />
          正在读取 {activeGameInfo.name} 本地抽卡库...
        </div>
      ) : !analysis ? (
        <div className="glass-card rounded-2xl p-10 text-center space-y-4">
          <div
            className="w-14 h-14 rounded-2xl mx-auto flex items-center justify-center shadow-lg"
            style={{
              background: "linear-gradient(135deg, var(--accent), var(--accent-2))",
              color: "var(--accent-fg)",
            }}
          >
            <Sparkles className="w-7 h-7" />
          </div>
          <div className="space-y-1.5">
            <h3 className="text-base font-bold text-main">还没有 {activeGameInfo.name} 记录</h3>
            <p className="text-xs text-sub max-w-xl mx-auto leading-relaxed">
              {activeGameInfo.local_sync_hint}
            </p>
            <p className="text-[11px] text-muted max-w-xl mx-auto">
              {activeGameInfo.import_hint}
            </p>
          </div>
          {game === "fgo" && <div className="flex flex-wrap items-center justify-center gap-2.5 pt-2">
            {activeGameInfo.supports_local_sync && (
              <button
                disabled={syncing}
                onClick={handleLocalSync}
                className="px-4 py-2 rounded-xl text-xs font-medium soft-panel text-main flex items-center gap-1.5"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                同步本机 PC 缓存
              </button>
            )}
            {activeGameInfo.supports_url_sync && (
              <button
                onClick={() => setUrlModalOpen(true)}
                className="px-4 py-2 rounded-xl text-xs font-medium soft-panel text-main flex items-center gap-1.5"
              >
                <Link2 className="w-3.5 h-3.5" />
                粘贴手机/抓包链接
              </button>
            )}
            <button
              onClick={handleOpenCapture}
              className={`px-4 py-2 rounded-xl text-xs flex items-center gap-1.5 ${
                game === "fgo"
                  ? "font-semibold accent-btn shadow-md"
                  : "font-medium soft-panel text-main"
              }`}
            >
              <Radio className="w-3.5 h-3.5" />
              手机一键抓包（免外部工具）
            </button>
            {game === "fgo" && (
              <button
                onClick={handleOpenFgoQr}
                className="px-4 py-2 rounded-xl text-xs font-medium soft-panel text-main flex items-center gap-1.5"
              >
                <QrCode className="w-3.5 h-3.5" />
                B服扫码工具
              </button>
            )}
            <button
              onClick={() => fileInputRef.current?.click()}
              className="px-4 py-2 rounded-xl text-xs font-medium soft-panel text-main flex items-center gap-1.5"
            >
              <Upload className="w-3.5 h-3.5" />
              {game === "fgo" ? "导入 toplogin / Chaldea 文件" : "导入 JSON 备份"}
            </button>
          </div>}
        </div>
      ) : (
        <>
          {analysis.banners && <BannerReport key={analysis.game + analysis.uid} analysis={analysis} />}
          <StatsContainer className="space-y-3" key={analysis.game + analysis.uid}>
          {analysis.banners && <summary className="cursor-pointer text-xs font-semibold text-sub p-2">保底进度与统计详情</summary>}
          {/* Summary KPI Row */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            {(analysis.kpis || []).slice(0, 4).map((kpi, idx) => (
              <div key={idx} className="glass-card rounded-2xl p-4">
                <div className="text-[11px] text-muted">{kpi.label}</div>
                <div className={`text-2xl font-bold font-mono mt-1 ${kpiToneClass(kpi.tone)}`}>
                  {kpi.value}
                </div>
                {idx === 0 && (
                  <div className="mt-1.5 flex items-center gap-1.5">
                    <span className={`px-2 py-0.5 rounded-lg text-[10px] font-semibold border ${luckBadgeClass(analysis.luck_tone)}`}>
                      {analysis.luck_label}
                    </span>
                    {analysis.nickname && (
                      <span className="text-[11px] text-sub truncate">{analysis.nickname}</span>
                    )}
                  </div>
                )}
                {idx === 1 && analysis.first_time && analysis.last_time && (
                  <div className="text-[10px] text-muted mt-1.5 font-mono">
                    {analysis.first_time.slice(0, 10)} ~ {analysis.last_time.slice(0, 10)}
                  </div>
                )}
                {idx === 3 && analysis.updated_at && (
                  <div className="text-[10px] text-muted mt-1.5">
                    同步于 {analysis.updated_at}
                  </div>
                )}
              </div>
            ))}
          </div>

          {/* Pool Cards */}
          <div className="space-y-3">
            <div className="flex items-center justify-between px-1">
              <div className="text-xs font-semibold text-sub">
                {game === "fgo" ? "召唤与从者名录" : "分池保底与出金明细"}
              </div>
              <label className="text-[11px] text-muted flex items-center gap-1.5 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={showEmptyPools}
                  onChange={(e) => setShowEmptyPools(e.target.checked)}
                  className="rounded"
                />
                显示空池
              </label>
            </div>

            {visiblePools.map((pool) => {
              const hasPityBar = pool.base_type !== "weapon" && pool.hard_pity > 0 && !pool.is_box_section && pool.pity_known !== false;
              const ratio = hasPityBar ? Math.min(100, Math.round((pool.pity / Math.max(1, pool.hard_pity)) * 100)) : 0;
              const barColor =
                ratio < 65 ? "bg-emerald-400" : ratio < 82 ? "bg-amber-400" : "bg-rose-400";
              return (
                <div key={pool.gacha_type} className="glass-card rounded-2xl p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <h4 className="text-sm font-bold text-main">{pool.name}</h4>
                      {pool.has_up && game === "hsr" && (
                        <span
                          className={`px-2 py-0.5 rounded-lg text-[10px] font-semibold border ${
                            pool.is_guaranteed == null ? "badge-warn" : pool.is_guaranteed ? "badge-err" : "badge-ok"
                          }`}
                        >
                          {pool.is_guaranteed == null ? "保底待确认" : pool.is_guaranteed ? "当前大保底" : "当前小保底"}
                        </span>
                      )}
                    </div>
                    <div className="text-xs text-sub font-mono flex flex-wrap items-center gap-3">
                      {pool.is_box_section ? (
                        <>
                          <span>共 {pool.five_count} 项</span>
                          <span>合计 {pool.total}</span>
                        </>
                      ) : (
                        <>
                          <span>共 {pool.total} 抽</span>
                          <span>
                            {pool.five_count} 个 {analysis.top_rarity_label}
                          </span>
                          {pool.avg_pulls !== null && <span>均 {pool.avg_pulls} 抽</span>}
                          {pool.win_rate !== null && <span>不歪 {pool.win_rate}%</span>}
                        </>
                      )}
                    </div>
                  </div>

                  {hasPityBar && (
                    <div className="flex items-center gap-3">
                      <div className="flex-1 h-2.5 rounded-full bg-white/10 overflow-hidden">
                        <div
                          className={`h-full rounded-full transition-all ${barColor}`}
                          style={{ width: `${ratio}%` }}
                        />
                      </div>
                      <span className="text-xs font-mono text-sub shrink-0">
                        已垫 {pool.pity} / {pool.hard_pity}
                      </span>
                    </div>
                  )}

                  {pool.base_type !== "weapon" && pool.pity_known === false && pool.hard_pity > 0 && <div className="text-xs text-sub">垫抽待确认</div>}
                  {pool.target_notes?.map((note) => <div key={note} className="text-xs text-sub">{note}</div>)}
                  {pool.five_stars.length === 0 ? (
                    <div className="text-xs text-muted py-1">
                      暂无 {analysis.top_rarity_label} 记录
                    </div>
                  ) : (
                    <div className="flex flex-wrap gap-2 pt-1">
                      {pool.five_stars.map((item, idx) => {
                        const label =
                          item.chip_text ||
                          `${item.name} · ${item.count}抽${item.is_standard ? " 歪" : ""}`;
                        return (
                          <span
                            key={`${item.id}-${idx}`}
                            title={item.time || undefined}
                            className={`px-2.5 py-1 rounded-xl text-xs font-medium border ${pityChipClass(
                              item.count,
                              pool.hard_pity,
                              pool.is_box_section
                            )}`}
                          >
                            {label}
                          </span>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
          </StatsContainer>
        </>
      )}

      {/* URL Sync Modal */}
      {urlModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="glass-card rounded-2xl w-full max-w-xl p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-main flex items-center gap-2">
                <Link2 className="w-4 h-4" style={{ color: "var(--accent)" }} />
                粘贴抽卡链接同步（自动识别星铁 / 终末地）
              </h3>
              <button
                onClick={() => setUrlModalOpen(false)}
                className="p-1 rounded-lg text-muted hover:text-main"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="space-y-2">
              <textarea
                rows={4}
                value={pasteUrl}
                onChange={(e) => setPasteUrl(e.target.value)}
                placeholder={activeGameInfo.url_placeholder}
                className="themed-input w-full rounded-xl p-3 text-xs font-mono"
              />
              <p className="text-[11px] text-muted leading-relaxed">
                支持米哈游 / HoYoverse 星铁链接（含 <code>authkey=</code>）或终末地 <code>ef-webview</code> 链接（含 <code>token=</code>）；凭证仅用于本次官方拉取，不会上传到第三方服务器。
              </p>
              <label className="text-xs text-sub flex items-center gap-2 pt-1 cursor-pointer">
                <input
                  type="checkbox"
                  checked={fullSync}
                  onChange={(e) => setFullSync(e.target.checked)}
                />
                全量重新拉取（默认增量拉取，遇到本地已有记录自动停止）
              </label>
            </div>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setUrlModalOpen(false)}
                className="px-3.5 py-1.5 rounded-xl text-xs soft-panel text-sub"
              >
                取消
              </button>
              <button
                disabled={syncing}
                onClick={handleUrlSync}
                className="px-4 py-1.5 rounded-xl text-xs font-semibold accent-btn shadow-md flex items-center gap-1.5 disabled:opacity-50"
              >
                {syncing && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                开始同步
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Official QR Login Modal for HSR (Miyoushe) & Endfield (Hypergryph / Skland) */}
      {gameQrOpen && !(gameQrTarget === "endfield" && gameQrStatus?.phase === "syncing") && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="glass-card rounded-2xl w-full max-w-md p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-main flex items-center gap-2">
                <QrCode className="w-4 h-4" style={{ color: "var(--accent)" }} />
                {gameQrTarget === "hsr"
                  ? "星穹铁道 · 米游社官方扫码同步"
                  : "明日方舟：终末地 · 鹰角/森空岛扫码同步"}
              </h3>
              <button
                onClick={handleCloseGameQr}
                className="p-1 rounded-lg text-muted hover:text-main"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="soft-panel rounded-2xl p-5 flex flex-col items-center justify-center gap-3 text-center">
              {gameQrStatus?.has_qr && gameQrStatus.qr_data_url ? (
                <>
                  <img
                    src={gameQrStatus.qr_data_url}
                    alt="Official Login QR"
                    className="w-56 h-56 rounded-xl bg-white p-2.5 shadow-lg"
                  />
                  <div className="text-xs font-medium text-main">{gameQrStatus.message}</div>
                  {gameQrStatus.remaining_seconds > 0 && (
                    <div className="text-[11px] text-muted font-mono">
                      有效期剩余 {gameQrStatus.remaining_seconds} 秒
                    </div>
                  )}
                </>
              ) : (
                <div className="py-6 space-y-2.5">
                  {(!gameQrStatus ||
                    ["generating", "exchanging", "syncing"].includes(gameQrStatus.phase)) && (
                    <Loader2 className="w-7 h-7 animate-spin mx-auto text-sky-400" />
                  )}
                  {gameQrStatus?.phase !== "complete" && (
                    <div className="text-xs font-medium text-main">{gameQrStatus?.message || "正在向官方接口申请二维码…"}</div>
                  )}
                  {gameQrStatus?.error && (
                    <div className="text-xs text-rose-400 leading-relaxed">{gameQrStatus.error}</div>
                  )}
                  {gameQrStatus?.phase === "complete" && (
                    <div className={`rounded-xl border px-3 py-2 text-xs font-semibold ${gameQrStatus.sync_status === "partial" ? "badge-warn" : "badge-ok"}`}>
                      {gameQrStatus.sync_message || `同步完成，新增 ${gameQrStatus.imported_inserted} 条，累计 ${gameQrStatus.imported_total} 条`}
                    </div>
                  )}
                </div>
              )}

              <p className="text-[11px] text-muted leading-relaxed">
                {gameQrTarget === "hsr"
                  ? "零抓包、零证书、无需打开游戏。登录凭证仅在内存里换取一次性抽卡 authkey，拉取完立即销毁。"
                  : rememberDevice || (qrUid && data?.device_remembered) ? "此设备会加密保存寻访查询授权。授权到期后需要再次扫码。" : "仅授权本次查询。可在账号与数据管理中开启记住授权。"}
              </p>
            </div>

            <div className="flex items-center justify-between gap-2">
              {gameQrTarget === "hsr" && <label className="text-xs text-sub flex items-center gap-1.5 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={gameQrFullSync}
                  onChange={(e) => setGameQrFullSync(e.target.checked)}
                />
                全量重新拉取
              </label>}
              <div className="flex items-center gap-2">
                <button
                  disabled={gameQrBusy}
                  onClick={handleRestartGameQr}
                  className="px-3.5 py-1.5 rounded-xl text-xs font-medium soft-panel text-main flex items-center gap-1.5 disabled:opacity-50"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  刷新二维码
                </button>
                <button
                  onClick={handleCloseGameQr}
                  className="px-3.5 py-1.5 rounded-xl text-xs font-semibold accent-btn"
                >
                  {gameQrStatus?.phase === "complete" ? "完成" : "关闭"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Built-in One-Click Selective LAN Capture Proxy Modal */}
      {captureOpen && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="glass-card rounded-2xl w-full max-w-2xl p-5 space-y-4 shadow-2xl max-h-[92vh] overflow-auto">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-main flex items-center gap-2">
                <Radio className="w-4 h-4" style={{ color: "var(--accent)" }} />
                内置一键抓包代理（星铁 / 终末地 / FGO 国服 · 用完自动关闭）
              </h3>
              <button
                onClick={handleCloseCapture}
                className="p-1 rounded-lg text-muted hover:text-main"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Target selector & Start/Stop */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                {(
                  [
                    ["fgo", "FGO 国服"],
                    ["hsr", "星穹铁道"],
                    ["endfield", "终末地"],
                    ["all", "三款自动识别"],
                  ] as Array<["all" | GachaGameId, string]>
                ).map(([id, label]) => (
                  <button
                    key={id}
                    disabled={captureStatus?.running}
                    onClick={() => setCaptureTarget(id)}
                    className={`px-3 py-1.5 rounded-xl text-xs font-medium disabled:opacity-50 ${
                      captureTarget === id ? "accent-btn font-semibold" : "soft-panel text-sub"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {!captureStatus?.running ? (
                <button
                  disabled={captureBusy}
                  onClick={handleStartCapture}
                  className="px-4 py-1.5 rounded-xl text-xs font-semibold accent-btn shadow-md flex items-center gap-1.5 disabled:opacity-50"
                >
                  {captureBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                  开启抓包代理
                </button>
              ) : (
                <button
                  disabled={captureBusy}
                  onClick={handleStopCapture}
                  className="px-4 py-1.5 rounded-xl text-xs font-semibold bg-rose-500/80 hover:bg-rose-500 text-white shadow-md flex items-center gap-1.5 disabled:opacity-50"
                >
                  <Square className="w-3.5 h-3.5" />
                  立即停止代理
                </button>
              )}
            </div>

            {/* Live Status Box */}
            <div className="soft-panel rounded-2xl p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs font-semibold text-main flex items-center gap-2">
                  <span>状态：</span>
                  <span
                    className={`px-2 py-0.5 rounded-md text-[10px] font-semibold ${
                      captureStatus?.phase === "complete"
                        ? "badge-ok"
                        : captureStatus?.running
                        ? "badge-warn"
                        : captureStatus?.phase === "error"
                        ? "badge-err"
                        : "bg-white/10 text-sub"
                    }`}
                  >
                    {captureStatus?.running
                      ? "监听中 · 等待游戏数据包"
                      : captureStatus?.phase === "complete"
                      ? "捕获成功 · 代理已自动关闭"
                      : captureStatus?.phase === "captured"
                      ? "已截获 · 正在导入"
                      : "未启动"}
                  </span>
                </div>
                {captureStatus?.running && captureStatus.remaining_seconds > 0 && (
                  <span className="text-[11px] font-mono text-muted">
                    自动关闭倒计时 {captureStatus.remaining_seconds}s
                  </span>
                )}
              </div>

              <p className="text-xs text-sub leading-relaxed">
                {captureStatus?.message ||
                  "点击「开启抓包代理」后，把手机 Wi-Fi 代理指向本机局域网 IP 和端口，打开游戏即可自动抓包入库并自动关闭代理。"}
              </p>

              {captureStatus?.error && (
                <div className="text-xs text-rose-400">{captureStatus.error}</div>
              )}

              {captureStatus?.phase === "complete" && (
                <div className={`rounded-xl border px-3 py-2 text-xs font-medium ${captureStatus.sync_status === "partial" ? "badge-warn" : "badge-ok"}`}>
                  {captureStatus.captured_summary || `已同步 UID ${captureStatus.captured_uid}`}。代理已自动停止，请在手机 Wi-Fi 里把代理改回「关闭」！
                </div>
              )}

              {captureStatus?.running && (() => {
                const hasTs = Boolean(captureStatus.tailscale_host);
                const useTs = hasTs && captureNetMode === "tailscale";
                const activeHost = useTs ? captureStatus.tailscale_host! : captureStatus.host;
                const activeCaUrl = useTs
                  ? captureStatus.tailscale_ca_url || ""
                  : captureStatus.ca_url;
                const activeQr = useTs
                  ? captureStatus.tailscale_ca_qr_data_url || ""
                  : captureStatus.ca_qr_data_url;
                return (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1">
                  {/* Proxy IP & Port */}
                  <div className="rounded-xl border border-white/10 bg-black/25 p-3.5 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <div className="text-[11px] font-semibold text-muted">手机手动代理配置</div>
                      {hasTs && (
                        <div className="flex items-center gap-1">
                          <button
                            onClick={() => setCaptureNetMode("lan")}
                            className={`px-2 py-0.5 rounded-md text-[10px] font-medium ${
                              !useTs ? "accent-btn font-semibold" : "soft-panel text-sub"
                            }`}
                          >
                            局域网
                          </button>
                          <button
                            onClick={() => setCaptureNetMode("tailscale")}
                            className={`px-2 py-0.5 rounded-md text-[10px] font-medium ${
                              useTs ? "accent-btn font-semibold" : "soft-panel text-sub"
                            }`}
                          >
                            Tailscale
                          </button>
                        </div>
                      )}
                    </div>
                    <div className="flex items-center justify-between text-xs font-mono">
                      <span className="text-sub">{useTs ? "Tailscale IP" : "局域网 IP"}</span>
                      <span className="text-main font-bold text-sm">{activeHost}</span>
                    </div>
                    <div className="flex items-center justify-between text-xs font-mono">
                      <span className="text-sub">端口</span>
                      <span className="text-main font-bold text-sm">{captureStatus.port}</span>
                    </div>
                    <div className="pt-1 text-[11px] text-muted leading-relaxed">
                      {captureTarget === "fgo"
                        ? "挂上代理后，在手机打开 FGO 国服点进主界面，进首页瞬间会自动截获 toplogin 并停服。"
                        : captureTarget === "hsr"
                        ? "挂上代理后，在手机打开星铁 → 跃迁 → 历史记录翻一页，自动同步并停服。"
                        : captureTarget === "endfield"
                        ? "挂上代理后，在手机打开终末地 → 寻访记录，自动同步并停服。"
                        : "挂上代理后，打开 FGO 主界面 / 星铁跃迁历史 / 终末地寻访记录均可自动识别同步。"}
                    </div>
                    {captureStatus.seen_hosts.length > 0 && (
                      <div className="text-[10px] text-emerald-400 font-mono truncate">
                        已侦测连接：{captureStatus.seen_hosts.join(", ")}
                      </div>
                    )}
                  </div>

                  {/* CA Certificate QR */}
                  <div className="rounded-xl border border-white/10 bg-black/25 p-3.5 flex flex-col items-center justify-center gap-2 text-center">
                    <div className="text-[11px] font-semibold text-main flex items-center gap-1">
                      <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
                      首次使用：{useTs ? "Tailscale" : "局域网"}扫码装证书
                    </div>
                    {activeQr && (
                      <img
                        src={activeQr}
                        alt="CA Cert Download QR"
                        className="w-32 h-32 rounded-lg bg-white p-1.5"
                      />
                    )}
                    <a
                      href={activeCaUrl || "/gui/gacha/capture-ca"}
                      download="SuzuGachaCA.crt"
                      className="text-[11px] text-sky-400 hover:underline font-mono break-all"
                    >
                      {activeCaUrl || "下载 SuzuGachaCA.crt"}
                    </a>
                  </div>
                </div>
                );
              })()}
            </div>

            {/* Security & Phone Setup Guide */}
            <div className="rounded-2xl border border-white/10 bg-black/20 p-3.5 text-[11px] text-muted space-y-1.5 leading-relaxed">
              <div className="font-semibold text-sub">手机首次信任证书 & 安全说明（装一次以后都不用再装）：</div>
              <div>
                • <b>iPhone / iPad</b>：相机扫上面二维码下载描述文件 → <code>设置 → 通用 → VPN与设备管理</code> 安装 → <code>设置 → 通用 → 关于本机 → 证书信任设置</code> 打开「Suzu GachaHub Local CA」开关。
              </div>
              <div>
                • <b>安卓 / 模拟器</b>：浏览器打开上面链接下载证书 → <code>设置 → 安全 → 加密与凭据 → 安装 CA 证书</code>（模拟器可装为系统证书）。
              </div>
              <div>
                • <b>隐私与防封保证</b>：本代理采用<b>白名单选择性拦截</b>，只读复制目标抽卡/登录包，绝不修改任何请求或响应，微信/Apple/B站登录SDK 等其他所有流量均直接 TCP 透传不解密；抓到数据或关闭本弹窗立刻自动停服。如 Windows 弹出防火墙提示请勾选「专用网络」允许访问。
              </div>
            </div>
          </div>
        </div>
      )}

      {/* FGO CN QR Login Modal */}
      {fgoQrOpen && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="glass-card rounded-2xl w-full max-w-lg p-5 space-y-4 shadow-2xl max-h-[90vh] overflow-auto">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-main flex items-center gap-2">
                <QrCode className="w-4 h-4" style={{ color: "var(--accent)" }} />
                FGO 国服（B服）扫码同步
              </h3>
              <button
                onClick={handleCloseFgoQr}
                className="p-1 rounded-lg text-muted hover:text-main"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {protoMsg && (
              <div
                className={`rounded-xl border px-3 py-2 text-xs ${
                  protoMsg.tone === "ok" ? "badge-ok" : "badge-err"
                }`}
              >
                {protoMsg.text}
              </div>
            )}

            {/* Mode Switcher */}
            <div className="flex items-center gap-2 border-b border-white/10 pb-3">
              <button
                onClick={() => setFgoModalMode("helper")}
                className={`px-3 py-1.5 rounded-xl text-xs font-medium ${
                  fgoModalMode === "helper" ? "accent-btn font-semibold" : "soft-panel text-sub"
                }`}
              >
                一键唤起 FGOStatDesktop（推荐 · 用完自动关闭）
              </button>
              <button
                onClick={() => setFgoModalMode("builtin")}
                className={`px-3 py-1.5 rounded-xl text-xs font-medium ${
                  fgoModalMode === "builtin" ? "accent-btn font-semibold" : "soft-panel text-sub"
                }`}
              >
                内置协议扫码
              </button>
            </div>

            {fgoModalMode === "helper" ? (
              <div className="space-y-4">
                <div className="soft-panel rounded-2xl p-4 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-xs font-semibold text-main">
                      当前状态：
                      <span
                        className={`ml-1.5 px-2 py-0.5 rounded-md text-[10px] font-semibold ${
                          fgoHelperStatus?.phase === "complete"
                            ? "badge-ok"
                            : fgoHelperStatus?.running
                            ? "badge-warn"
                            : fgoHelperStatus?.phase === "error"
                            ? "badge-err"
                            : "bg-white/10 text-sub"
                        }`}
                      >
                        {fgoHelperStatus?.running
                          ? "运行中 · 监听导出中"
                          : fgoHelperStatus?.phase === "complete"
                          ? "已自动导入并关闭"
                          : fgoHelperStatus?.exe_found
                          ? "就绪"
                          : "未找到 EXE"}
                      </span>
                    </div>
                    {fgoHelperStatus?.running && fgoHelperStatus.remaining_seconds > 0 && (
                      <span className="text-[11px] font-mono text-muted">
                        自动超时倒计时 {fgoHelperStatus.remaining_seconds}s
                      </span>
                    )}
                  </div>

                  <p className="text-xs text-sub leading-relaxed">
                    {fgoHelperStatus?.message ||
                      "点击下方按钮唤起 FGOStatDesktop，扫码后点保存 JSON，Suzu 会自动识别导入并立即关闭工具进程。"}
                  </p>

                  {fgoHelperStatus?.error && (
                    <div className="text-xs text-rose-400">{fgoHelperStatus.error}</div>
                  )}

                  {fgoHelperStatus?.phase === "complete" && (
                    <div className="text-xs text-emerald-400 font-semibold">
                      ✅ 已自动导入 UID {fgoHelperStatus.imported_uid}（新增 {fgoHelperStatus.imported_inserted} 条），工具进程已自动终止。
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {!fgoHelperStatus?.running ? (
                      <button
                        disabled={fgoQrBusy || !fgoHelperStatus?.exe_found}
                        onClick={handleLaunchFgoHelper}
                        className="px-4 py-2 rounded-xl text-xs font-semibold accent-btn shadow-md flex items-center gap-1.5 disabled:opacity-50"
                      >
                        {fgoQrBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                        一键唤起扫码工具
                      </button>
                    ) : (
                      <button
                        disabled={fgoQrBusy}
                        onClick={handleStopFgoHelper}
                        className="px-4 py-2 rounded-xl text-xs font-semibold bg-rose-500/80 hover:bg-rose-500 text-white shadow-md flex items-center gap-1.5 disabled:opacity-50"
                      >
                        <Square className="w-3.5 h-3.5" />
                        立即结束扫码工具
                      </button>
                    )}

                    <a
                      href={fgoHelperStatus?.release_url || "https://github.com/ayamedog/fgo-stat-exporter/releases"}
                      target="_blank"
                      rel="noreferrer"
                      className="px-3 py-2 rounded-xl text-xs soft-panel text-sub hover:text-main flex items-center gap-1"
                    >
                      <ExternalLink className="w-3.5 h-3.5" />
                      下载官方 FGOStatDesktop.exe
                    </a>
                  </div>
                </div>

                {/* EXE Path Config */}
                <div className="rounded-2xl border border-white/10 p-4 space-y-2 bg-black/20">
                  <div className="text-xs font-semibold text-main">
                    FGOStatDesktop.exe 位置（自动扫描 data/tools/、下载、桌面）
                  </div>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={helperPathInput}
                      onChange={(e) => setHelperPathInput(e.target.value)}
                      placeholder="例如 D:\Desktop\live2d-suzu\live2d-llm\data\tools\FGOStatDesktop.exe"
                      className="themed-input flex-1 rounded-xl px-3 py-1.5 text-xs font-mono"
                    />
                    <button
                      disabled={fgoQrBusy}
                      onClick={handleSaveHelperPath}
                      className="px-3 py-1.5 rounded-xl text-xs font-semibold accent-btn disabled:opacity-50 shrink-0"
                    >
                      保存路径
                    </button>
                  </div>
                  <p className="text-[11px] text-muted leading-relaxed">
                    只要在 FGOStatDesktop 中扫码并把 JSON 保存到默认目录、桌面或下载目录，Suzu 会在 1~2 秒内自动完成导入并立即杀掉工具进程（关闭本弹窗也会自动清理进程）。
                  </p>
                </div>
              </div>
            ) : (
            <>
            {/* Server selector + Generate button */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setFgoQrServer("android")}
                  className={`px-3 py-1.5 rounded-xl text-xs font-medium ${
                    fgoQrServer === "android" ? "accent-btn font-semibold" : "soft-panel text-sub"
                  }`}
                >
                  国服安卓
                </button>
                <button
                  onClick={() => setFgoQrServer("ios")}
                  className={`px-3 py-1.5 rounded-xl text-xs font-medium ${
                    fgoQrServer === "ios" ? "accent-btn font-semibold" : "soft-panel text-sub"
                  }`}
                >
                  国服 iOS
                </button>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setShowProtoEditor((v) => !v)}
                  className="px-2.5 py-1.5 rounded-xl text-xs soft-panel text-sub hover:text-main flex items-center gap-1"
                  title="配置 FGO 国服协议参数（game-protocol.json）"
                >
                  <Settings2 className="w-3.5 h-3.5" />
                  协议配置
                </button>
                <button
                  disabled={fgoQrBusy || !fgoQrStatus?.protocol_configured}
                  onClick={handleStartFgoQr}
                  className="px-3.5 py-1.5 rounded-xl text-xs font-semibold accent-btn shadow-md flex items-center gap-1.5 disabled:opacity-50"
                >
                  {fgoQrBusy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  生成登录二维码
                </button>
              </div>
            </div>

            {/* Live QR Display */}
            <div className="soft-panel rounded-2xl p-5 flex flex-col items-center justify-center gap-3 text-center">
              {fgoQrStatus?.has_qr && fgoQrStatus.qr_data_url ? (
                <>
                  <img
                    src={fgoQrStatus.qr_data_url}
                    alt="FGO Bilibili Login QR"
                    className="w-52 h-52 rounded-xl bg-white p-2 shadow-lg"
                  />
                  <div className="text-xs font-medium text-main">{fgoQrStatus.message}</div>
                  {fgoQrStatus.remaining_seconds > 0 && (
                    <div className="text-[11px] text-muted font-mono">
                      有效期剩余 {fgoQrStatus.remaining_seconds} 秒
                    </div>
                  )}
                </>
              ) : (
                <div className="py-4 space-y-2">
                  {fgoQrStatus &&
                    ["generating", "game_handoff", "game_initialization", "fetching_statistics", "importing"].includes(
                      fgoQrStatus.phase
                    ) && <Loader2 className="w-6 h-6 animate-spin mx-auto text-sky-400" />}
                  <div className="text-xs font-medium text-main">
                    {fgoQrStatus?.message || "请选择区服并点击「生成登录二维码」"}
                  </div>
                  {fgoQrStatus?.error && (
                    <div className="text-xs text-rose-400">{fgoQrStatus.error}</div>
                  )}
                  {fgoQrStatus?.phase === "complete" && (
                    <div className="text-xs text-emerald-400 font-semibold">
                      已自动导入 UID {fgoQrStatus.imported_uid}（新增 {fgoQrStatus.imported_inserted} 条记录）
                    </div>
                  )}
                </div>
              )}
              <p className="text-[11px] text-muted leading-relaxed">
                扫码时请核对手机端显示的授权应用为「命运-冠位指定」；凭据仅在内存中用于本次只读拉取 <code>toplogin</code>，同步完成立即销毁。
              </p>
            </div>

            {/* Protocol JSON Config Panel */}
            {showProtoEditor && (
              <div className="rounded-2xl border border-white/10 p-4 space-y-2.5 bg-black/20">
                <div className="flex items-center justify-between">
                  <div className="text-xs font-semibold text-main">
                    FGO 国服协议配置（data/fgo_protocol.json）
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded-md text-[10px] font-semibold ${
                      fgoQrStatus?.protocol_configured ? "badge-ok" : "badge-warn"
                    }`}
                  >
                    {fgoQrStatus?.protocol_configured
                      ? `已配置 v${fgoQrStatus.protocol_version}`
                      : "未配置"}
                  </span>
                </div>
                <p className="text-[11px] text-muted leading-relaxed">
                  受上游 MIT 仓库规范，国服客户端固定协议参数（<code>version / sdk_base / sdk_key / development_code / session_prefix</code>）需在本地首次粘贴一次 <code>game-protocol.json</code>；若不想配置协议参数，也可以直接用 <code>FGOStatDesktop.exe</code> 扫码导出 JSON 后在本页点「导入 toplogin / JSON」。
                </p>
                <textarea
                  rows={5}
                  value={protoText}
                  onChange={(e) => setProtoText(e.target.value)}
                  placeholder='{"version":"2.129.0","sdk_base":{...},"sdk_key":"...","development_code":"...","session_prefix":"..."}'
                  className="themed-input w-full rounded-xl p-2.5 text-[11px] font-mono"
                />
                <div className="flex justify-end">
                  <button
                    disabled={fgoQrBusy}
                    onClick={handleSaveFgoProtocol}
                    className="px-3.5 py-1.5 rounded-xl text-xs font-semibold accent-btn disabled:opacity-50"
                  >
                    保存协议配置
                  </button>
                </div>
              </div>
            )}
            </>
            )}
          </div>
        </div>
      )}

      {/* Report Image Preview Modal */}
      {previewOpen && reportImageUrl && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="glass-card rounded-2xl w-full max-w-4xl max-h-[90vh] flex flex-col overflow-hidden shadow-2xl">
            <div className="px-5 py-3.5 border-b border-white/10 flex items-center justify-between gap-3">
              <div className="text-sm font-bold text-main">
                {activeGameInfo.name} · 战报图片预览（QQ 群发同款）
              </div>
              <div className="flex items-center gap-3">
                <label className="text-xs text-sub flex items-center gap-1.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={previewMask}
                    onChange={(e) => {
                      setPreviewMask(e.target.checked);
                      setPreviewNonce((n) => n + 1);
                    }}
                  />
                  UID 打码
                </label>
                <a
                  href={reportImageUrl}
                  download={`gacha_${game}_${selectedUid}.png`}
                  className="px-3 py-1 rounded-lg text-xs font-medium accent-btn flex items-center gap-1"
                >
                  <Download className="w-3.5 h-3.5" />
                  下载图片
                </a>
                <button
                  onClick={() => setPreviewOpen(false)}
                  className="p-1 rounded-lg text-muted hover:text-main"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>
            <div className="p-4 overflow-auto flex-1 flex justify-center bg-black/30">
              <img
                src={reportImageUrl}
                alt="Gacha Report Card"
                className="max-w-full h-auto rounded-xl shadow-xl"
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
