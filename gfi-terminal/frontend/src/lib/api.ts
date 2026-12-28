"use client";
import { useEffect, useState } from "react";

type Status = "complete" | "partial" | "unavailable";
export type Summary = {
  mode: string;
  snapshot_id: string | null;
  validation_status: string;
  imported_at: number | null;
  official_checksum_status: string;
  source: string[];
  fetched_at: string;
  quality_status: Status;
  row_count: number;
  ticker_count: number;
  start_date: string;
  end_date: string;
  adjusted: string[];
};
export type HistoryData<T> = Omit<Summary, "row_count" | "ticker_count" | "adjusted"> & {
  items: T[];
  kind: "direct" | "calculated";
  batch_ids: string[];
  total: number;
  warnings: string[];
};
export type Quote = {
  index_code: string;
  index_name: string;
  latest_price: number;
  change: number | null;
  change_percent: number | null;
  data_timestamp: number | null;
  fetched_at: string | null;
  trading_date: string | null;
};
export type Indices = {
  trading_date: string | null;
  status: Status;
  source: string;
  data_timestamp: number | null;
  fetched_at: string | null;
  data: { indices?: Quote[] };
};
export type Breadth = {
  adjacent_count: number;
  gap_comparisons: number;
  missing_previous: number;
  trading_date: string;
  valid_count: number;
  comparable_count: number;
  up: number | null;
  down: number | null;
  flat: number | null;
  up_ratio: number | null;
  down_ratio: number | null;
  up_down_ratio: number | null;
};
export type Turnover = {
  trading_date: string;
  sample_total: number | null;
  SH: number | null;
  SZ: number | null;
  BJ: number | null;
  change_percent: number | null;
  comparable_count: number;
  valid_count: number;
};
export type Coverage = {
  trading_date: string;
  valid_count: number;
  candidate_count: number;
  coverage: number | null;
};
export type Bar = {
  trading_date: string;
  thscode: string;
  open_price: number;
  high_price: number;
  low_price: number;
  close_price: number;
  volume: number;
  turnover: number;
  adjusted: string;
};
export const windows = [5, 10, 20, 60, 120, 250] as const;
export type WindowSize = (typeof windows)[number];
export type Candle = Bar &
  Record<`ma${WindowSize}`, number | null> & {
    first_date: string;
    incomplete: boolean;
    sessions: number;
    interval: string;
  };
export type Trend = Breadth & Turnover & { amount_comparable: number };
export type MA = {
  trading_date: string;
  ma5: number | null;
  ma10: number | null;
  adjusted: string;
};

const base = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const pending = new Map<string, Promise<unknown>>();
export function read<T>(path: string): Promise<T> {
  const current = pending.get(path);
  if (current) return current as Promise<T>;
  const job = fetch(base + "/api/v1/" + path, {
    signal: AbortSignal.timeout(15000),
    cache: "no-store",
    credentials: "omit",
  })
    .catch((e) => {
      throw new Error(
        e.name === "TimeoutError"
          ? "请求超时，请稍后重试"
          : "无法连接本地行情服务，请检查 FastAPI 是否已启动",
      );
    })
    .then(async (res) => {
      if (!res.ok)
        throw new Error(
          res.status === 404 && path.endsWith("/profile")
            ? "暂无该证券基础资料"
            : res.status === 404
              ? "暂无符合条件的行情记录"
              : res.status === 422
                ? "请检查股票代码及查询参数"
                : "行情服务不可用（HTTP " + res.status + "）",
        );
      const result = await res.json().catch(() => null);
      if (result?.status === "unavailable" && Array.isArray(result.issues)) {
        const reason = result.issues.join(" ");
        if (/http=429\b/.test(reason)) throw new Error("数据源调用受限，请稍后重试");
        if (/http=40[13]\b/.test(reason)) throw new Error("数据源鉴权未通过或权限不足");
      }
      if (
        !result ||
        typeof result !== "object" ||
        result.status === "unavailable" ||
        result.quality_status === "unavailable" ||
        (result.code != null && result.code !== 0)
      )
        throw new Error("数据源暂不可用，请稍后刷新");
      if (path.startsWith("stocks/search?")) {
        if (!Array.isArray(result.items)) throw new Error("证券搜索响应异常");
      } else if (path === "market/indices") {
        if (!Array.isArray(result.data?.indices) || !result.data.indices.length)
          throw new Error("暂无指数快照");
      } else if (path === "market/history/summary") {
        if (!result.row_count || !Array.isArray(result.source) || !Array.isArray(result.adjusted))
          throw new Error("历史行情概况不可用");
      } else if (!Array.isArray(result.items) || !result.items.length)
        throw new Error("暂无符合条件的行情记录");
      return result as T;
    })
    .finally(() => pending.delete(path));
  pending.set(path, job);
  return job;
}
async function pages<T>(path: string) {
  const url = path + "&page_size=1000&page=";
  const first = await read<HistoryData<unknown>>(url + "1");
  const items = [...first.items];
  for (let page = 2; page <= Math.ceil(first.total / 1000); page++) {
    const next = await read<HistoryData<unknown>>(url + page);
    if (next.total !== first.total) throw new Error("数据范围已变化，请刷新");
    items.push(...next.items);
  }
  if (items.length !== first.total) throw new Error("历史数据分页不完整，请刷新");
  return { ...first, items } as T;
}

export function useData<T>(path: string, revision = 0, allPages = false) {
  const id = revision + ":" + path;
  const [state, update] = useState<{ id: string; data?: T; error?: string; received?: number }>({
    id: "",
  });
  useEffect(() => {
    let active = true;
    if (!path) return;
    (allPages ? pages<T>(path) : read<T>(path)).then(
      (data) => {
        if (active) update({ id, data, received: Date.now() });
      },
      (e) => {
        if (active) update({ id, error: e.message });
      },
    );
    return () => {
      active = false;
    };
  }, [id, path, allPages]);
  return state.id === id ? state : { id };
}

export type Security = {
  thscode: string;
  ticker: string;
  name: string;
  exchange: "SH" | "SZ" | "BJ";
  asset_type: string;
  currency: string;
  list_date: string | null;
  end_date: string | null;
  last_trade_date: string | null;
  last_delivery_date: string | null;
  source: string;
  updated_at: string;
  fetched_at: string;
  source_timestamp_ms: number;
  data_quality: Status;
  missing_fields: string[];
  listing_status: "unknown";
  suspension_status: "unknown";
  delisting_status: "unknown";
};
export type Catalog = {
  items: Security[];
  total: number;
  page: number;
  page_size: number;
  data_source: string;
  fetched_at: string;
  completeness_status: Status;
  data_quality: Status;
  missing_fields: string[];
};
