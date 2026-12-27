"use client";
import ReactEChartsCore from "echarts-for-react/lib/core";
import * as echarts from "echarts/core";
import { LineChart, BarChart, CandlestickChart, PieChart } from "echarts/charts";
import { CanvasRenderer } from "echarts/renderers";
import { GridComponent, TooltipComponent, AxisPointerComponent } from "echarts/components";
import { colors as c, num, yi } from "@/lib/format";
import type { Breadth, Turnover, Bar, MA } from "@/lib/api";

echarts.use([
  LineChart,
  BarChart,
  CandlestickChart,
  PieChart,
  CanvasRenderer,
  GridComponent,
  TooltipComponent,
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
    formatter: (v: string) => v.slice(5).replace("-", "/"),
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
  | { kind: "candle"; rows: Bar[]; averages: MA[] };
export default function Chart(props: ChartProps) {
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
            smooth: 0.18,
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
                  num(r.flat, 0);
          },
        },
        series: (["up", "flat", "down"] as const).map((key, i) => ({
          name: ["上涨", "平盘", "下跌"][i],
          type: "bar",
          stack: "breadth",
          barMaxWidth: 36,
          barWidth: "55%",
          itemStyle: { color: c[key], borderRadius: i === 2 ? [3, 3, 0, 0] : 0 },
          data: rows.map((r) => r[key]),
        })),
      },
      "历史样本上涨、平盘、下跌家数",
    );
  }
  const rows = props.rows;
  const mas = new Map(props.averages.map((v) => [v.trading_date, v]));
  const grids = { left: 72, right: 22, outerBoundsMode: "none" };
  return draw(
    {
      ...common,
      grid: [
        { ...grids, top: "5%", height: "60%" },
        { ...grids, top: "74%", height: "18%" },
      ],
      axisPointer: { link: [{ xAxisIndex: "all" }] },
      tooltip: {
        ...common.tooltip,
        axisPointer: { type: "cross" },
        formatter: (p: { dataIndex: number }[]) => {
          const r = rows[p[0]?.dataIndex];
          if (!r) return "";
          const m = mas.get(r.trading_date);
          return [
            r.trading_date,
            "开 " + num(r.open_price) + "   收 " + num(r.close_price),
            "高 " + num(r.high_price) + "   低 " + num(r.low_price),
            "MA5  " + num(m?.ma5, 3) + "   MA10  " + num(m?.ma10, 3),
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
          name: "日 K",
          type: "candlestick",
          barMaxWidth: 36,
          itemStyle: { color: c.up, color0: c.down, borderColor: c.up, borderColor0: c.down },
          data: rows.map((r) => ({
            value: [r.open_price, r.close_price, r.low_price, r.high_price],
            itemStyle:
              r.open_price === r.close_price ? { color: c.flat, borderColor: c.flat } : undefined,
          })),
        },
        ...(["ma5", "ma10"] as const).map((key) => ({
          name: key.toUpperCase(),
          type: "line",
          showSymbol: true,
          symbol: "circle",
          symbolSize: 6,
          lineStyle: { width: 2 },
          itemStyle: { color: c[key] },
          data: rows.map((r) => mas.get(r.trading_date)?.[key] ?? null),
        })),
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
    "日 K、MA5、MA10 及成交量",
  );
}
