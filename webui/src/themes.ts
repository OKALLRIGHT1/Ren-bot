export type ThemeId = "tomori" | "sakura" | "midnight" | "velvet" | "emerald";

export interface ThemeSpec {
  id: ThemeId;
  name: string;
  subtitle: string;
  mode: "dark" | "light";
  swatch: [string, string, string];
  vars: Record<string, string>;
  chart: {
    barStart: string;
    barEnd: string;
    line: string;
    areaStart: string;
    areaEnd: string;
    axisLine: string;
    axisText: string;
    splitLine: string;
    tooltipBg: string;
    tooltipBorder: string;
    tooltipText: string;
  };
}

export const THEMES: Record<ThemeId, ThemeSpec> = {
  tomori: {
    id: "tomori",
    name: "晴空水波",
    subtitle: "高松灯 · 水族馆晴昼",
    mode: "light",
    swatch: ["#eff6fb", "#77bbdd", "#5bb9b2"],
    vars: {
      "--bg-canvas": "#eef5fa",
      "--bg-sidebar": "rgba(255, 255, 255, 0.82)",
      "--bg-header": "rgba(250, 253, 255, 0.78)",
      "--bg-card-top": "rgba(255, 255, 255, 0.90)",
      "--bg-card-bottom": "rgba(247, 251, 255, 0.86)",
      "--bg-soft": "rgba(232, 243, 251, 0.72)",
      "--bg-input": "rgba(255, 255, 255, 0.94)",
      "--bg-hover": "rgba(119, 187, 221, 0.14)",
      "--border-color": "rgba(176, 208, 230, 0.65)",
      "--border-subtle": "rgba(197, 221, 238, 0.68)",
      "--text-primary": "#1c2e3f",
      "--text-secondary": "#466075",
      "--text-muted": "#748da3",
      "--accent": "#4699ce",
      "--accent-2": "#5bb9b2",
      "--accent-soft": "rgba(119, 187, 221, 0.18)",
      "--accent-border": "rgba(104, 178, 216, 0.48)",
      "--accent-fg": "#ffffff",
      "--glow-1": "rgba(119, 187, 221, 0.28)",
      "--glow-2": "rgba(122, 210, 198, 0.20)",
      "--glow-3": "rgba(254, 243, 218, 0.42)",
      "--shadow-card": "0 8px 26px rgba(59, 114, 154, 0.08)",
      "--cell-empty": "rgba(223, 237, 247, 0.90)",
      "--cell-empty-border": "rgba(184, 212, 232, 0.78)",
      "--cell-future": "rgba(240, 247, 252, 0.92)",
      "--cell-future-border": "rgba(205, 225, 240, 0.72)",
    },
    chart: {
      barStart: "#5bb9b2",
      barEnd: "rgba(91, 185, 178, 0.18)",
      line: "#4699ce",
      areaStart: "rgba(119, 187, 221, 0.30)",
      areaEnd: "rgba(119, 187, 221, 0.0)",
      axisLine: "#cfe2f0",
      axisText: "#748da3",
      splitLine: "rgba(197, 221, 238, 0.60)",
      tooltipBg: "rgba(255, 255, 255, 0.96)",
      tooltipBorder: "rgba(119, 187, 221, 0.50)",
      tooltipText: "#1c2e3f",
    },
  },
  midnight: {
    id: "midnight",
    name: "午夜极光",
    subtitle: "Midnight Aurora",
    mode: "dark",
    swatch: ["#090d16", "#38bdf8", "#34d399"],
    vars: {
      "--bg-canvas": "#090d16",
      "--bg-sidebar": "rgba(11, 16, 29, 0.96)",
      "--bg-header": "rgba(9, 13, 22, 0.86)",
      "--bg-card-top": "rgba(19, 28, 46, 0.92)",
      "--bg-card-bottom": "rgba(13, 20, 34, 0.96)",
      "--bg-soft": "rgba(15, 23, 42, 0.78)",
      "--bg-input": "rgba(9, 14, 26, 0.92)",
      "--bg-hover": "rgba(30, 41, 59, 0.55)",
      "--border-color": "rgba(51, 65, 85, 0.58)",
      "--border-subtle": "rgba(30, 41, 59, 0.72)",
      "--text-primary": "#f1f5f9",
      "--text-secondary": "#cbd5e1",
      "--text-muted": "#94a3b8",
      "--accent": "#38bdf8",
      "--accent-2": "#34d399",
      "--accent-soft": "rgba(56, 189, 248, 0.14)",
      "--accent-border": "rgba(56, 189, 248, 0.34)",
      "--accent-fg": "#082f49",
      "--glow-1": "rgba(56, 189, 248, 0.10)",
      "--glow-2": "rgba(16, 185, 129, 0.08)",
      "--shadow-card": "0 8px 28px rgba(0, 0, 0, 0.30)",
      "--cell-empty": "rgba(30, 41, 59, 0.78)",
      "--cell-empty-border": "rgba(51, 65, 85, 0.45)",
      "--cell-future": "rgba(15, 23, 42, 0.55)",
      "--cell-future-border": "rgba(30, 41, 59, 0.42)",
    },
    chart: {
      barStart: "#34d399",
      barEnd: "rgba(16, 185, 129, 0.22)",
      line: "#38bdf8",
      areaStart: "rgba(56, 189, 248, 0.24)",
      areaEnd: "rgba(56, 189, 248, 0.0)",
      axisLine: "#1e293b",
      axisText: "#64748b",
      splitLine: "rgba(30, 41, 59, 0.65)",
      tooltipBg: "rgba(15, 23, 42, 0.96)",
      tooltipBorder: "rgba(56, 189, 248, 0.35)",
      tooltipText: "#e2e8f0",
    },
  },
  sakura: {
    id: "sakura",
    name: "樱雾浅昼",
    subtitle: "Sakura Daylight",
    mode: "light",
    swatch: ["#f5edf3", "#ec4899", "#6366f1"],
    vars: {
      "--bg-canvas": "#f5edf3",
      "--bg-sidebar": "rgba(255, 255, 255, 0.94)",
      "--bg-header": "rgba(255, 252, 254, 0.88)",
      "--bg-card-top": "rgba(255, 255, 255, 0.98)",
      "--bg-card-bottom": "rgba(255, 251, 254, 0.98)",
      "--bg-soft": "rgba(245, 235, 242, 0.78)",
      "--bg-input": "rgba(255, 255, 255, 0.98)",
      "--bg-hover": "rgba(236, 72, 153, 0.08)",
      "--border-color": "rgba(224, 198, 215, 0.82)",
      "--border-subtle": "rgba(235, 217, 229, 0.85)",
      "--text-primary": "#1f2433",
      "--text-secondary": "#434c63",
      "--text-muted": "#727c94",
      "--accent": "#db2777",
      "--accent-2": "#6366f1",
      "--accent-soft": "rgba(236, 72, 153, 0.12)",
      "--accent-border": "rgba(236, 72, 153, 0.34)",
      "--accent-fg": "#ffffff",
      "--glow-1": "rgba(244, 114, 182, 0.20)",
      "--glow-2": "rgba(129, 140, 248, 0.16)",
      "--shadow-card": "0 6px 22px rgba(131, 68, 108, 0.08)",
      "--cell-empty": "rgba(236, 224, 232, 0.92)",
      "--cell-empty-border": "rgba(218, 198, 212, 0.78)",
      "--cell-future": "rgba(246, 240, 244, 0.88)",
      "--cell-future-border": "rgba(232, 217, 227, 0.72)",
    },
    chart: {
      barStart: "#ec4899",
      barEnd: "rgba(236, 72, 153, 0.20)",
      line: "#6366f1",
      areaStart: "rgba(99, 102, 241, 0.22)",
      areaEnd: "rgba(99, 102, 241, 0.0)",
      axisLine: "#e2d4de",
      axisText: "#727c94",
      splitLine: "rgba(219, 198, 212, 0.65)",
      tooltipBg: "rgba(255, 255, 255, 0.98)",
      tooltipBorder: "rgba(236, 72, 153, 0.35)",
      tooltipText: "#1f2433",
    },
  },
  velvet: {
    id: "velvet",
    name: "暗夜玫瑰",
    subtitle: "Suzu Velvet",
    mode: "dark",
    swatch: ["#130f1a", "#e879f9", "#fb7185"],
    vars: {
      "--bg-canvas": "#120d19",
      "--bg-sidebar": "rgba(20, 14, 28, 0.96)",
      "--bg-header": "rgba(18, 13, 25, 0.86)",
      "--bg-card-top": "rgba(34, 24, 48, 0.92)",
      "--bg-card-bottom": "rgba(23, 16, 34, 0.96)",
      "--bg-soft": "rgba(28, 20, 41, 0.82)",
      "--bg-input": "rgba(16, 11, 24, 0.94)",
      "--bg-hover": "rgba(59, 39, 82, 0.55)",
      "--border-color": "rgba(107, 74, 136, 0.48)",
      "--border-subtle": "rgba(74, 51, 99, 0.55)",
      "--text-primary": "#faf5ff",
      "--text-secondary": "#e2d4f0",
      "--text-muted": "#a794bd",
      "--accent": "#f472b6",
      "--accent-2": "#c084fc",
      "--accent-soft": "rgba(244, 114, 182, 0.15)",
      "--accent-border": "rgba(244, 114, 182, 0.36)",
      "--accent-fg": "#2c0a1d",
      "--glow-1": "rgba(232, 121, 249, 0.12)",
      "--glow-2": "rgba(251, 113, 133, 0.10)",
      "--shadow-card": "0 8px 28px rgba(0, 0, 0, 0.36)",
      "--cell-empty": "rgba(49, 35, 68, 0.78)",
      "--cell-empty-border": "rgba(91, 64, 120, 0.45)",
      "--cell-future": "rgba(28, 20, 40, 0.58)",
      "--cell-future-border": "rgba(58, 41, 79, 0.42)",
    },
    chart: {
      barStart: "#f472b6",
      barEnd: "rgba(244, 114, 182, 0.22)",
      line: "#c084fc",
      areaStart: "rgba(192, 132, 252, 0.25)",
      areaEnd: "rgba(192, 132, 252, 0.0)",
      axisLine: "#3b2752",
      axisText: "#a794bd",
      splitLine: "rgba(74, 51, 99, 0.58)",
      tooltipBg: "rgba(24, 16, 36, 0.96)",
      tooltipBorder: "rgba(244, 114, 182, 0.38)",
      tooltipText: "#faf5ff",
    },
  },
  emerald: {
    id: "emerald",
    name: "赛博翠影",
    subtitle: "Emerald Terminal",
    mode: "dark",
    swatch: ["#07110e", "#10b981", "#22d3ee"],
    vars: {
      "--bg-canvas": "#07110e",
      "--bg-sidebar": "rgba(9, 20, 16, 0.96)",
      "--bg-header": "rgba(7, 17, 14, 0.86)",
      "--bg-card-top": "rgba(14, 33, 27, 0.92)",
      "--bg-card-bottom": "rgba(10, 23, 19, 0.96)",
      "--bg-soft": "rgba(12, 28, 23, 0.82)",
      "--bg-input": "rgba(6, 15, 12, 0.94)",
      "--bg-hover": "rgba(20, 56, 44, 0.58)",
      "--border-color": "rgba(38, 94, 76, 0.52)",
      "--border-subtle": "rgba(24, 61, 49, 0.62)",
      "--text-primary": "#ecfdf5",
      "--text-secondary": "#bbf7d0",
      "--text-muted": "#7aa896",
      "--accent": "#10b981",
      "--accent-2": "#22d3ee",
      "--accent-soft": "rgba(16, 185, 129, 0.16)",
      "--accent-border": "rgba(16, 185, 129, 0.38)",
      "--accent-fg": "#022c22",
      "--glow-1": "rgba(16, 185, 129, 0.12)",
      "--glow-2": "rgba(34, 211, 238, 0.09)",
      "--shadow-card": "0 8px 28px rgba(0, 0, 0, 0.36)",
      "--cell-empty": "rgba(18, 45, 36, 0.80)",
      "--cell-empty-border": "rgba(38, 94, 76, 0.45)",
      "--cell-future": "rgba(10, 25, 20, 0.60)",
      "--cell-future-border": "rgba(22, 56, 45, 0.42)",
    },
    chart: {
      barStart: "#10b981",
      barEnd: "rgba(16, 185, 129, 0.22)",
      line: "#22d3ee",
      areaStart: "rgba(34, 211, 238, 0.24)",
      areaEnd: "rgba(34, 211, 238, 0.0)",
      axisLine: "#183d31",
      axisText: "#7aa896",
      splitLine: "rgba(24, 61, 49, 0.65)",
      tooltipBg: "rgba(9, 22, 18, 0.96)",
      tooltipBorder: "rgba(16, 185, 129, 0.40)",
      tooltipText: "#ecfdf5",
    },
  },
};

export const THEME_LIST: ThemeSpec[] = [
  THEMES.tomori,
  THEMES.sakura,
  THEMES.midnight,
  THEMES.velvet,
  THEMES.emerald,
];

const STORAGE_KEY = "suzu_webui_theme_v2";

export function loadSavedTheme(): ThemeId {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY) as ThemeId | null;
    if (raw && raw in THEMES) return raw;
  } catch {
    // ignore storage errors
  }
  return "tomori";
}

export function applyTheme(themeId: ThemeId): ThemeSpec {
  const spec = THEMES[themeId] || THEMES.tomori;
  const root = document.documentElement;
  root.setAttribute("data-theme", spec.id);
  root.setAttribute("data-mode", spec.mode);
  root.classList.toggle("dark", spec.mode === "dark");
  root.style.colorScheme = spec.mode;
  for (const [k, v] of Object.entries(spec.vars)) {
    root.style.setProperty(k, v);
  }
  try {
    window.localStorage.setItem(STORAGE_KEY, spec.id);
  } catch {
    // ignore storage errors
  }
  return spec;
}
