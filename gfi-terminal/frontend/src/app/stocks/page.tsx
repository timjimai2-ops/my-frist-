"use client";
import { Suspense, useState, useEffect } from "react";
import StockSearch, { exchanges } from "@/components/StockSearch";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { RangePicker } from "@/components/RangePicker";
import { ChartCandlestick, Info, Maximize2, Minimize2 } from "lucide-react";
import { Chart, Wait, Quality, Dot, Refresh } from "@/components/Common";
import {
  useData,
  type Catalog,
  type HistoryData,
  type Candle,
  type WindowSize,
  windows,
} from "@/lib/api";
import { num, clock, colors, yi } from "@/lib/format";

function StockView({ code }: { code: string }) {
  const [version, refresh] = useState(0);
  const profile = useData<Catalog>("stocks/" + code + "/profile", version);
  const stock = profile.data?.items[0];
  const params = useSearchParams();
  const initialPeriod = params.get("interval") || "";
  const initialSpan = params.get("span") || "";
  const [interval, period] = useState(
    ["1d", "1w", "1mo"].includes(initialPeriod) ? initialPeriod : "1d",
  );
  const [span, range] = useState(
    "span=" +
      (["1m", "3m", "6m", "1y", "3y", "5y", "10y", "all"].includes(initialSpan)
        ? initialSpan
        : "1y"),
  );
  const [enabled, toggle] = useState<WindowSize[]>([5, 10, 20, 60]);
  const [expanded, expand] = useState(false);
  const [page, jump] = useState(0);
  const bars = useData<HistoryData<Candle>>(
    "stocks/" + code + "/candles?interval=" + interval + "&" + span,
    version,
    true,
  );
  const r = bars.data?.items.at(-1);
  const label = interval === "1w" ? "周" : interval === "1mo" ? "月" : "日";
  useEffect(() => {
    function escape(e: KeyboardEvent) {
      if (e.key === "Escape") expand(false);
    }
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, []);
  return (
    <>
      <div className="title">
        <h1>个股行情</h1>
        <Quality status={bars.data?.quality_status} />
        <div className="actions">
          <Refresh onClick={() => refresh(version + 1)} />
        </div>
      </div>
      <section className="panel stockfilter">
        <StockSearch />
        <span>快捷查询</span>
        {["600519.SH", "000001.SZ", "920000.BJ"].map((c) => (
          <Link className={code === c ? "selected" : ""} key={c} href={"/stocks?code=" + c}>
            {c}
          </Link>
        ))}
      </section>
      <section className="panel security">
        {stock ? (
          <>
            <div className="row panelhead">
              <h2>{stock.name}</h2>
              <code>{stock.thscode}</code>
              <b className="label">
                {exchanges[stock.exchange]} · {stock.exchange}
              </b>
              <Quality status={stock.data_quality} />
            </div>
            <div className="facts">
              {[
                ["资产类型", stock.asset_type],
                ["币种", stock.currency],
                ["上市日期", stock.list_date],
                ["最后交易日", stock.last_trade_date],
                ["上市状态", "未知"],
                ["停牌状态", "未知"],
              ].map(([label, value]) => (
                <div key={label}>
                  {label}
                  <b>{value ?? "未知"}</b>
                </div>
              ))}
            </div>
            <div className="factSource">
              <span>{stock.source}</span>
              <span>
                资料更新{" "}
                {new Date(stock.updated_at).toLocaleString("sv-SE", { timeZone: "Asia/Shanghai" })}
              </span>
              <span>来源就绪 {clock(stock.source_timestamp_ms)}</span>
            </div>
          </>
        ) : (
          <div role="status">{profile.error ?? "正在读取证券资料…"}</div>
        )}
      </section>
      <section className={"panel stock researchStock" + (expanded ? " wideChart" : "")}>
        <div className="chartToolbar">
          <div className="switch">
            {[
              ["1d", "日K"],
              ["1w", "周K"],
              ["1mo", "月K"],
            ].map(([v, l]) => (
              <button
                key={v}
                aria-pressed={interval === v}
                onClick={() => {
                  period(v);
                  jump(0);
                }}
              >
                {l}
              </button>
            ))}
          </div>
          <RangePicker
            query={span}
            change={(q) => {
              range(q);
              jump(0);
            }}
          />
          <button
            className="btn"
            aria-label={expanded ? "还原图表" : "扩大图表"}
            onClick={() => expand(!expanded)}
          >
            {expanded ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
          </button>
        </div>
        {r && bars.data ? (
          <>
            <div className="row panelhead">
              <ChartCandlestick />
              <h2>{r.thscode}</h2>
              <b className="label">
                {label} K · {bars.data.total} 根
              </b>
              {r.incomplete && <b className="label">末期边界待核</b>}
              <b className="label">{r.adjusted === "none" ? "未复权 (none)" : r.adjusted}</b>
              <time>
                {bars.data.start_date} 至 {bars.data.end_date}
              </time>
            </div>
            <div className="metrics">
              {[
                ["收盘", num(r.close_price)],
                ["开盘", num(r.open_price)],
                ["最高", num(r.high_price)],
                ["最低", num(r.low_price)],
                ["成交量（股）", num(r.volume, 0)],
                ["成交额（亿元）", num(yi(r.turnover))],
              ].map(([label, n]) => (
                <div key={label}>
                  {label}
                  <b>{n}</b>
                </div>
              ))}
            </div>
            <div className="maLegend">
              {windows.map((n) => {
                const k = `ma${n}` as const;
                return (
                  <button
                    key={n}
                    aria-pressed={enabled.includes(n)}
                    onClick={() =>
                      toggle((old) => (old.includes(n) ? old.filter((x) => x !== n) : [...old, n]))
                    }
                  >
                    <Dot color={colors[k]} />
                    MA{n} <b>{num(r[k], 3)}</b>
                  </button>
                );
              })}
              <span>成交量 · 万股</span>
            </div>
            <div className="kchart">
              <Chart kind="candle" rows={bars.data.items} enabled={enabled} />
            </div>
            <div className="note caution">
              <Info size={14} />按{label}线收盘价计算，历史不足留空。未复权，除权除息会影响价格。
              {interval !== "1d" && " * 表示周期可能未完整，节假日边界待核。"}
            </div>
          </>
        ) : (
          <Wait error={bars.error} />
        )}
      </section>
      {bars.data && (
        <>
          <section className="panel history">
            <div className="row panelhead">
              <h2>历史{label}线</h2>
              <div className="paging">
                <button disabled={!page} onClick={() => jump(page - 1)}>
                  上一页
                </button>
                {page + 1} / {Math.ceil(bars.data.total / 30)}
                <button
                  disabled={(page + 1) * 30 >= bars.data.total}
                  onClick={() => jump(page + 1)}
                >
                  下一页
                </button>
              </div>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {[
                      "交易日期",
                      "开盘",
                      "最高",
                      "最低",
                      "收盘",
                      "成交量（股）",
                      "成交额（元）",
                      ...windows.map((n) => "MA" + n),
                    ].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {bars.data.items
                    .slice()
                    .reverse()
                    .slice(page * 30, page * 30 + 30)
                    .map((v) => {
                      return (
                        <tr key={v.trading_date}>
                          <td>
                            {v.trading_date}
                            {v.incomplete ? " *" : ""}
                          </td>
                          <td>{num(v.open_price)}</td>
                          <td>{num(v.high_price)}</td>
                          <td>{num(v.low_price)}</td>
                          <td>{num(v.close_price)}</td>
                          <td>{num(v.volume, 0)}</td>
                          <td>{num(v.turnover)}</td>
                          {windows.map((n) => (
                            <td key={n}>{num(v[`ma${n}`], 3)}</td>
                          ))}
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            </div>
          </section>
          <footer>
            <div>数据来源 {bars.data.source.join("、")} · 本地 DuckDB</div>
            <div>本地获取 {clock(bars.data.fetched_at)}</div>
            <div>页面刷新 {clock(bars.received)}</div>
          </footer>
        </>
      )}
    </>
  );
}
function StockPage() {
  const params = useSearchParams();
  const code = (params.get("code") ?? "600519.SH").toUpperCase();
  if (!/^\d{6}\.(SH|SZ|BJ)$/.test(code))
    return (
      <>
        <h1>个股行情</h1>
        <section className="panel stockfilter">
          <StockSearch />
          请输入完整股票代码，例如 600519.SH
        </section>
      </>
    );
  return <StockView key={params.toString()} code={code} />;
}
export default function Page() {
  return (
    <Suspense fallback={<Wait />}>
      <StockPage />
    </Suspense>
  );
}
