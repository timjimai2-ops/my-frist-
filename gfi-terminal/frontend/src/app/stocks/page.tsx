"use client";
import { Suspense, useState } from "react";
import StockSearch, { exchanges } from "@/components/StockSearch";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ChartCandlestick, Info } from "lucide-react";
import { Chart, Wait, Quality, Dot, Refresh } from "@/components/Common";
import { useData, type Catalog, type HistoryData, type Bar, type MA } from "@/lib/api";
import { num, clock, colors, yi } from "@/lib/format";

function StockView({ code }: { code: string }) {
  const [version, refresh] = useState(0);
  const profile = useData<Catalog>("stocks/" + code + "/profile", version);
  const stock = profile.data?.items[0];
  const bars = useData<HistoryData<Bar>>("stocks/" + code + "/daily-k?recent=10", version);
  const ma = useData<HistoryData<MA>>("indicators/ma?thscode=" + code + "&recent=10", version);
  const r = bars.data?.items.at(-1);
  const averages = ma.data?.items ?? [];
  const a = averages.find((i) => i.trading_date === r?.trading_date);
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
      {r && bars.data ? (
        <>
          <section className="panel stock">
            <div className="row panelhead">
              <ChartCandlestick />
              <h2>{r.thscode}</h2>
              <b className="label">日 K</b>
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
              <Dot color={colors.ma5} />
              MA5 <b>{num(a?.ma5, 3)}</b>
              <Dot color={colors.ma10} />
              MA10 <b>{num(a?.ma10, 3)}</b>
              <span>成交量 · 万股</span>
            </div>
            <div className="kchart">
              <Chart kind="candle" rows={bars.data.items} averages={averages} />
            </div>
            <div className="note caution">
              <Info size={14} />
              {ma.error
                ? "均线不可用：" + ma.error
                : !ma.data
                  ? "正在读取均线…"
                  : "均线按有效收盘价计算，不足 5 / 10 条时留空。未复权价格受除权除息影响。"}
            </div>
          </section>
          <section className="panel history">
            <h2>历史日线</h2>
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
                      "MA5",
                      "MA10",
                    ].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {bars.data.items
                    .slice()
                    .reverse()
                    .map((v) => {
                      const m = averages.find((x) => x.trading_date === v.trading_date);
                      return (
                        <tr key={v.trading_date}>
                          <td>{v.trading_date}</td>
                          <td>{num(v.open_price)}</td>
                          <td>{num(v.high_price)}</td>
                          <td>{num(v.low_price)}</td>
                          <td>{num(v.close_price)}</td>
                          <td>{num(v.volume, 0)}</td>
                          <td>{num(v.turnover)}</td>
                          <td>{num(m?.ma5, 3)}</td>
                          <td>{num(m?.ma10, 3)}</td>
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
      ) : (
        <section className="panel">
          <Wait error={bars.error} />
        </section>
      )}
    </>
  );
}
function StockPage() {
  const code = (useSearchParams().get("code") ?? "600519.SH").toUpperCase();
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
  return <StockView key={code} code={code} />;
}
export default function Page() {
  return (
    <Suspense fallback={<Wait />}>
      <StockPage />
    </Suspense>
  );
}
