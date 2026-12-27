from typing import Literal

import duckdb
from fastapi import APIRouter, HTTPException, Query, Request

from app.services.analytics.analytics_utils import StockCode
from app.services.data_warehouse.duckdb_manager import DEFAULT_DB
from app.services.market.stock_search_service import lookup

router = APIRouter(prefix="/api/v1/stocks", tags=["local securities"])


def read_catalog(request, **params):
    try:
        result = lookup(getattr(request.app.state, "analytics_db", DEFAULT_DB), **params)
    except duckdb.Error:
        raise HTTPException(503, "本地证券资料库不可用") from None
    if result is None:
        raise HTTPException(503, "证券资料尚未同步")
    return result


@router.get("/search")
def search(request: Request, keyword: str = Query(min_length=1, max_length=64),
           exchange: Literal["SH", "SZ", "BJ"] | None = None,
           page: int = Query(1, ge=1, le=100000), page_size: int = Query(10, ge=1, le=50)):
    if not keyword.strip() or not keyword.isprintable():
        raise HTTPException(422, "请输入股票名称或代码")
    return read_catalog(request, keyword=keyword.strip(), exchange=exchange, page=page, page_size=page_size)


@router.get("/{thscode}/profile")
def profile(request: Request, thscode: StockCode):
    result = read_catalog(request, code=thscode, page_size=1)
    if not result["items"]:
        raise HTTPException(404, "未找到证券资料")
    return result
