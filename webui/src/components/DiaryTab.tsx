import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Download,
  Edit3,
  List,
  Maximize2,
  Minimize2,
  Moon,
  Palette,
  PenLine,
  Plus,
  RefreshCw,
  Save,
  Search,
  Sparkles,
  StickyNote,
  Sun,
  Sunrise,
  Sunset,
  Trash2,
} from "lucide-react";
import { api, type CharacterItem, type DiaryItem } from "../api";
import type { ThemeId } from "../themes";
import "./diary-notebook.css";

interface Props {
  characterName?: string;
  themeId: ThemeId;
}

type DeskPeriod = "dawn" | "day" | "dusk" | "night";
type NotebookView = "toc" | "read" | "notes" | "write";
type DeskMode = "theme" | "oak";

const DESK_STORAGE_KEY = "suzu_diary_desk_mode";

const PERIOD_ORDER: DeskPeriod[] = ["dawn", "day", "dusk", "night"];
const PERIOD_META: Record<DeskPeriod, { label: string; Icon: React.FC<{ className?: string }> }> = {
  dawn: { label: "清晨", Icon: Sunrise },
  day: { label: "白昼", Icon: Sun },
  dusk: { label: "黄昏", Icon: Sunset },
  night: { label: "夜灯", Icon: Moon },
};

const RIBBON_TABS: Array<{
  id: NotebookView;
  order: number;
  label: string;
  colorClass: string;
  Icon: React.FC<{ className?: string }>;
}> = [
  { id: "toc", order: 0, label: "目录", colorClass: "maigo-tab--toc", Icon: List },
  { id: "read", order: 1, label: "手记", colorClass: "maigo-tab--read", Icon: BookOpen },
  { id: "notes", order: 2, label: "便签", colorClass: "maigo-tab--notes", Icon: StickyNote },
  { id: "write", order: 3, label: "写一篇", colorClass: "maigo-tab--write", Icon: PenLine },
];

const TOC_PER_SIDE = 6;
const TOC_PER_SPREAD = TOC_PER_SIDE * 2;
const NOTES_PER_SIDE = 4;
const NOTES_PER_SPREAD = NOTES_PER_SIDE * 2;

function detectInitialPeriod(): DeskPeriod {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 9) return "dawn";
  if (hour >= 9 && hour < 17) return "day";
  if (hour >= 17 && hour < 20) return "dusk";
  return "night";
}

function loadSavedDeskMode(): DeskMode {
  try {
    const v = window.localStorage.getItem(DESK_STORAGE_KEY);
    if (v === "oak" || v === "theme") return v;
  } catch {
    // ignore
  }
  return "theme";
}

/** Extract true diary date: prioritize `date:YYYY-MM-DD` tag -> title date -> created/updated_at */
function resolveDiaryDateStr(d: DiaryItem): string {
  for (const tag of d.tags || []) {
    const m = String(tag).match(/^date:(\d{4}[-./]\d{1,2}[-./]\d{1,2})$/i);
    if (m) return m[1];
  }
  const titleMatch = String(d.title || "").match(/(\d{4}[-./]\d{1,2}[-./]\d{1,2})/);
  if (titleMatch) return titleMatch[1];
  return String(d.created_at || d.updated_at || "");
}

function formatDiaryDate(raw: string): string {
  const m = String(raw || "").match(/(\d{4})[-./](\d{1,2})[-./](\d{1,2})/);
  if (m) {
    return `${m[1]}.${m[2].padStart(2, "0")}.${m[3].padStart(2, "0")}`;
  }
  return String(raw || "").slice(0, 16);
}

/** Correctly extract MM/DD from YYYY-MM-DD (never 26/11!) */
function extractMonthDay(raw: string): string {
  const m = String(raw || "").match(/\d{4}[-./](\d{1,2})[-./](\d{1,2})/);
  if (m) return `${m[1].padStart(2, "0")}/${m[2].padStart(2, "0")}`;
  return "记";
}

function extractRoleTag(tags: string[] | undefined): string {
  for (const t of tags || []) {
    const m = String(t).match(/^role:(.+)$/i);
    if (m && m[1].trim()) return m[1].trim();
  }
  return "";
}

/** User-facing tags only (filters internal daily_log / role:* / date:* metadata) */
function displayTags(tags: string[] | undefined): string[] {
  return (tags || []).filter((t) => {
    const s = String(t || "").trim();
    if (!s || s === "daily_log") return false;
    if (/^(role|date):/i.test(s)) return false;
    return true;
  });
}

