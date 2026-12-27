"use client";
import { useState } from "react";
import {
  ArrowDownRight,
  ArrowUpRight,
  Minus,
  CalendarDays,
  ChevronDown,
  Clock3,
  Database,
  ChartNoAxesColumn,
  ChartSpline,
  ChartPie,
  Info,
} from "lucide-react";
import { Chart, Dot, Quality, Refresh, Wait } from "@/components/Common";
import {
  useData,
  type HistoryData,
  type Indices,
  type Breadth,
  type Turnover,
  type Coverage,
  type Summary,
} from "@/lib/api";
import { num, sign, signed, yi, colors, pct, clock } from "@/lib/format";

const benchmarks = [
  ["000001.SH", "上证指数"],
  ["399001.SZ", "深证成指"],
  ["399006.SZ", "创业板指"],
  ["000688.SH", "科创50"],
];
function IndexCards({ value, error }: { value?: Indices; error?: string }) {
  if (!value)
    return (
      <section className="panel">
        <Wait error={error && "指数快照 · " + error} />
      </section>
    );
  return (
    <div className="quotes">
      {benchmarks.map(([code, name]) => {
        const q = value.data.indices?.find((i) => i.index_code === code);
        const Arrow = !q?.change ? Minus : q.change > 0 ? ArrowUpRight : ArrowDownRight;
        return (
          <section className="panel quote" key={code}>
            <div className="row">
              <h3>{q?.index_name ?? name}</h3>
              <code>{code}</code>
              <span className={"arrow " + sign(q?.change)}>
                <Arrow size={17} />
              </span>
            </div>
            <div className="price">{num(q?.latest_price)}</div>
            <div className={"moves " + sign(q?.change)}>
              <span>{signed(q?.change)}</span>
              <strong className={sign(q?.change_percent)}>{signed(q?.change_percent, "%")}</strong>
              <time title={"快照就绪时间 " + clock(q?.data_timestamp)}>
                {q ? "就绪 " + clock(q.data_timestamp, false) : "暂无快照"}
              </time>
            </div>
          </section>
        );
      })}
    </div>
  );
}

