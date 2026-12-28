"use client";
import { memo } from "react";
import ReactEChartsCore from "echarts-for-react/lib/core";
import * as echarts from "echarts/core";
import { LineChart, BarChart, CandlestickChart, PieChart } from "echarts/charts";
import { CanvasRenderer } from "echarts/renderers";
import {
  GridComponent,
  TooltipComponent,
  AxisPointerComponent,
  DataZoomComponent,
} from "echarts/components";
import { colors as c, num, yi } from "@/lib/format";
import type { Breadth, Turnover, Candle, WindowSize, Trend } from "@/lib/api";

echarts.use([
  LineChart,
  BarChart,
  CandlestickChart,
  PieChart,
  CanvasRenderer,
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  AxisPointerComponent,
]);

const common = {
  animation: false,
  textStyle: { color: "#9aaac1", fontFamily: 'Arial,"Microsoft YaHei",sans-serif' },
  tooltip: {
    trigger: "axis",
    confine: true,
    renderMode: "richText",
    backgroundColor: "#172434",
    borderColor: "#3a4b5f",
    textStyle: { color: "#eff5ff", fontSize: 12 },
    axisPointer: { type: "line", lineStyle: { color: "#607189", type: "dashed" } },
  },
  grid: { left: 55, right: 16, top: 14, bottom: 30, outerBoundsMode: "none" },
};
const axis = (dates: string[]) => ({
  type: "category",
  data: dates,
  axisLine: { lineStyle: { color: "#304054" } },
  axisTick: { show: false },
  axisLabel: {
    color: "#8494aa",
    fontSize: 11,
    margin: 12,
    hideOverlap: true,
    formatter: (v: string) =>
      dates[0]?.slice(0, 4) !== dates.at(-1)?.slice(0, 4) ? v : v.slice(5).replace("-", "/"),
  },
});
const y = {
  type: "value",
  splitNumber: 4,
  splitLine: { lineStyle: { color: "#263444", type: "dashed" } },
  axisLabel: {
    color: "#8494aa",
    fontSize: 11,
    formatter: (n: number) => n.toLocaleString("zh-CN"),
  },
};
function draw(option: object, label: string) {
  return (
    <div className="chart" role="img" aria-label={label}>
      <ReactEChartsCore
        echarts={echarts}
        notMerge
        option={option}
        style={{ height: "100%", width: "100%" }}
      />
    </div>
  );
}
type ChartProps =
  | { kind: "ring"; row: Breadth }
  | { kind: "amount"; rows: Turnover[]; field: "sample_total" | "SH" | "SZ" | "BJ" }
  | { kind: "breadth"; rows: Breadth[] }
  | { kind: "coverage"; rows: Trend[] }
  | { kind: "exchanges"; rows: Trend[] }
  | { kind: "candle"; rows: Candle[]; enabled: WindowSize[] };