function splitDiaryParagraphs(summary: string): { left: string[]; right: string[] } {
  const clean = String(summary || "").replace(/\r\n/g, "\n").trim();
  if (!clean) return { left: [], right: [] };

  const rawParas = clean
    .split(/\n{2,}/)
    .map((p) => p.trim())
    .filter(Boolean);
  const paras =
    rawParas.length > 1
      ? rawParas
      : clean
          .split("\n")
          .map((p) => p.trim())
          .filter(Boolean);

  if (clean.length <= 240 && paras.length <= 3) {
    return { left: paras, right: [] };
  }

  const totalChars = paras.reduce((acc, p) => acc + p.length, 0);
  const targetLeft = totalChars * 0.48;
  const left: string[] = [];
  const right: string[] = [];
  let acc = 0;

  for (let i = 0; i < paras.length; i++) {
    const p = paras[i];
    if (left.length === 0 || (acc + p.length <= targetLeft && i < paras.length - 1)) {
      left.push(p);
      acc += p.length;
    } else {
      right.push(p);
    }
  }
  return { left, right };
}

function firstSnippet(summary: string, maxLen = 54): string {
  const line = String(summary || "")
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((s) => s.trim())
    .find(Boolean);
  if (!line) return "（留白一页）";
  return line.length > maxLen ? `${line.slice(0, maxLen)}…` : line;
}