function Distribution({ r }: { r: Breadth }) {
  return (
    <>
      <div className="distribution">
        <div className="breadthRing">
          <Chart kind="ring" row={r} />
          <div>
            <b>{num(r.comparable_count, 0)}</b>可比样本
          </div>
        </div>
        <div className="legendRows">
          {(["up", "down", "flat"] as const).map((k, i) => (
            <div className="row" key={k}>
              <Dot color={colors[k]} />
              {["上涨", "下跌", "平盘"][i]}
              <b className={k}>{num(r[k], 0)}</b>
            </div>
          ))}
        </div>
      </div>
      <div className="ratios">
        {[
          ["上涨比例", pct(r.up_ratio), "up"],
          ["下跌比例", pct(r.down_ratio), "down"],
          ["涨跌比", num(r.up_down_ratio, 3), ""],
        ].map(([label, v, t]) => (
          <div key={label}>
            {label}
            <b className={t}>{v}</b>
          </div>
        ))}
      </div>
    </>
  );
}
const markets = { sample_total: "合计", SH: "沪市", SZ: "深市", BJ: "北交所" };
type Exchange = keyof typeof markets;
function Amount({ rows }: { rows: Turnover[] }) {
  const [field, set] = useState<Exchange>("sample_total");
  const r = rows.at(-1)!;
  return (
    <>
      <div className="row panelhead">
        <ChartSpline />
        <h2>样本成交额</h2>
        <div className="switch">
          {(Object.keys(markets) as Exchange[]).map((k) => (
            <button type="button" aria-pressed={field === k} key={k} onClick={() => set(k)}>
              {markets[k]}
            </button>
          ))}
        </div>
      </div>
      <div className="amountline">
        <b>{num(yi(r[field]))}</b>亿元
        {field === "sample_total" && r.change_percent != null ? (
          <span title={"较上交易日，" + r.comparable_count + " 只共同样本"}>
            同股较上日{" "}
            <strong className={sign(r.change_percent)}>{signed(r.change_percent, "%")}</strong>
          </span>
        ) : (
          <span>{r.trading_date}</span>
        )}
      </div>
      <div className="amountChart">
        <Chart kind="amount" rows={rows} field={field} />
      </div>
    </>
  );
}
export default function Dashboard() {
  const [rev, refresh] = useState(0);
  const [period, range] = useState(10);
  const idx = useData<Indices>("market/indices", rev);
  const sum = useData<Summary>("market/history/summary", rev);
  const history = useData<HistoryData<Breadth>>("market/history/breadth?recent=10", rev);
  const turnover = useData<HistoryData<Turnover>>("market/history/turnover?recent=10", rev);
  const coverage = useData<HistoryData<Coverage>>("market/history/coverage?recent=1", rev);
  const r = history.data?.items.at(-1);
  const s = sum.data,
    cov = coverage.data?.items[0];
  const pageTime = Math.max(
    idx.received ?? 0,
    sum.received ?? 0,
    history.received ?? 0,
    turnover.received ?? 0,
    coverage.received ?? 0,
  );
  const errors = [idx, history, turnover, coverage, sum].every((x) => x.error);
  return (
    <>
      <div className="title">
        <h1>市场总览</h1>
        <Quality status={history.data?.quality_status || s?.quality_status || idx.data?.status} />
        <div className="actions">
          <label className="btn period">
            <CalendarDays size={15} />近 {period} 个交易日
            <ChevronDown size={14} />
            <select
              aria-label="历史图表周期"
              value={period}
              onChange={(e) => range(+e.target.value)}
            >
              {[5, 10].map((n) => (
                <option key={n} value={n}>
                  近 {n} 个交易日
                </option>
              ))}
            </select>
          </label>
          <Refresh onClick={() => refresh(rev + 1)} />
        </div>
      </div>
      {errors ? (
        <section className="panel pending">
          <Wait error={history.error} />
          <Refresh onClick={() => refresh(rev + 1)} />
        </section>
      ) : (
        <>
          <IndexCards value={idx.data} error={idx.error} />
          <div className="dashboard upper">
            <section className="panel distributionCard">
              <div className="row panelhead">
                <ChartPie />
                <h2>市场广度</h2>
                <time>{r?.trading_date}</time>
              </div>
              {r?.comparable_count ? (
                <Distribution r={r} />
              ) : (
                <Wait error={history.error || (r ? "缺少可比较的前收盘价" : undefined)} />
              )}
            </section>
            <section className="panel amount">
              {turnover.data ? (
                <Amount rows={turnover.data.items.slice(-period)} />
              ) : (
                <Wait error={turnover.error} />
              )}
            </section>
          </div>
          <div className="dashboard lower">
            <section className="panel trend">
              <div className="row panelhead">
                <ChartNoAxesColumn />
                <h2>历史市场广度</h2>
                <span className="unit">家</span>
                <div className="chartlegend">
                  <Dot color={colors.up} />
                  上涨
                  <Dot color={colors.down} />
                  下跌
                  <Dot color={colors.flat} />
                  平盘
                </div>
              </div>
              {history.data ? (
                <>
                  <div className="bars">
                    <Chart kind="breadth" rows={history.data.items.slice(-period)} />
                  </div>
                  <div className="note">
                    <Info size={13} />
                    {history.data.items.slice(-period)[0]?.up == null
                      ? "首日缺少前收盘价，未计入涨跌统计。"
                      : "按上一条有效未复权收盘价比较。"}
                  </div>
                </>
              ) : (
                <Wait error={history.error} />
              )}
            </section>
            <section className="panel quality">
              <div className="row panelhead">
                <Database />
                <h2>数据质量</h2>
                <Quality status={s?.quality_status} />
              </div>
              {s && cov ? (
                <>
                  <div className="row qualityline">
                    候选覆盖率{" "}
                    <span title={cov.trading_date}>
                      {num(cov.valid_count, 0)} / {num(cov.candidate_count, 0)}
                    </span>
                    <b>{pct(cov.coverage)}</b>
                  </div>
                  <div className="track">
                    <i style={{ width: pct(cov.coverage) }} />
                  </div>
                  <dl>
                    {[
                      ["行情记录", num(s.row_count, 0) + " 条"],
                      ["唯一股票", num(s.ticker_count, 0) + " 只"],
                      ["数据区间", s.start_date + " 至 " + s.end_date],
                      ["数据来源", s.source.join("、") + " · DuckDB"],
                      [
                        "复权方式",
                        s.adjusted.join() === "none" ? "未复权 (none)" : s.adjusted.join(),
                      ],
                    ].map(([key, val]) => (
                      <div key={key}>
                        <dt>{key}</dt>
                        <dd>{val}</dd>
                      </div>
                    ))}
                  </dl>
                  <div className="note caution">
                    <Info size={13} />
                    候选数为历史参考，样本不代表完整市场。
                  </div>
                </>
              ) : (
                <Wait error={sum.error || coverage.error} />
              )}
            </section>
          </div>
          <footer>
            <div>
              <Clock3 size={13} />
              指数就绪 {clock(idx.data?.data_timestamp)} ·{" "}
              {idx.data?.trading_date || "交易日未核实"}
            </div>
            <div>
              历史样本 {r?.trading_date || "—"} · 有效 {num(r?.valid_count, 0)} 只
            </div>
            <div>指数获取 {clock(idx.data?.fetched_at)}</div>
            <div>广度获取 {clock(history.data?.fetched_at)}</div>
            <div>页面刷新 {clock(pageTime || null)}</div>
          </footer>
        </>
      )}
    </>
  );
}
