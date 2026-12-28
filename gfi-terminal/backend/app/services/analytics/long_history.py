"""Read-only series. Cache only daily aggregates of a pinned research snapshot."""
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from threading import Lock
from typing import Literal

import duckdb
from pydantic import model_validator

from .analytics_utils import HistoryQuery, HistoryResult, VALID, midnight
from .indicator_service import averages
from .market_breadth_service import MarketBreadthService
from .market_turnover_service import MarketTurnoverService
from ..market.data_timestamp_service import now, from_ms


class Range(HistoryQuery):
    span: Literal["1m", "3m", "6m", "1y", "3y", "5y", "10y", "all"] = "all"

    @model_validator(mode="after")
    def check_span(self):
        if self.span != "all" and (self.start_date or self.end_date or self.recent):
            raise ValueError("Choose one range")
        return self


class CandleQuery(Range):
    interval: Literal["1d", "1w", "1mo"] = "1d"


def page(rows, params, origin, warning):
    if not rows:
        return None
    last = rows[-1]["trading_date"]
    if params.span != "all":
        months = int(params.span[:-1]) * (12 if params.span.endswith("y") else 1)
        year, month = divmod(last.year * 12 + last.month - 1 - months, 12)
        anchor = date(year, month+1, min(last.day, monthrange(year, month+1)[1]))
        rows = [row for row in rows if row["trading_date"] > anchor]
    else:
        rows = [row for row in rows if (params.start_date or date.min) <= row["trading_date"]
                <= (params.end_date or date.max)]
    if params.recent:
        rows = rows[-params.recent:]
    offset = (params.page - 1) * params.page_size
    if offset >= len(rows):
        return None
    return HistoryResult(source=origin[0], batch_ids=origin[1], fetched_at=now(), kind="calculated",
                         start_date=rows[0]["trading_date"], end_date=rows[-1]["trading_date"],
                         total=len(rows), page=params.page, page_size=params.page_size,
                         warnings=[warning], items=rows[offset:offset+params.page_size])


def candles(path, code, params):
    unit = {"1d": "day", "1w": "week", "1mo": "month"}[params.interval]
    end = midnight(params.end_date) if params.end_date else 2**63 - 1
    with duckdb.connect(str(path), read_only=True) as db:
        cursor = db.execute(f"""
            WITH daily AS (
                SELECT *, epoch_ms(date_ms+28800000)::DATE AS d FROM stock_daily_k
                WHERE thscode=? AND date_ms<=? AND ({VALID})
            ), bars AS (
                SELECT thscode, date_trunc('{unit}',d)::DATE AS bucket,
                       min(d) AS first_date, max(d) AS trading_date, max(date_ms) AS date_ms,
                       count(*) AS sessions, arg_min(open_price,date_ms) AS open_price,
                       max(high_price) AS high_price, min(low_price) AS low_price,
                       arg_max(close_price,date_ms) AS close_price,
                       fsum(volume) AS volume, fsum(turnover) AS turnover
                FROM daily GROUP BY thscode,bucket
            )
            SELECT *, {averages()} FROM bars ORDER BY date_ms
        """, [code, end])
        names = [c[0] for c in cursor.description]
        rows = [dict(zip(names, values)) for values in cursor.fetchall()]
        origin = db.execute("SELECT list(distinct source),list(distinct batch_id) FROM stock_daily_k "
                            "WHERE thscode=? AND date_ms<=?", [code, end]).fetchone()
    for row in rows:
        first = row.pop("bucket")
        row.pop("date_ms")
        last = first
        if unit == "week":
            last += timedelta(days=4)
        if unit == "month":
            last = first.replace(day=monthrange(first.year, first.month)[1])
            last -= timedelta(days=max(0, last.weekday()-4))
        first += timedelta(days=7-first.weekday() if first.weekday() > 4 else 0)
        row.update(interval=params.interval, adjusted="none", currency="CNY",
                   incomplete=unit != "day" and (row["first_date"] > first or row["trading_date"] < last))
    return page(rows, params, origin, "未复权，除权除息影响均线。周月边界按工作日保守标记，节假日未独立核实。")


def market_series(path):
    with duckdb.connect(str(path), read_only=True) as db:
        db.execute("SET threads=2; SET memory_limit='2GiB'")
        origin = db.sql("SELECT list(distinct source),list(distinct batch_id) FROM stock_daily_k").fetchone()
        rows = {}
        for service in (MarketBreadthService, MarketTurnoverService):
            cursor = db.execute(f"WITH base AS (SELECT *, ({VALID}) AS valid FROM stock_daily_k) "
                                f"SELECT * FROM ({service.sql}) ORDER BY date_ms")
            names = [c[0] for c in cursor.description]
            for values in cursor.fetchall():
                row = {k: float(v) if isinstance(v, Decimal) else v for k,v in zip(names, values)}
                ms = row.pop("date_ms")
                if service is MarketBreadthService:
                    row["adjacent_count"] = row["comparable_count"] - row["gap_comparisons"]
                    row["trading_date"] = from_ms(ms).date()
                    rows[ms] = row
                else:
                    for k in ("SH", "SZ", "BJ", "sample_total", "change_percent"):
                        rows[ms][k] = row[k]
                    rows[ms]["amount_comparable"] = row["comparable_count"]
    return list(rows.values()), origin


class ResearchCache:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.lock = Lock()
        self.values = {}

    def read(self, name, compute):
        with self.lock:
            if name not in self.values:
                self.values[name] = compute()
            return self.values[name]


def trends(path, params, cache=None):
    rows, origin = cache.read("market", lambda: market_series(path)) if cache else market_series(path)
    return page(rows, params, origin, "按上一条有效收盘价比较，含跨缺日。候选数不代表历史上市数，存在幸存者偏差。")
