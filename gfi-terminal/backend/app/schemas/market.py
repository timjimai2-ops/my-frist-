from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

SOURCE = "同花顺 Financial-API"


class MarketTime(BaseModel):
    fetched_at: datetime | None = None
    trade_time: datetime | None = None
    market_status: str = "unknown"
    data_frequency: str = "snapshot"


class MarketResult(MarketTime):
    status: Literal["complete", "partial", "unavailable"]
    kind: Literal["direct", "calculated", "mixed"]
    source: str = SOURCE
    data_timestamp: int | None = None
    trading_date: date | None = None
    issues: list[str] = Field(default_factory=list)
    data: dict[str, Any] = Field(default_factory=dict)


class IndexQuote(MarketTime):
    index_code: str
    index_name: str
    latest_price: float
    previous_close: float | None
    change: float | None
    change_percent: float | None
    turnover: float | None
    data_timestamp: int | None
    trading_date: date | None = None
    source: str = SOURCE


class Stock(BaseModel):
    code: str
    name: str
    exchange: str
    board: str | None = None
    listing_status: str | None = None
    updated_at: int | None = None