export const DiaryTab: React.FC<Props> = ({ characterName = "Suzu", themeId }) => {
  const [deskMode, setDeskMode] = useState<DeskMode>(() => loadSavedDeskMode());
  const [period, setPeriod] = useState<DeskPeriod>(() => detectInitialPeriod());
  const [view, setView] = useState<NotebookView>("toc");
  const [fullscreen, setFullscreen] = useState(false);

  const [diaries, setDiaries] = useState<DiaryItem[]>([]);
  const [characters, setCharacters] = useState<CharacterItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("");

  const [selectedId, setSelectedId] = useState<string>("");
  const [tocPage, setTocPage] = useState(0);
  const [notesPage, setNotesPage] = useState(0);

  // Compose / Edit state
  const [editingId, setEditingId] = useState<string>("");
  const [editingRawTags, setEditingRawTags] = useState<string[]>([]);
  const [draftTitle, setDraftTitle] = useState("");
  const [draftSummary, setDraftSummary] = useState("");
  const [draftTagsText, setDraftTagsText] = useState("");
  const [saving, setSaving] = useState(false);

  const [toast, setToast] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  const showToast = useCallback((text: string, tone: "ok" | "err" = "ok") => {
    setToast({ text, tone });
    window.setTimeout(() => {
      setToast((prev) => (prev?.text === text ? null : prev));
    }, 4000);
  }, []);

  const toggleDeskMode = () => {
    const next: DeskMode = deskMode === "theme" ? "oak" : "theme";
    setDeskMode(next);
    try {
      window.localStorage.setItem(DESK_STORAGE_KEY, next);
    } catch {
      // ignore
    }
  };

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [diaryRes, charRes] = await Promise.all([
        api.listDiaries("", 600),
        api.listCharacters().catch(() => ({ ok: false as const, data: undefined })),
      ]);
      if (charRes.ok && charRes.data?.characters) {
        setCharacters(charRes.data.characters);
      }
      if (diaryRes.ok && diaryRes.data) {
        const list = diaryRes.data.diaries || [];
        setDiaries(list);
        setSelectedId((prev) => {
          if (prev && list.some((d) => d.id === prev)) return prev;
          return list[0]?.id || "";
        });
      } else {
        showToast(`读取日记失败：${diaryRes.error || "未知错误"}`, "err");
      }
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const roleNameMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const c of characters) {
      map.set(c.id, c.name || c.id);
    }
    return map;
  }, [characters]);

  const resolveRoleName = useCallback(
    (roleId: string) => {
      if (!roleId) return characterName;
      return roleNameMap.get(roleId) || roleId;
    },
    [roleNameMap, characterName]
  );

  const roleOptions = useMemo(() => {
    const counts = new Map<string, number>();
    for (const d of diaries) {
      const rid = extractRoleTag(d.tags);
      if (rid) {
        counts.set(rid, (counts.get(rid) || 0) + 1);
      }
    }
    return Array.from(counts.entries())
      .map(([id, count]) => ({ id, name: resolveRoleName(id), count }))
      .sort((a, b) => b.count - a.count);
  }, [diaries, resolveRoleName]);

  const filteredDiaries = useMemo(() => {
    const q = search.trim().toLowerCase();
    return diaries.filter((d) => {
      if (roleFilter && extractRoleTag(d.tags) !== roleFilter) return false;
      if (!q) return true;
      const roleName = resolveRoleName(extractRoleTag(d.tags));
      const hay = `${d.title} ${d.summary} ${roleName} ${(d.tags || []).join(" ")}`.toLowerCase();
      return hay.includes(q);
    });
  }, [diaries, search, roleFilter, resolveRoleName]);

  useEffect(() => {
    setTocPage(0);
    setNotesPage(0);
  }, [search, roleFilter]);

  const selectedIndex = useMemo(() => {
    const idx = filteredDiaries.findIndex((d) => d.id === selectedId);
    if (idx >= 0) return idx;
    return filteredDiaries.length > 0 ? 0 : -1;
  }, [filteredDiaries, selectedId]);

  const activeDiary = selectedIndex >= 0 ? filteredDiaries[selectedIndex] : null;

  // Keyboard navigation
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.key === "Escape" && fullscreen) {
        setFullscreen(false);
        return;
      }
      if (view === "read" && filteredDiaries.length > 1) {
        if (e.key === "ArrowLeft" && selectedIndex > 0) {
          setSelectedId(filteredDiaries[selectedIndex - 1].id);
        } else if (e.key === "ArrowRight" && selectedIndex < filteredDiaries.length - 1) {
          setSelectedId(filteredDiaries[selectedIndex + 1].id);
        }
      } else if (view === "toc") {
        const total = Math.max(1, Math.ceil(filteredDiaries.length / TOC_PER_SPREAD));
        if (e.key === "ArrowLeft") setTocPage((p) => Math.max(0, p - 1));
        if (e.key === "ArrowRight") setTocPage((p) => Math.min(total - 1, p + 1));
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [view, filteredDiaries, selectedIndex, fullscreen]);

  const cyclePeriod = () => {
    const idx = PERIOD_ORDER.indexOf(period);
    setPeriod(PERIOD_ORDER[(idx + 1) % PERIOD_ORDER.length]);
  };

  const openDiary = (item: DiaryItem) => {
    setSelectedId(item.id);
    setView("read");
  };

  const startNewDiary = () => {
    const today = new Date();
    const y = today.getFullYear();
    const m = String(today.getMonth() + 1).padStart(2, "0");
    const d = String(today.getDate()).padStart(2, "0");
    setEditingId("");
    setEditingRawTags([`date:${y}-${m}-${d}`]);
    setDraftTitle(`${y}-${m}-${d} 日记`);
    setDraftSummary("");
    setDraftTagsText("");
    setView("write");
  };

  const startEditDiary = (item: DiaryItem) => {
    setEditingId(item.id);
    setEditingRawTags(
      (item.tags || []).filter((t) => /^(role|date):/i.test(String(t)) || t === "daily_log")
    );
    setDraftTitle(item.title);
    setDraftSummary(item.summary);
    setDraftTagsText(displayTags(item.tags).join(", "));
    setView("write");
  };

  const handleSaveDiary = async () => {
    const title = draftTitle.trim();
    const summary = draftSummary.trim();
    if (!title || !summary) {
      showToast("标题和正文不能为空哦", "err");
      return;
    }
    const userTags = draftTagsText
      .split(/[,，、\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const mergedTags = Array.from(new Set(["daily_log", ...editingRawTags, ...userTags]));
    setSaving(true);
    try {
      const res = await api.upsertDiary({
        id: editingId || undefined,
        title,
        summary,
        tags: mergedTags,
      });
      if (res.ok && res.data) {
        const saved = res.data;
        await loadAll();
        setSelectedId(saved.id);
        setEditingId("");
        setView("read");
        showToast(editingId ? "已保存这篇日记的修改" : "新日记已写进笔记本里");
      } else {
        showToast(`保存失败：${res.error || "未知错误"}`, "err");
      }
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteDiary = async (item: DiaryItem) => {
    if (!window.confirm(`确定要撕掉「${item.title}」这一页日记吗？删除后无法恢复。`)) {
      return;
    }
    const res = await api.deleteDiary(item.id);
    if (res.ok) {
      await loadAll();
      setView("toc");
      showToast(`已删除日记「${item.title}」`);
    } else {
      showToast(`删除失败：${res.error || "未知错误"}`, "err");
    }
  };

  const handleExportServer = async () => {
    const res = await api.exportDiaries({ query: search.trim() });
    if (res.ok && res.data) {
      showToast(`已导出 ${res.data.count} 篇日记至 ${res.data.path}`);
    } else {
      showToast(`导出失败：${res.error || "没有可导出的日记"}`, "err");
    }
  };

  const handleDownloadCurrent = (item: DiaryItem) => {
    const dStr = formatDiaryDate(resolveDiaryDateStr(item));
    const tags = displayTags(item.tags);
    const md = `# ${item.title}\n\n> 日期：${dStr}\n${
      tags.length ? `> 标签：${tags.join(" / ")}\n` : ""
    }\n${item.summary}\n`;
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${item.title.replace(/[\\/:*?"<>|]+/g, "_") || "diary"}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  // Pagination slices
  const tocTotalPages = Math.max(1, Math.ceil(filteredDiaries.length / TOC_PER_SPREAD));
  const safeTocPage = Math.min(tocPage, tocTotalPages - 1);
  const tocSlice = filteredDiaries.slice(
    safeTocPage * TOC_PER_SPREAD,
    (safeTocPage + 1) * TOC_PER_SPREAD
  );
  const tocLeft = tocSlice.slice(0, TOC_PER_SIDE);
  const tocRight = tocSlice.slice(TOC_PER_SIDE);

  const notesTotalPages = Math.max(1, Math.ceil(filteredDiaries.length / NOTES_PER_SPREAD));
  const safeNotesPage = Math.min(notesPage, notesTotalPages - 1);
  const notesSlice = filteredDiaries.slice(
    safeNotesPage * NOTES_PER_SPREAD,
    (safeNotesPage + 1) * NOTES_PER_SPREAD
  );
  const notesLeft = notesSlice.slice(0, NOTES_PER_SIDE);
  const notesRight = notesSlice.slice(NOTES_PER_SIDE);

  const activeOrder = RIBBON_TABS.find((t) => t.id === view)?.order ?? 0;
  const PeriodIcon = PERIOD_META[period].Icon;

  const sheetMeta = useMemo(() => {
    if (view === "toc") {
      return {
        leftDate: "もくじ · 日记目录",
        leftNo: `P.${String(safeTocPage * 2 + 1).padStart(2, "0")}`,
        rightDate: `共 ${filteredDiaries.length} 篇手记`,
        rightNo: `P.${String(safeTocPage * 2 + 2).padStart(2, "0")}`,
      };
    }
    if (view === "read") {
      const no = selectedIndex >= 0 ? String(selectedIndex + 1).padStart(2, "0") : "00";
      const dDate = activeDiary ? formatDiaryDate(resolveDiaryDateStr(activeDiary)) : "手記";
      return {
        leftDate: dDate || "手記",
        leftNo: `NO. ${no}`,
        rightDate: "续页 · 余白",
        rightNo: `NO. ${no}`,
      };
    }
    if (view === "notes") {
      return {
        leftDate: "ふせん · 记忆便签",
        leftNo: `S.${String(safeNotesPage * 2 + 1).padStart(2, "0")}`,
        rightDate: "随手贴下的片段",
        rightNo: `S.${String(safeNotesPage * 2 + 2).padStart(2, "0")}`,
      };
    }
    return {
      leftDate: editingId ? "编辑手记" : "写下新的一页",
      leftNo: "DRAFT",
      rightDate: "手账实时预览",
      rightNo: "PREVIEW",
    };
  }, [view, safeTocPage, safeNotesPage, filteredDiaries.length, selectedIndex, activeDiary, editingId]);

  const readSplit = useMemo(
    () => (activeDiary ? splitDiaryParagraphs(activeDiary.summary) : { left: [], right: [] }),
    [activeDiary]
  );

  const renderTocCard = (d: DiaryItem, colorIdx: number) => {
    const rawDate = resolveDiaryDateStr(d);
    const roleId = extractRoleTag(d.tags);
    const roleLabel = roleId ? resolveRoleName(roleId) : "";
    const uTags = displayTags(d.tags);
    return (
      <button
        key={d.id}
        type="button"
        onClick={() => openDiary(d)}
        className={`maigo-toc-card ${d.id === selectedId ? "is-selected" : ""}`}
      >
        <span className={`maigo-toc-thumb maigo-toc-thumb--${colorIdx % 6}`}>
          {extractMonthDay(rawDate)}
        </span>
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-[10px] tracking-wider opacity-70 truncate">
            <span>{formatDiaryDate(rawDate) || "未标日期"}</span>
            {roleLabel && <span>· {roleLabel}</span>}
            {uTags.length > 0 && <span>· #{uTags[0]}</span>}
          </div>
          <div
            className="text-sm font-semibold truncate mt-0.5"
            style={{ fontFamily: "var(--nb-font-hand)" }}
          >
            {d.title || "未命名日记"}
          </div>
          <div className="text-[11px] opacity-75 truncate mt-0.5">
            {firstSnippet(d.summary, 46)}
          </div>
        </div>
        <ChevronRight className="w-4 h-4 opacity-50 shrink-0" />
      </button>
    );
  };

  return (
    <div
      className={`maigo-diary-desk ${fullscreen ? "is-fullscreen" : ""}`}
      data-desk-mode={deskMode}
      data-ui-theme={themeId}
      data-period={period}
    >
      <div className="maigo-desk-photo" aria-hidden="true" />
      <div className="maigo-desk-light" aria-hidden="true" />
      <div className="maigo-desk-shade" aria-hidden="true" />
      <div className="maigo-desk-grain" aria-hidden="true" />

      {/* Electronic Console HUD Bar floating above the physical paper notebook */}
      <header className="maigo-hud-bar">
        <div className="maigo-hud__brand">
          <span className="maigo-hud__mark">
            <BookOpen className="w-4 h-4" />
          </span>
          <div>
            <p className="maigo-hud__title">
              <span>{characterName} の 纸质手账</span>
              <span className="maigo-hud__badge">PAPER EDITION</span>
            </p>
            <p className="maigo-hud__sub">
              がくしゅうノート · {filteredDiaries.length} / {diaries.length} 篇纪录
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {roleOptions.length > 1 && (
            <select
              value={roleFilter}
              onChange={(e) => setRoleFilter(e.target.value)}
              className="maigo-hud-select"
              title="按记录角色筛选日记"
            >
              <option value="">全部角色 ({diaries.length})</option>
              {roleOptions.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} ({r.count})
                </option>
              ))}
            </select>
          )}

          <label className="maigo-hud-search" title="按标题、正文或角色名检索日记">
            <Search className="w-3.5 h-3.5 opacity-70" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="翻找日记关键词..."
            />
          </label>

          <button
            type="button"
            onClick={cyclePeriod}
            className="maigo-hud-btn"
            title="切换桌面台灯光影（清晨 / 白昼 / 黄昏 / 夜灯）"
          >
            <PeriodIcon className="w-3.5 h-3.5" />
            <span>{PERIOD_META[period].label}</span>
          </button>

          <button
            type="button"
            onClick={toggleDeskMode}
            className="maigo-hud-btn"
            title="切换书桌环境：主题氛围桌面 / 原版暖橡木桌"
          >
            <Palette className="w-3.5 h-3.5" />
            <span>{deskMode === "theme" ? "主题书桌" : "暖橡木桌"}</span>
          </button>

          <button
            type="button"
            onClick={handleExportServer}
            className="maigo-hud-btn"
            title="导出全部或筛选后的日记为 Markdown 到 output/ 目录"
          >
            <Download className="w-3.5 h-3.5" />
            <span>导出 MD</span>
          </button>

          <button
            type="button"
            onClick={startNewDiary}
            className="maigo-hud-btn maigo-hud-btn--accent"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>写一篇</span>
          </button>

          <button
            type="button"
            onClick={loadAll}
            className="maigo-hud-btn"
            title="重新读取日记库"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>

          <button
            type="button"
            onClick={() => setFullscreen((f) => !f)}
            className="maigo-hud-btn"
            title={fullscreen ? "退出沉浸全屏 (Esc)" : "沉浸全屏阅读"}
          >
            {fullscreen ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
          </button>
        </div>
      </header>

      {/* Toast Banner */}
      {toast && (
        <div
          className="relative z-10 max-w-[1320px] w-full mx-auto mb-2.5 px-4 py-2 rounded-full text-xs font-medium flex items-center justify-between shadow-lg"
          style={{
            background: toast.tone === "ok" ? "var(--nb-pill-bg)" : "rgba(255, 228, 232, 0.95)",
            color: toast.tone === "ok" ? "var(--nb-title)" : "#8b1d34",
            border: "1px solid var(--nb-pill-border)",
          }}
        >
          <span>{toast.text}</span>
          <button onClick={() => setToast(null)} className="opacity-70 hover:opacity-100 ml-3">
            ✕
          </button>
        </div>
      )}

      {/* Mobile Tabs */}
      <nav className="maigo-mobile-tabs" aria-label="笔记本分区">
        {RIBBON_TABS.map((t) => {
          const Icon = t.Icon;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => {
                if (t.id === "write" && view !== "write") {
                  startNewDiary();
                } else {
                  setView(t.id);
                }
              }}
              className={`maigo-mobile-tab ${t.colorClass} ${view === t.id ? "is-active" : ""}`}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{t.label}</span>
            </button>
          );
        })}
      </nav>

      {/* Notebook Stage */}
      <div className="maigo-stage">
        <div className="maigo-notebook">
          {/* Desktop Swallowtail Ribbon Tabs */}
          <nav className="maigo-side-tabs" aria-label="笔记本书签">
            {RIBBON_TABS.map((t) => {
              const Icon = t.Icon;
              const isActive = view === t.id;
              const isOnLeft = t.order <= activeOrder;
              return (
                <button
                  key={t.id}
                  type="button"
                  style={{ ["--slot" as string]: t.order }}
                  onClick={() => {
                    if (t.id === "write" && view !== "write") {
                      startNewDiary();
                    } else {
                      setView(t.id);
                    }
                  }}
                  className={`maigo-side-tab ${t.colorClass} ${
                    isOnLeft ? "is-left" : "is-right"
                  } ${isActive ? "is-active" : ""}`}
                  title={t.label}
                >
                  <Icon className="w-3.5 h-3.5 shrink-0" />
                  <span>{t.label}</span>
                </button>
              );
            })}
          </nav>

          {/* 3D Paper Block & Center Crease */}
          <div className="maigo-book-block" aria-hidden="true">
            <span className="maigo-book-edge-left" />
            <span className="maigo-book-edge-right" />
            <span className="maigo-book-stack" />
          </div>
          <div className="maigo-gutter" aria-hidden="true" />

          {/* ================= LEFT PAGE ================= */}
          <section className="maigo-sheet maigo-sheet--left" aria-label="左页">
            <div className="maigo-sheet__head">
              <span>{sheetMeta.leftDate}</span>
              <span>{sheetMeta.leftNo}</span>
            </div>
            <div className="maigo-sheet__lines">
              {loading && diaries.length === 0 ? (
                <div className="my-auto text-center text-xs opacity-60">正在翻开笔记本...</div>
              ) : view === "toc" ? (
                filteredDiaries.length === 0 ? (
                  <div className="my-auto text-center space-y-3 py-8">
                    <p className="maigo-hand-para">
                      {diaries.length === 0
                        ? "这一本还是崭新的空白页。等她写下第一篇日记，或者你也可以先落笔一页。"
                        : "没有翻到符合筛选条件的日记。"}
                    </p>
                    <button
                      type="button"
                      onClick={startNewDiary}
                      className="maigo-ink-btn maigo-ink-btn--primary"
                    >
                      <PenLine className="w-3.5 h-3.5" />
                      写一篇新日记
                    </button>
                  </div>
                ) : (
                  <div
                    className="maigo-toc-grid"
                    style={{ ["--toc-rows" as string]: Math.max(tocLeft.length, TOC_PER_SIDE) }}
                  >
                    {tocLeft.map((d, i) => renderTocCard(d, i))}
                  </div>
                )
              ) : view === "read" ? (
                activeDiary ? (
                  <article className="flex flex-col flex-1">
                    <p className="maigo-running">
                      {formatDiaryDate(resolveDiaryDateStr(activeDiary)) || "MEMORY LOG"}
                      {extractRoleTag(activeDiary.tags)
                        ? ` · ${resolveRoleName(extractRoleTag(activeDiary.tags))}`
                        : ""}
                    </p>
                    <h2 className="maigo-title">{activeDiary.title || "未命名日记"}</h2>
                    {displayTags(activeDiary.tags).length > 0 && (
                      <div className="flex flex-wrap gap-1.5 my-2 leading-normal">
                        {displayTags(activeDiary.tags).map((tag) => (
                          <span key={tag} className="maigo-tag-pill">
                            #{tag}
                          </span>
                        ))}
                      </div>
                    )}
                    <div className="mt-2.5 space-y-1.5 overflow-y-auto pr-1">
                      {readSplit.left.map((p, idx) => (
                        <p key={idx} className="maigo-hand-para">
                          {p}
                        </p>
                      ))}
                    </div>
                  </article>
                ) : (
                  <div className="my-auto text-center space-y-3">
                    <p className="maigo-hand-para">还没有选中的日记页。</p>
                    <button
                      type="button"
                      onClick={startNewDiary}
                      className="maigo-ink-btn maigo-ink-btn--primary"
                    >
                      <PenLine className="w-3.5 h-3.5" />
                      写一篇新日记
                    </button>
                  </div>
                )
              ) : view === "notes" ? (
                <>
                  <p className="maigo-running">STICKY NOTES · 左页</p>
                  {notesLeft.length === 0 ? (
                    <div className="my-auto text-center text-xs opacity-60">
                      还没有日记片段可以贴上便签
                    </div>
                  ) : (
                    <div className="maigo-sticky-board">
                      {notesLeft.map((d, idx) => (
                        <figure
                          key={d.id}
                          onClick={() => openDiary(d)}
                          className={`maigo-sticky maigo-sticky--${idx % 6}`}
                          title="点击翻到这篇日记"
                        >
                          <blockquote>「{firstSnippet(d.summary, 52)}」</blockquote>
                          <figcaption>
                            {formatDiaryDate(resolveDiaryDateStr(d))} · {d.title.slice(0, 14)}
                          </figcaption>
                        </figure>
                      ))}
                    </div>
                  )}
                </>
              ) : (
                /* Write / Edit Left Page */
                <div className="flex flex-col flex-1 gap-2">
                  <p className="maigo-running">{editingId ? "EDITING ENTRY" : "NEW ENTRY"}</p>
                  <input
                    value={draftTitle}
                    onChange={(e) => setDraftTitle(e.target.value)}
                    placeholder="写一个标题，比如：2026-11-27 · 今晚的风很舒服"
                    className="maigo-paper-input text-lg font-semibold"
                    style={{ color: "var(--nb-title)" }}
                  />
                  <input
                    value={draftTagsText}
                    onChange={(e) => setDraftTagsText(e.target.value)}
                    placeholder="心情或主题标签（可选，逗号或空格分隔）"
                    className="maigo-paper-input text-xs opacity-85"
                  />
                  <textarea
                    value={draftSummary}
                    onChange={(e) => setDraftSummary(e.target.value)}
                    placeholder="在横线纸上写下今天的故事吧……&#10;&#10;分段后在阅读视图里会自动排版到左右两页。"
                    className="maigo-paper-textarea mt-1"
                  />
                </div>
              )}
            </div>
          </section>

          {/* ================= RIGHT PAGE ================= */}
          <section className="maigo-sheet maigo-sheet--right" aria-label="右页">
            <div className="maigo-sheet__head">
              <span>{sheetMeta.rightDate}</span>
              <span>{sheetMeta.rightNo}</span>
            </div>
            <div className="maigo-sheet__lines">
              {view === "toc" ? (
                <>
                  {tocRight.length > 0 ? (
                    <div
                      className="maigo-toc-grid"
                      style={{ ["--toc-rows" as string]: TOC_PER_SIDE }}
                    >
                      {tocRight.map((d, i) => renderTocCard(d, i + 3))}
                    </div>
                  ) : (
                    <div className="my-auto text-center space-y-3 py-8">
                      <Sparkles className="w-5 h-5 mx-auto opacity-70" style={{ color: "var(--nb-title)" }} />
                      <p className="maigo-hand-para text-sm">
                        这一面的纸还空着，留给之后的日子慢慢写满。
                      </p>
                      <div className="maigo-margin-box text-left text-xs opacity-85 max-w-xs mx-auto">
                        <div className="text-[10px] tracking-widest opacity-70 mb-1">
                          小贴士 · NOTEBOOK
                        </div>
                        点击任意卡片即可翻开阅读；顶部可按角色筛选或一键切换「跟随主题 / 经典木桌」。
                      </div>
                    </div>
                  )}

                  {tocTotalPages > 1 && (
                    <div className="maigo-leaf-nav">
                      <button
                        type="button"
                        disabled={safeTocPage <= 0}
                        onClick={() => setTocPage((p) => Math.max(0, p - 1))}
                        className="maigo-leaf-btn"
                      >
                        <ChevronLeft className="w-3.5 h-3.5" />
                        <span>前页</span>
                      </button>
                      <span className="maigo-leaf-status">
                        {safeTocPage + 1} / {tocTotalPages}
                      </span>
                      <button
                        type="button"
                        disabled={safeTocPage >= tocTotalPages - 1}
                        onClick={() => setTocPage((p) => Math.min(tocTotalPages - 1, p + 1))}
                        className="maigo-leaf-btn"
                      >
                        <span>后页</span>
                        <ChevronRight className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  )}
                </>
              ) : view === "read" ? (
                activeDiary ? (
                  <div className="flex flex-col flex-1 justify-between">
                    <div className="space-y-1.5 overflow-y-auto pr-1">
                      {readSplit.right.length > 0 ? (
                        readSplit.right.map((p, idx) => (
                          <p key={idx} className="maigo-hand-para">
                            {p}
                          </p>
                        ))
                      ) : (
                        <div className="py-4">
                          <p className="maigo-running">余白 · MARGIN</p>
                          <p className="maigo-hand-para mt-1 opacity-75">
                            「把这一页留给以后的自己：回头翻看的时候，今天也会发光。」
                          </p>
                        </div>
                      )}
                    </div>

                    <div className="mt-4">
                      <div className="maigo-margin-box text-xs space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] opacity-75">
                          <span>记录者：{resolveRoleName(extractRoleTag(activeDiary.tags))}</span>
                          <span>字数：{activeDiary.summary.length} 字</span>
                        </div>
                        {activeDiary.updated_at && (
                          <div className="text-[11px] opacity-65">
                            记录时间：{activeDiary.updated_at}
                          </div>
                        )}
                        <div className="flex flex-wrap items-center gap-2 pt-1">
                          <button
                            type="button"
                            onClick={() => startEditDiary(activeDiary)}
                            className="maigo-ink-btn"
                          >
                            <Edit3 className="w-3 h-3" />
                            编辑此篇
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDownloadCurrent(activeDiary)}
                            className="maigo-ink-btn"
                          >
                            <Download className="w-3 h-3" />
                            下载 .md
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDeleteDiary(activeDiary)}
                            className="maigo-ink-btn maigo-ink-btn--danger"
                          >
                            <Trash2 className="w-3 h-3" />
                            删除
                          </button>
                        </div>
                      </div>
                    </div>

                    {filteredDiaries.length > 1 && (
                      <div className="maigo-leaf-nav">
                        <button
                          type="button"
                          disabled={selectedIndex <= 0}
                          onClick={() =>
                            selectedIndex > 0 && setSelectedId(filteredDiaries[selectedIndex - 1].id)
                          }
                          className="maigo-leaf-btn"
                        >
                          <ChevronLeft className="w-3.5 h-3.5" />
                          <span>前一篇</span>
                        </button>
                        <span className="maigo-leaf-status">
                          {selectedIndex + 1} / {filteredDiaries.length}
                        </span>
                        <button
                          type="button"
                          disabled={selectedIndex >= filteredDiaries.length - 1}
                          onClick={() =>
                            selectedIndex < filteredDiaries.length - 1 &&
                            setSelectedId(filteredDiaries[selectedIndex + 1].id)
                          }
                          className="maigo-leaf-btn"
                        >
                          <span>后一篇</span>
                          <ChevronRight className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="my-auto text-center text-xs opacity-60">
                    从目录里挑一篇翻开吧
                  </div>
                )
              ) : view === "notes" ? (
                <>
                  <p className="maigo-running">STICKY NOTES · 右页</p>
                  {notesRight.length > 0 ? (
                    <div className="maigo-sticky-board">
                      {notesRight.map((d, idx) => (
                        <figure
                          key={d.id}
                          onClick={() => openDiary(d)}
                          className={`maigo-sticky maigo-sticky--${(idx + 2) % 6}`}
                          title="点击翻到这篇日记"
                        >
                          <blockquote>「{firstSnippet(d.summary, 52)}」</blockquote>
                          <figcaption>
                            {formatDiaryDate(resolveDiaryDateStr(d))} · {d.title.slice(0, 14)}
                          </figcaption>
                        </figure>
                      ))}
                    </div>
                  ) : (
                    <div className="my-auto text-center text-xs opacity-60">
                      更多记忆便签会贴在这里
                    </div>
                  )}

                  {notesTotalPages > 1 && (
                    <div className="maigo-leaf-nav">
                      <button
                        type="button"
                        disabled={safeNotesPage <= 0}
                        onClick={() => setNotesPage((p) => Math.max(0, p - 1))}
                        className="maigo-leaf-btn"
                      >
                        <ChevronLeft className="w-3.5 h-3.5" />
                        <span>前页</span>
                      </button>
                      <span className="maigo-leaf-status">
                        {safeNotesPage + 1} / {notesTotalPages}
                      </span>
                      <button
                        type="button"
                        disabled={safeNotesPage >= notesTotalPages - 1}
                        onClick={() => setNotesPage((p) => Math.min(notesTotalPages - 1, p + 1))}
                        className="maigo-leaf-btn"
                      >
                        <span>后页</span>
                        <ChevronRight className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  )}
                </>
              ) : (
                /* Write / Edit Right Page: Live Preview + Save */
                <div className="flex flex-col flex-1 justify-between">
                  <div className="overflow-y-auto pr-1">
                    <p className="maigo-running">LIVE PREVIEW</p>
                    <h2 className="maigo-title">{draftTitle.trim() || "（未填标题）"}</h2>
                    {draftTagsText.trim() && (
                      <div className="flex flex-wrap gap-1.5 my-2 leading-normal">
                        {draftTagsText
                          .split(/[,，、\s]+/)
                          .map((s) => s.trim())
                          .filter(Boolean)
                          .map((t, i) => (
                            <span key={`${t}-${i}`} className="maigo-tag-pill">
                              #{t}
                            </span>
                          ))}
                      </div>
                    )}
                    <div className="mt-2">
                      {draftSummary.trim() ? (
                        <p className="maigo-hand-para">{draftSummary}</p>
                      ) : (
                        <p className="maigo-hand-para opacity-50">
                          在左页落笔后，这里会实时呈现手账排版的样子……
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="maigo-margin-box flex flex-wrap items-center justify-between gap-2 mt-4">
                    <span className="text-[11px] opacity-70">
                      共 {draftSummary.trim().length} 字
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setView(activeDiary ? "read" : "toc")}
                        className="maigo-ink-btn"
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        disabled={saving}
                        onClick={handleSaveDiary}
                        className="maigo-ink-btn maigo-ink-btn--primary disabled:opacity-50"
                      >
                        <Save className="w-3.5 h-3.5" />
                        {saving ? "保存中..." : "保存日记"}
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </section>
        </div>
      </div>

      <footer className="maigo-foot">
        {characterName} Diary Notebook · 支持键盘 ← / → 翻页 · 灵感复用自 Maigo Notebook
      </footer>
    </div>
  );
};
