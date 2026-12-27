import asyncio
from datetime import datetime, timedelta, timezone
from time import monotonic

from app.schemas.market import MarketResult
from app.services.financial_api.exceptions import FinancialAPIError
from .breadth_service import breadth, limits
from .index_service import NAMES, indices
from .snapshot_service import UpstreamFailure, collect
from .stock_universe_service import universe
from .turnover_service import turnover


class MarketService:
    """One instance per app. Reuse a bounded sample across local HTTP requests."""

    def __init__(self, client, *, page_budget=1):
        if not 1 <= page_budget <= 100:
            raise ValueError("Invalid snapshot page budget")
        self.page_budget = page_budget
        self.client = client
        self.lock = asyncio.Lock()
        self.cache = {}
        self.blocked = None
        self.next_call = 0

    async def _fetch(self, method, *args):
        for attempt in range(2):
            if self.blocked and monotonic() < self.blocked[0]:
                raise UpstreamFailure(self.blocked[1])
            await asyncio.sleep(max(0, self.next_call - monotonic()))
            self.next_call = monotonic() + 1
            try:
                result = await method(*args)
            except FinancialAPIError as exc:
                reason = f"{exc.kind}:http={exc.status}:code={exc.code}"
                if exc.status == 429 and any(
                    term in (exc.body or "").lower() for term in ("日限", "每日", "daily", "日额度")
                ):
                    self.blocked = (monotonic() + 86400, reason)
                elif exc.status in (401, 403, 429) or exc.code == 2001:
                    self.blocked = (monotonic() + 60, reason)
                elif not attempt and (exc.kind == "transport" or exc.status in (502, 503, 504)):
                    await asyncio.sleep(1)
                    continue
                raise UpstreamFailure(reason) from None
            data = result.get("data")
            if (not isinstance(data, dict) or not isinstance(data.get("item"), list)
                    or not all(isinstance(row, dict) for row in data["item"])
                    or type(data.get("timestamp")) is not int or data["timestamp"] <= 0):
                raise UpstreamFailure("invalid_response")
            return data

    async def _load(self, name):
        if name == "indices":
            return indices(await self._fetch(self.client.index_snapshot, list(NAMES)))
        if name == "limit-up-down":
            today = datetime.now(timezone(timedelta(hours=8))).date()
            start = today - timedelta(days=13)
            calendar = await self._fetch(self.client.trading_days, start, today)
            days = [datetime.strptime(row["date"], "%Y%m%d").date() for row in calendar["item"]]
            if not days or not all(start <= day <= today for day in days):
                raise UpstreamFailure("invalid_calendar")

            async def pool(side, day, page):
                return await self._fetch(self.client.limit_pool, side, day, page)

            return await limits(pool, max(days))

        if "universe" not in self.cache or self.cache["universe"][0] <= monotonic():
            catalog = await self._fetch(self.client.stock_list, 0)
            stocks, issues = universe(catalog["item"], catalog["timestamp"])
            if not stocks:
                raise UpstreamFailure("empty_universe")
            if len(catalog["item"]) >= 10000:
                issues.append("catalog_truncated")
            self.cache["universe"] = (monotonic() + 3600, (stocks, issues))
        stocks, issues = self.cache["universe"][1]

        async def page(offset):
            return await self._fetch(self.client.snapshot_page, offset)

        batch = await collect(page, stocks, issues, page_budget=self.page_budget)
        for key, calculate in (("breadth", breadth), ("turnover", turnover)):
            result = calculate(batch)
            result.data["universe_timestamp"] = next(iter(stocks.values())).updated_at
            self.cache[key] = (monotonic() + 60, result)
        return self.cache[name][1]

    async def _part(self, name):
        cached = self.cache.get(name)
        if cached and cached[0] > monotonic():
            return cached[1]
        try:
            result = await self._load(name)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            reason = str(exc) if isinstance(exc, UpstreamFailure) else "invalid_response"
            result = MarketResult(status="unavailable", kind="direct" if name == "indices"
                                  else "calculated", issues=[reason])
            if name in ("breadth", "turnover"):
                self.cache["breadth"] = self.cache["turnover"] = (monotonic() + 60, result)
        self.cache[name] = (monotonic() + 60, result)
        return result

    async def read(self, name):
        async with self.lock:
            if name not in ("overview", "breadth"):
                return await self._part(name)
            sample = await self._part("breadth")
            pools = await self._part("limit-up-down")
            if name == "breadth":
                return sample.model_copy(update={
                    "data": {**sample.data, "official_limits": pools},
                    "status": "partial" if sample.status != "unavailable" or
                              pools.status != "unavailable" else "unavailable",
                })
            parts = {"indices": await self._part("indices"), "breadth": sample,
                     "turnover": await self._part("turnover"), "limit_up_down": pools}
            available = [r for r in parts.values() if r.status != "unavailable"]
            return MarketResult(
                kind="mixed", status="partial" if available else "unavailable",
                data_frequency="mixed",
                fetched_at=max((r.fetched_at for r in available if r.fetched_at), default=None),
                data_timestamp=max((r.data_timestamp for r in available if r.data_timestamp),
                                   default=None),
                issues=["independent_snapshots"] if available else ["upstream_unavailable"],
                data=parts,
            )
