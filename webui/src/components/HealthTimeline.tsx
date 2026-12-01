import React, { useState } from "react";
import type { TimelineCell } from "../api";

interface Props {
  timeline: {
    day: string;
    ok_total: number;
    fail_total: number;
    success_rate: number;
    cells: TimelineCell[];
  };
}

function cellStyle(status: TimelineCell["status"]): React.CSSProperties {
  if (status === "empty") {
    return {
      background: "var(--cell-empty)",
      borderColor: "var(--cell-empty-border)",
    };
  }
  if (status === "future") {
    return {
      background: "var(--cell-future)",
      borderColor: "var(--cell-future-border)",
    };
  }
  return {};
}

const CELL_CLASS: Record<TimelineCell["status"], string> = {
  ok: "bg-emerald-400/90 border-emerald-300/50 shadow-[0_0_8px_rgba(52,211,153,0.32)]",
  warn: "bg-amber-400/90 border-amber-300/50",
  fail: "bg-rose-500/90 border-rose-400/60 shadow-[0_0_8px_rgba(244,63,94,0.32)]",
  empty: "",
  future: "",
};

export const HealthTimeline: React.FC<Props> = ({ timeline }) => {
  const [hovered, setHovered] = useState<TimelineCell | null>(null);
  const [pinnedKey, setPinnedKey] = useState<string | null>(null);
  const rows = [0, 1, 2, 3, 4, 5];

  const pinnedCell = pinnedKey
    ? timeline.cells.find((c) => c.time_label === pinnedKey) || null
    : null;
  const activeCell = hovered || pinnedCell;

  return (
    <div className="glass-card rounded-2xl p-4 flex flex-col justify-between">
      <div>
        <div className="flex items-start justify-between mb-3">
          <div>
            <div className="text-sm font-semibold text-main">请求健康时间线（今日）</div>
            <div className="text-[11px] text-muted mt-0.5">
              按 10 分钟聚合今日请求健康状态（{timeline.day}）· 悬停或点击色块看各模型明细
            </div>
          </div>
          <div className="text-right">
            <span className="inline-flex items-center px-2 py-0.5 rounded-md text-xs font-semibold border badge-ok">
              {(timeline.success_rate * 100).toFixed(1)}%
            </span>
            <div className="text-[11px] text-muted mt-1 flex items-center justify-end gap-2">
              <span className="text-emerald-500">● {timeline.ok_total}</span>
              <span className="text-rose-500">● {timeline.fail_total}</span>
            </div>
          </div>
        </div>

        {/* Hour header */}
        <div className="grid grid-cols-[26px_repeat(24,minmax(0,1fr))] gap-1 text-[10px] text-muted mb-1">
          <div />
          {Array.from({ length: 24 }, (_, h) => (
            <div key={h} className="text-center">
              {h % 6 === 0 || h === 23 ? String(h).padStart(2, "0") : ""}
            </div>
          ))}
        </div>

        {/* 6 rows x 24 cols */}
        <div className="space-y-1">
          {rows.map((slot) => (
            <div
              key={slot}
              className="grid grid-cols-[26px_repeat(24,minmax(0,1fr))] gap-1 items-center"
            >
              <span className="text-[10px] text-muted text-right pr-1">{slot * 10}</span>
              {Array.from({ length: 24 }, (_, hour) => {
                const cell = timeline.cells[slot * 24 + hour];
                if (!cell) {
                  return (
                    <div
                      key={hour}
                      className="h-4 rounded-[3px] border"
                      style={cellStyle("empty")}
                    />
                  );
                }
                const isPinned = pinnedKey === cell.time_label;
                return (
                  <div
                    key={hour}
                    onMouseEnter={() => setHovered(cell)}
                    onMouseLeave={() => setHovered(null)}
                    onClick={() =>
                      setPinnedKey((prev) =>
                        prev === cell.time_label ? null : cell.time_label
                      )
                    }
                    style={cellStyle(cell.status)}
                    className={`h-4 rounded-[3px] border transition-transform hover:scale-110 cursor-pointer ${CELL_CLASS[cell.status]} ${
                      isPinned ? "ring-2 ring-sky-400 scale-110" : ""
                    }`}
                  />
                );
              })}
            </div>
          ))}
        </div>
      </div>

      {/* Footer: Legend or Active Cell Per-Model Breakdown */}
      <div className="mt-3 pt-2.5 border-t themed-divider text-[11px] text-muted space-y-2">
        {activeCell ? (
          <>
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <span>
                <strong className="text-main font-mono">{activeCell.time_label}</strong> · 共{" "}
                {activeCell.total} 次（成功{" "}
                <span className="text-emerald-500 font-semibold">{activeCell.ok}</span> / 失败{" "}
                <span className="text-rose-500 font-semibold">{activeCell.fail}</span>）
              </span>
              {pinnedCell && !hovered && (
                <button
                  onClick={() => setPinnedKey(null)}
                  className="text-[10px] hover:underline"
                  style={{ color: "var(--accent)" }}
                >
                  取消固定
                </button>
              )}
            </div>

            {activeCell.models && activeCell.models.length > 0 ? (
              <div className="flex flex-wrap gap-1.5">
                {activeCell.models.map((m) => {
                  const badgeCls =
                    m.fail === 0
                      ? "badge-ok"
                      : m.ok === 0
                      ? "badge-err"
                      : "badge-warn";
                  const summary =
                    m.fail === 0
                      ? `✓ ${m.ok}`
                      : m.ok === 0
                      ? `✕ ${m.fail}`
                      : `✓ ${m.ok} / ✕ ${m.fail}`;
                  return (
                    <span
                      key={m.model_key}
                      title={
                        m.last_error
                          ? `${m.model_key}\n最近错误：${m.last_error}`
                          : `${m.model_key}（成功 ${m.ok} / 失败 ${m.fail}）`
                      }
                      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md border text-[10px] font-mono ${badgeCls}`}
                    >
                      <span className="font-semibold">{m.model_key}</span>
                      <span className="opacity-90">{summary}</span>
                    </span>
                  );
                })}
              </div>
            ) : activeCell.total === 0 ? (
              <div className="text-[10px] text-muted">该 10 分钟时段内无模型请求</div>
            ) : null}
          </>
        ) : (
          <div className="flex items-center justify-between gap-3 flex-wrap">
            <div className="flex items-center gap-3 flex-wrap">
              <span className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-[2px] border" style={cellStyle("empty")} />
                无请求
              </span>
              <span className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-[2px] bg-emerald-400" />
                成功
              </span>
              <span className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-[2px] bg-amber-400" />
                部分失败
              </span>
              <span className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-[2px] bg-rose-500" />
                全部失败
              </span>
            </div>
            <span className="text-[10px] text-muted">点击任意色块可固定查看模型明细</span>
          </div>
        )}
      </div>
    </div>
  );
};
