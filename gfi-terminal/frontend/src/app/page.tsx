"use client";
import { RangePicker } from "@/components/RangePicker";
import { useState } from "react";
import {
  ArrowDownRight,
  ArrowUpRight,
  Minus,
  Activity,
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
  type Trend,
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
          <span title={"较上交易日，" + (r as Trend).amount_comparable + " 只共同样本"}>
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
  const [span, range] = useState("span=3m");
  const sum = useData<Summary>("market/history/summary", rev);
  const s = sum.data;
  const idx = useData<Indices>(s?.mode === "production" ? "market/indices" : "", rev);
  const history = useData<HistoryData<Trend>>("market/history/trends?" + span, rev, true);
  const rows = history.data?.items;
  const r = rows?.at(-1);
  return (
    <>
      <div className="title">
        <h1>市场总览</h1>
        <Quality status={s?.quality_status} />
        <div className="actions">
          <Refresh onClick={() => refresh(rev + 1)} />
        </div>
      </div>
      {s?.mode === "production" && <IndexCards value={idx.data} error={idx.error} />}
      <section className="panel chartToolbar overviewRange">
        <RangePicker query={span} change={range} />
        <time>
          {history.data &&
            history.data.start_date +
              " 至 " +
              history.data.end_date +
              " · " +
              history.data.total +
              " 日"}
        </time>
      </section>
      {!rows || !r ? (
        <section className="panel pending">
          <Wait error={history.error} />
        </section>
      ) : (
        <>
          <div className="dashboard upper">
            <section className="panel distributionCard">
              <div className="row panelhead">
                <ChartPie />
                <h2>市场广度</h2>
                <time>{r.trading_date}</time>
              </div>
              {r.comparable_count ? <Distribution r={r} /> : <Wait error="缺少可比较的前收盘价" />}
              <div className="note">
                相邻可比 {num(r.adjacent_count, 0)}　跨缺日 {num(r.gap_comparisons, 0)}　缺前收{" "}
                {num(r.missing_previous, 0)}
              </div>
            </section>
            <section className="panel amount">
              <Amount rows={rows} />
            </section>
          </div>
          <div className="dashboard historyGrid">
            <section className="panel">
              <div className="row panelhead">
                <ChartNoAxesColumn />
                <h2>历史市场广度</h2>
                <div className="chartlegend">
                  <Dot color={colors.up} />
                  上涨
                  <Dot color={colors.flat} />
                  平盘
                  <Dot color={colors.down} />
                  下跌
                </div>
              </div>
              <div className="seriesBox">
                <Chart kind="breadth" rows={rows} />
              </div>
              <div className="note">
                按上一条有效收盘价比较，含跨缺日样本。未复权涨跌不代表投资收益。
              </div>
            </section>
            <section className="panel">
              <div className="row panelhead">
                <ChartSpline />
                <h2>分市场成交额</h2>
                <div className="chartlegend">
                  <Dot color={colors.accent} />
                  沪市
                  <Dot color={colors.ma5} />
                  深市
                  <Dot color={colors.ma10} />
                  北交所
                </div>
              </div>
              <div className="seriesBox">
                <Chart kind="exchanges" rows={rows} />
              </div>
              <div className="note">单位 · 亿元　仅统计已采集样本，缺少记录时留空。</div>
            </section>
            <section className="panel">
              <div className="row panelhead">
                <Activity />
                <h2>有效行情覆盖</h2>
                <time>{num(r.valid_count, 0)} 只</time>
              </div>
              <div className="seriesBox">
                <Chart kind="coverage" rows={rows} />
              </div>
              <div className="note">按当日有效记录计数，历史上市证券总数未知。</div>
            </section>
            <section className="panel quality">
              <div className="row panelhead">
                <Database />
                <h2>数据质量</h2>
                <Quality status={s?.quality_status} />
              </div>
              {s ? (
                <>
                  <dl className="warehouse">
                    <dt>运行模式</dt>
                    <dd>{s.mode === "local_research" ? "个人研究" : "生产"} · 只读</dd>
                    <dt>数据范围</dt>
                    <dd>
                      {s.start_date} 至 {s.end_date}
                    </dd>
                    <dt>历史日 K</dt>
                    <dd>
                      {num(s.row_count, 0)} 条 · {num(s.ticker_count, 0)} 只
                    </dd>
                    <dt>数据来源</dt>
                    <dd>
                      {s.source.join("、")} ·{" "}
                      {s.adjusted.join(",") === "none" ? "未复权" : s.adjusted.join(",")}
                    </dd>
                    <dt>快照 ID</dt>
                    <dd>
                      <code>{s.snapshot_id ?? "基础库"}</code>
                    </dd>
                    <dt>校验状态</dt>
                    <dd>
                      {s.validation_status} · 官方校验 {s.official_checksum_status}
                    </dd>
                    <dt>最近入库</dt>
                    <dd>
                      {s.imported_at
                        ? new Date(s.imported_at).toLocaleString("sv-SE", {
                            timeZone: "Asia/Shanghai",
                          })
                        : "未知"}
                    </dd>
                  </dl>
                  <div className="note caution">
                    <Info size={14} />
                    历史退市证券覆盖未核实，存在幸存者偏差。
                  </div>
                </>
              ) : (
                <Wait error={sum.error} />
              )}
            </section>
          </div>
        </>
      )}
      <footer>
        <div>历史样本 · 本地 DuckDB</div>
        <div>页面刷新 {clock(history.received)}</div>
      </footer>
    </>
  );
}
