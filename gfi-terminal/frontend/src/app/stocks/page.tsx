"use client";
import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams, useRouter } from "next/navigation";
import { ChartCandlestick, Info, Search } from "lucide-react";
import { Chart, Wait, Quality, Dot, Refresh } from "@/components/Common";
import { useData, type HistoryData, type Bar, type MA } from "@/lib/api";
import { num, clock, colors, yi } from "@/lib/format";

function StockView({ code }: { code: string }) {
  const [version, refresh] = useState(0);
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
        <StockForm initial={code} />
        <span>快捷查询</span>
        {["600519.SH", "000001.SZ", "920000.BJ"].map((c) => (
          <Link className={code === c ? "selected" : ""} key={c} href={"/stocks?code=" + c}>
            {c}
          </Link>
        ))}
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
function StockForm({ initial }: { initial: string }) {
  const router = useRouter();
  const [code, update] = useState(initial);
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        router.push("/stocks?code=" + code.trim().toUpperCase());
      }}
    >
      <input
        aria-label="股票代码"
        value={code}
        onChange={(e) => update(e.target.value.toUpperCase())}
        required
        pattern="[0-9]{6}[.](SH|SZ|BJ)"
        title="代码格式示例 600519.SH"
        placeholder="输入股票代码"
      />
      <button className="btn">
        <Search size={15} />
        查询
      </button>
    </form>
  );
}
function StockPage() {
  const code = (useSearchParams().get("code") ?? "600519.SH").toUpperCase();
  if (!/^\d{6}\.(SH|SZ|BJ)$/.test(code))
    return (
      <>
        <h1>个股行情</h1>
        <section className="panel stockfilter">
          <StockForm initial="" />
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