function Chart(props: ChartProps) {
  if (props.kind === "ring") {
    const r = props.row;
    return draw(
      {
        animation: false,
        series: [
          {
            type: "pie",
            radius: ["76%", "97%"],
            padAngle: 1.6,
            label: { show: false },
            emphasis: { scale: false },
            color: [c.up, c.flat, c.down],
            data: [r.up, r.flat, r.down],
          },
        ],
      },
      "可比样本涨跌分布",
    );
  }
  const dates = props.rows.map((r) => r.trading_date);
  if (props.kind === "coverage" || props.kind === "exchanges") {
    const coverage = props.kind === "coverage";
    const fields = coverage ? (["valid_count"] as const) : (["SH", "SZ", "BJ"] as const);
    return draw(
      {
        ...common,
        xAxis: { ...axis(dates), boundaryGap: false },
        yAxis: { ...y, scale: coverage },
        series: fields.map((key, i) => ({
          type: "line",
          name: coverage ? "有效记录（只）" : ["沪市", "深市", "北交所"][i] + "（亿元）",
          data: props.rows.map((r) => (coverage ? r.valid_count : yi(r[key]))),
          showSymbol: false,
          lineStyle: { width: 1.6 },
          color: coverage ? c.ma120 : [c.accent, c.ma5, c.ma10][i],
          tooltip: { valueFormatter: (v: number | null) => num(v, coverage ? 0 : 2) },
          areaStyle: coverage ? { opacity: 0.09 } : undefined,
        })),
      },
      coverage ? "有效记录趋势" : "交易所样本成交额对比",
    );
  }
  if (props.kind === "amount") {
    return draw(
      {
        ...common,
        xAxis: { ...axis(dates), boundaryGap: false },
        yAxis: { ...y, scale: true },
        grid: { ...common.grid, right: 24 },
        series: [
          {
            name: "样本成交额（亿元）",
            type: "line",
            showSymbol: dates.length < 25,
            symbol: "circle",
            symbolSize: 7,
            data: props.rows.map((r) => yi(r[props.field])),
            itemStyle: { color: c.accent, borderColor: "#132538", borderWidth: 1.5 },
            lineStyle: { width: 2.5 },
            areaStyle: {
              color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: "#2695e65c" },
                { offset: 1, color: "#2695e600" },
              ]),
            },
            tooltip: { valueFormatter: (v: number | null) => num(v) },
          },
        ],
      },
      "历史样本成交额走势",
    );
  }
  if (props.kind === "breadth") {
    const rows = props.rows;
    return draw(
      {
        ...common,
        xAxis: axis(dates),
        yAxis: y,
        grid: { ...common.grid, left: 46 },
        tooltip: {
          ...common.tooltip,
          axisPointer: { type: "shadow" },
          formatter: (p: { dataIndex: number }[]) => {
            const r = rows[p[0]?.dataIndex];
            if (!r) return "";
            return r.up == null
              ? r.trading_date + "\n无可比前收盘价"
              : r.trading_date +
                  "\n上涨 " +
                  num(r.up, 0) +
                  "\n下跌 " +
                  num(r.down, 0) +
                  "\n平盘 " +
                  num(r.flat, 0) +
                  "\n相邻可比 " +
                  num(r.adjacent_count, 0) +
                  "   跨缺日 " +
                  num(r.gap_comparisons, 0);
          },
        },
        series: (["up", "flat", "down"] as const).map((key, i) => ({
          name: ["上涨", "平盘", "下跌"][i],
          type: "bar",
          stack: "breadth",
          barMaxWidth: 36,
          barWidth: dates.length > 100 ? "100%" : "70%",
          itemStyle: { color: c[key], borderRadius: i === 2 ? [3, 3, 0, 0] : 0 },
          data: rows.map((r) => r[key]),
        })),
      },
      "历史样本上涨、平盘、下跌家数",
    );
  }
  const rows = props.rows;
  const enabled = props.enabled;
  const grids = { left: 56, right: 24, outerBoundsMode: "none" };
  return draw(
    {
      ...common,
      grid: [
        { ...grids, top: "4%", height: "53%" },
        { ...grids, top: "61%", bottom: 68 },
      ],
      dataZoom: [
        { type: "inside", xAxisIndex: [0, 1], filterMode: "filter", minValueSpan: 3 },
        {
          type: "slider",
          xAxisIndex: [0, 1],
          bottom: 5,
          height: 22,
          left: 56,
          right: 24,
          minValueSpan: 3,
          borderColor: "#2b4158",
          fillerColor: "#51c9fc26",
          handleStyle: { color: c.accent },
          textStyle: { color: "#c4d5e6" },
        },
      ],
      axisPointer: { link: [{ xAxisIndex: "all" }] },
      tooltip: {
        ...common.tooltip,
        axisPointer: { type: "cross" },
        formatter: (p: { dataIndex: number }[]) => {
          const r = rows[p[0]?.dataIndex];
          if (!r) return "";

          return [
            r.trading_date,
            "开 " + num(r.open_price) + "   收 " + num(r.close_price),
            "高 " + num(r.high_price) + "   低 " + num(r.low_price),
            ...enabled.map((n) => "MA" + n + "  " + num(r[`ma${n}`], 3)),
            ...(r.incomplete ? ["周期边界待核"] : []),
            "成交量  " + num(r.volume, 0) + " 股",
            "成交额  " + num(r.turnover) + " 元",
          ].join("\n");
        },
      },
      xAxis: [
        { ...axis(dates), axisLabel: { show: false } },
        { ...axis(dates), gridIndex: 1 },
      ],
      yAxis: [
        { ...y, scale: true },
        { ...y, gridIndex: 1, splitNumber: 2 },
      ],
      series: [
        {
          name: "K 线",
          type: "candlestick",
          barMaxWidth: 36,
          itemStyle: { color: c.up, color0: c.down, borderColor: c.up, borderColor0: c.down },
          data: rows.map((r) => ({
            value: [r.open_price, r.close_price, r.low_price, r.high_price],
            itemStyle:
              r.open_price === r.close_price ? { color: c.flat, borderColor: c.flat } : undefined,
          })),
        },
        ...enabled.map((n) => {
          const key = `ma${n}` as const;
          return {
            name: key.toUpperCase(),
            type: "line",
            showSymbol: false,
            symbol: "circle",
            symbolSize: 6,
            lineStyle: { width: 1.4 },
            itemStyle: { color: c[key] },
            data: rows.map((r) => r[key]),
          };
        }),
        {
          type: "bar",
          name: "成交量（万股）",
          xAxisIndex: 1,
          yAxisIndex: 1,
          barMaxWidth: 36,
          data: rows.map((r) => ({
            value: r.volume / 10000,
            itemStyle: {
              color:
                r.close_price > r.open_price
                  ? c.up
                  : r.close_price < r.open_price
                    ? c.down
                    : c.flat,
              opacity: 0.78,
            },
          })),
        },
      ],
    },
    "K 线、均线及成交量",
  );
}
export default memo(Chart);
