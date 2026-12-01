import React, { useEffect, useRef } from "react";
import * as echarts from "echarts";
import type { ThemeSpec } from "../themes";

interface Point {
  label: string;
  calls: number;
  tokens: number;
  cached: number;
}

interface Props {
  data: Point[];
  rangeLabel: string;
  theme: ThemeSpec;
}

export const TrafficChart: React.FC<Props> = ({ data, rangeLabel, theme }) => {
  const ref = useRef<HTMLDivElement | null>(null);
  const instRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    if (!ref.current) return;
    if (!instRef.current) {
      instRef.current = echarts.init(ref.current);
    }
    const chart = instRef.current;
    const labels = data.map((d) => d.label);
    const tokens = data.map((d) => d.tokens);
    const calls = data.map((d) => d.calls);
    const c = theme.chart;

    chart.setOption({
      backgroundColor: "transparent",
      tooltip: {
        trigger: "axis",
        backgroundColor: c.tooltipBg,
        borderColor: c.tooltipBorder,
        borderWidth: 1,
        textStyle: { color: c.tooltipText, fontSize: 12 },
        axisPointer: { type: "shadow" },
      },
      grid: { left: 46, right: 36, top: 20, bottom: 26 },
      xAxis: {
        type: "category",
        data: labels,
        axisLine: { lineStyle: { color: c.axisLine } },
        axisLabel: { color: c.axisText, fontSize: 11 },
      },
      yAxis: [
        {
          type: "value",
          splitLine: { lineStyle: { color: c.splitLine, type: "dashed" } },
          axisLabel: {
            color: c.axisText,
            fontSize: 11,
            formatter: (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(1)}K` : `${v}`),
          },
        },
        {
          type: "value",
          splitLine: { show: false },
          axisLabel: { color: c.line, fontSize: 11 },
        },
      ],
      series: [
        {
          name: "Token",
          type: "bar",
          barMaxWidth: 22,
          data: tokens,
          itemStyle: {
            borderRadius: [6, 6, 0, 0],
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: c.barStart },
              { offset: 1, color: c.barEnd },
            ]),
          },
        },
        {
          name: "调用",
          type: "line",
          yAxisIndex: 1,
          smooth: 0.35,
          symbolSize: 6,
          data: calls,
          itemStyle: { color: c.line },
          lineStyle: { width: 2.2, color: c.line },
          areaStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: c.areaStart },
              { offset: 1, color: c.areaEnd },
            ]),
          },
        },
      ],
    });

    const onResize = () => chart.resize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [data, theme]);

  useEffect(() => {
    return () => {
      instRef.current?.dispose();
      instRef.current = null;
    };
  }, []);

  return (
    <div className="glass-card rounded-2xl p-4 flex flex-col">
      <div className="flex items-center justify-between mb-2">
        <div className="text-sm font-semibold text-main">流量趋势（{rangeLabel}）</div>
        <div className="flex items-center gap-3 text-[11px] text-muted">
          <span className="flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full" style={{ background: theme.chart.line }} />
            调用
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full" style={{ background: theme.chart.barStart }} />
            Token
          </span>
        </div>
      </div>
      <div ref={ref} className="w-full h-52" />
    </div>
  );
};
