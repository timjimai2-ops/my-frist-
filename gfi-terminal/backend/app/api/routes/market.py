from fastapi import APIRouter, Request

from app.schemas.market import MarketResult

router = APIRouter(prefix="/api/v1/market", tags=["market"])


@router.get("/overview")
async def overview(request: Request) -> MarketResult:
    return await request.app.state.market.read("overview")


@router.get("/indices")
async def indices(request: Request) -> MarketResult:
    return await request.app.state.market.read("indices")


@router.get("/breadth")
async def breadth(request: Request) -> MarketResult:
    return await request.app.state.market.read("breadth")


@router.get("/turnover")
async def turnover(request: Request) -> MarketResult:
    return await request.app.state.market.read("turnover")


@router.get("/limit-up-down")
async def limit_up_down(request: Request) -> MarketResult:
    return await request.app.state.market.read("limit-up-down")
