from typing import Annotated

import duckdb
from fastapi import APIRouter, HTTPException, Query, Request

from app.services.analytics.analytics_utils import HistoryQuery, HistoryResult, MAQuery, StockCode, query
from app.services.analytics.indicator_service import IndicatorService
from app.services.analytics.market_breadth_service import MarketBreadthService
from app.services.analytics.market_coverage_service import MarketCoverageService
from app.services.analytics.market_turnover_service import MarketTurnoverService
from app.services.analytics.stock_history_service import StockHistoryService
from app.services.data_warehouse.duckdb_manager import DEFAULT_DB
from app.services.market.data_timestamp_service import from_ms, now

router = APIRouter(prefix="/api/v1", tags=["local analytics"])
Filters = Annotated[HistoryQuery, Query()]


@router.get("/market/history/summary")
def summary(request: Request):
    path = getattr(request.app.state, "analytics_db", DEFAULT_DB)
    try:
        with duckdb.connect(str(path), read_only=True) as db:
            rows, stocks, first, last, sources, adjustments = db.execute("""
                SELECT count(*), count(DISTINCT thscode), min(date_ms), max(date_ms),
                       list(DISTINCT source), list(DISTINCT adjusted)
                FROM stock_daily_k
            """).fetchone()
    except duckdb.Error:
        raise HTTPException(503, "本地历史行情库不可用") from None
    if not rows:
        raise HTTPException(404, "历史行情库为空")
    return dict(row_count=rows, ticker_count=stocks, source=sources, adjusted=adjustments,
                start_date=from_ms(first).date(), end_date=from_ms(last).date(),
                fetched_at=now(), quality_status="partial")


def fetch(request, service, params, code=None):
    path = getattr(request.app.state, "analytics_db", DEFAULT_DB)
    try:
        result = query(path, service, params, code)
    except duckdb.Error:
        raise HTTPException(503, "本地历史行情库不可用") from None
    if result is None:
        raise HTTPException(404, "未找到符合条件的历史行情或页码超出范围")
    return result


@router.get("/stocks/{thscode}/daily-k")
def history(request: Request, thscode: StockCode, params: Filters) -> HistoryResult:
    return fetch(request, StockHistoryService, params, thscode)


@router.get("/market/history/breadth")
def breadth(request: Request, params: Filters) -> HistoryResult:
    return fetch(request, MarketBreadthService, params)


@router.get("/market/history/turnover")
def turnover(request: Request, params: Filters) -> HistoryResult:
    return fetch(request, MarketTurnoverService, params)


@router.get("/market/history/coverage")
def coverage(request: Request, params: Filters) -> HistoryResult:
    return fetch(request, MarketCoverageService, params)


@router.get("/indicators/ma")
def ma(request: Request, params: Annotated[MAQuery, Query()]) -> HistoryResult:
    return fetch(request, IndicatorService, params, params.thscode)
