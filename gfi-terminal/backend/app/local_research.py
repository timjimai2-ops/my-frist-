"""Offline ASGI entrypoint. Lifespan is mandatory, including for test clients."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import analytics, health, stocks, market
from app.core.config import Settings
from app.services.data_warehouse.research import serving
from app.services.analytics.long_history import ResearchCache
from app.services.financial_api.client import FinancialAPIClient
from app.services.market.market_overview_service import MarketService


@asynccontextmanager
async def lifespan(app):
    with serving() as path:
        app.state.analytics_db = path
        app.state.research_cache = ResearchCache(path.stem)
        try:
            yield
        finally:
            del app.state.analytics_db
            del app.state.research_cache


app = FastAPI(title="GFI China A-Share Intelligence", lifespan=lifespan)
app.state.settings = Settings.model_construct()
app.state.market = MarketService(FinancialAPIClient(app.state.settings))
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
                   allow_methods=["GET"])


@app.middleware("http")
async def readonly(request, call_next):
    if not hasattr(app.state, "analytics_db"):
        return Response("No verified selection", status_code=503)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        return Response(status_code=405)
    return await call_next(request)


app.include_router(health.router, prefix="/api/v1")
app.include_router(analytics.router)
app.include_router(stocks.router)
app.include_router(market.router)
