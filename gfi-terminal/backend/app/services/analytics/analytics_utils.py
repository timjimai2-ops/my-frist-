from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Any, Literal

import duckdb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from ..market.data_timestamp_service import SH, from_ms, now

# Historical code-list snapshot, not an effective-dated listing count.
CANDIDATES = 5589
StockCode = Annotated[str, StringConstraints(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$")]


class HistoryQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_date: date | None = None
    end_date: date | None = None
    recent: int | None = Field(None, ge=1, le=10000)
    page: int = Field(1, ge=1, le=1000000)
    page_size: int = Field(100, ge=1, le=1000)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def iso_date(cls, value):
        if isinstance(value, str) and date.fromisoformat(value).isoformat() != value:
            raise ValueError("Expected YYYY-MM-DD")
        return value

    @model_validator(mode="after")
    def check_dates(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must not exceed end_date")
        return self


class MAQuery(HistoryQuery):
    thscode: StockCode


class HistoryResult(BaseModel):
    source: list[str]
    batch_ids: list[str]
    kind: Literal["direct", "calculated"]
    quality_status: Literal["partial"] = "partial"
    fetched_at: datetime
    start_date: date
    end_date: date
    total: int
    page: int
    page_size: int
    warnings: list[str]
    items: list[dict[str, Any]]


VALID = """
    regexp_full_match(thscode, '[0-9]{6}[.](SH|SZ|BJ)')
    AND date_ms > 0 AND date_ms % 86400000 = 57600000
    AND currency='CNY' AND adjusted='none' AND "interval"='1d'
    AND isfinite(close_price) AND isfinite(open_price)
    AND isfinite(low_price) AND isfinite(high_price)
    AND low_price > 0 AND low_price <= least(open_price,close_price)
    AND high_price >= greatest(open_price,close_price)
    AND isfinite(volume) AND volume > 0 AND isfinite(turnover) AND turnover > 0
"""


def midnight(day):
    epoch = datetime(1970, 1, 1, 8, tzinfo=SH)
    return int((datetime.combine(day, time.min, SH) - epoch).total_seconds()*1000)


def query(path, service, params, code=None):
    """Only internal SQL templates are interpolated. All caller values are bound."""
    start = midnight(params.start_date) if params.start_date else 0
    end = midnight(params.end_date) if params.end_date else 2**63-1
    values = dict(start_ms=start, end_ms=end, recent=params.recent,
                  size=params.page_size, skip=(params.page-1)*params.page_size)
    filters = ["date_ms <= $end_ms"]
    warmup = ""
    if code:
        values["code"] = code
        filters.append("thscode = $code")
    if service.lookback == "ma" and start:
        # Nine valid observations suffice even across gaps in the stock's history.
        filters.append("date_ms >= $start_ms")
        warmup = f"""UNION ALL (SELECT *, true AS valid FROM stock_daily_k
                     WHERE thscode = $code AND date_ms < $start_ms AND ({VALID})
                     ORDER BY date_ms DESC LIMIT 9)"""
    elif service.lookback == "previous_day" and start:
        filters.append("""date_ms >= coalesce(
            (SELECT max(date_ms) FROM stock_daily_k WHERE date_ms < $start_ms), $start_ms)""")
    elif service.lookback == "none":
        filters.append("date_ms >= $start_ms")

    sql = f"""
        WITH base AS (
            SELECT *, ({VALID}) AS valid FROM stock_daily_k
            WHERE {" AND ".join(filters)}
            {warmup}
        ), analysis AS ({service.sql}),
        selected AS (
            SELECT * FROM analysis WHERE date_ms >= $start_ms
            ORDER BY date_ms DESC LIMIT $recent
        ), origin AS (
            SELECT list(DISTINCT source ORDER BY source) AS sources,
                   list(DISTINCT batch_id ORDER BY batch_id) AS batches FROM base
        )
        SELECT selected.*, count(*) OVER () AS total_rows, min(date_ms) OVER () AS first_ms,
               max(date_ms) OVER () AS last_ms, sources, batches
        FROM selected CROSS JOIN origin ORDER BY date_ms LIMIT $size OFFSET $skip
    """
    with duckdb.connect(str(path), read_only=True) as db:
        cursor = db.execute(sql, values)
        names = [d[0] for d in cursor.description]
        records = cursor.fetchall()
    if not records:
        return None
    total, first, last, sources, batches = records[0][-5:]
    items = []
    for row in records:
        item = {name: float(value) if isinstance(value, Decimal) else value
                for name, value in zip(names[:-5], row[:-5])}
        item["trading_date"] = from_ms(item.pop("date_ms")).date().isoformat()
        if "previous_ms" in item:
            previous = item.pop("previous_ms")
            item["previous_date"] = from_ms(previous).date().isoformat() if previous else None
        items.append(item)
    return HistoryResult(
        source=sources, batch_ids=batches, kind=service.kind, fetched_at=now(),
        start_date=from_ms(first).date(), end_date=from_ms(last).date(),
        total=total, page=params.page, page_size=params.page_size,
        warnings=["样本覆盖不完整，证券资格及停牌状态未核验。", service.warning],
        items=items,
    )
