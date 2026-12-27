import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.analytics import router as analytics_router
from app.api.routes.health import router
from app.api.routes.market import router as market_router
from app.api.routes.stocks import router as stocks_router
from app.services.financial_api.client import FinancialAPIClient
from app.services.market.market_overview_service import MarketService
from app.core.config import Settings
from app.core.logging import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    configure_logging()
    app = FastAPI(title="GFI China A-Share Intelligence", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_methods=["GET"],
    )
    app.state.settings = settings or Settings()
    if not app.state.settings.configured:
        logging.getLogger("gfi").warning(
            "GFI_FINANCIAL_API_KEY is missing. Financial API requests are disabled."
        )
    app.include_router(router, prefix="/api/v1")
    app.state.market = MarketService(FinancialAPIClient(app.state.settings))
    app.include_router(market_router)
    app.include_router(analytics_router)
    app.include_router(stocks_router)
    return app


app = create_app()
