import logging
from datetime import date, datetime, timedelta, timezone

import httpx

from app.core.config import Settings
from app.services.financial_api.exceptions import FinancialAPIError

logger = logging.getLogger("gfi.financial_api")


class FinancialAPIClient:
    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None):
        self._key = settings.financial_api_key
        self._transport = transport
        self.last_status: int | None = None

    def redact(self, text: str) -> str:
        key = self._key.get_secret_value().strip()
        return text.replace(key, "[REDACTED]") if key else text

    async def stock_snapshot(self, thscode: str) -> dict:
        if not thscode.strip():
            raise ValueError("A stock code is required")
        return await self._get("/api/a-share/prices/snapshot", {"thscodes": thscode})

    async def index_snapshot(self, codes: list[str]) -> dict:
        return await self._get("/api/a-share-index/prices/snapshot", {"thscodes": ",".join(codes)})

    async def stock_list(self, offset: int) -> dict:
        return await self._get("/api/meta/tickers/list", {
            "asset_type": "a-share", "offset": str(offset), "limit": "10000"
        })

    async def search_stocks(self, keyword: str) -> dict:
        return await self._get("/api/meta/tickers/search", {
            "asset_type": "a-share", "q": keyword, "limit": "10"
        })

    async def snapshot_page(self, offset: int) -> dict:
        return await self._get("/api/a-share/prices/snapshot", {
            "offset": str(offset), "limit": "100"
        })

    async def limit_pool(self, side: str, day: date, page: int) -> dict:
        if side not in ("up", "down"):
            raise ValueError("Invalid pool")
        midnight = datetime.combine(day, datetime.min.time(), timezone(timedelta(hours=8)))
        return await self._get(f"/api/a-share/special-data/limit-{side}-pool", {
            "date_ms": str(int(midnight.timestamp() * 1000)), "page": str(page), "size": "200"
        })

    async def trading_days(self, start: date | None = None, end: date | None = None) -> dict:
        params = {}
        if start is not None or end is not None:
            if start is None or end is None or start > end:
                raise ValueError("Supply both dates in chronological order or neither")
            params = {"start_date": start.strftime("%Y%m%d"), "end_date": end.strftime("%Y%m%d")}
        return await self._get("/api/a-share/calendar/trading-days", params)

    async def _get(self, path: str, params: dict[str, str]) -> dict:
        self.last_status = None
        if not path.startswith("/api/"):
            raise ValueError("Expected a relative Financial API path")
        key = self._key.get_secret_value().strip()
        if not key or not key.isascii() or not key.isprintable():
            raise FinancialAPIError("configuration")

        try:
            async with httpx.AsyncClient(
                base_url="https://fuyao.aicubes.cn",
                timeout=httpx.Timeout(10, connect=5),
                transport=self._transport,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = await client.get(path, params=params, headers={"X-api-key": key})
                self.last_status = response.status_code
        except httpx.RequestError:
            logger.warning("Transport failure on %s", path)
            raise FinancialAPIError("transport") from None

        # Keep the upstream envelope, never the request object with its auth header.
        try:
            payload = response.json()
        except ValueError:
            payload = None
        code = payload.get("code") if isinstance(payload, dict) else None
        if type(code) is not int:
            code = None

        if not response.is_success:
            kind = "http"
        elif code is None:
            kind = "protocol"
        elif code != 0:
            kind = "business"
        else:
            return payload

        logger.warning("%s failure on %s HTTP=%d code=%s", kind, path, response.status_code, code)
        body = self.redact(response.text)
        raise FinancialAPIError(kind, status=response.status_code, code=code, body=body)
