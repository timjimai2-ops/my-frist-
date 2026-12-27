import unittest
from datetime import date
from unittest.mock import patch

import httpx

from app.core.config import Settings
from app.main import create_app
from app.services.financial_api.client import FinancialAPIClient
from app.services.market.index_service import NAMES, indices
from app.services.market.stock_universe_service import universe
from app.services.market.snapshot_service import UpstreamFailure, collect, select
from app.services.market.breadth_service import breadth, limits
from app.services.market.turnover_service import turnover
from app.services.market.market_overview_service import MarketService


# Explicit same-session evidence for the complete synthetic batches.
SESSION_DAY = date(2025, 1, 3)
SESSION = dict(verified=True, trading_date=SESSION_DAY, timestamp=1735887600000,
               calendar=({SESSION_DAY}, SESSION_DAY, SESSION_DAY))


class MarketTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.codes = ["600001.SH", "000001.SZ", "920001.BJ"]
        self.names = [dict(thscode=c, asset_type="a-share", exchange=c[-2:],
                           name="test", currency="CNY") for c in self.codes]
        self.stocks = universe(self.names)[0]
        self.rows = [dict(thscode=c, price_change_ratio_pct=p, volume=10,
                          last_price=10, turnover=100) for c, p in zip(self.codes, [1, -1, 0])]

    def test_index(self):
        result = indices(dict(timestamp=123, item=[dict(thscode="000001.SH", last_price=10,
                         prev_price=9, price_change=1, price_change_ratio_pct=11, turnover=20)]))
        self.assertEqual(result.status, "partial")
        row = result.data["indices"][0]
        self.assertEqual((row.index_name, row.previous_close, row.change_percent), ("上证指数", 9, 11))
        self.assertIsNone(row.trading_date)

    def test_universe(self):
        stocks, issues = universe(self.names + [self.names[0], dict(self.names[1], asset_type="fund-etf")])
        self.assertEqual(len(stocks), 3)
        self.assertTrue(issues)
        self.assertIsNone(stocks[self.codes[0]].board)

    def test_breadth(self):
        result = breadth(select(self.stocks, self.rows, **SESSION))
        self.assertEqual(result.status, "complete")
        self.assertEqual([result.data[k] for k in ("up","down","flat","up_down_ratio")], [1,1,1,1])
        self.assertAlmostEqual(result.data["up_ratio"], 1/3)

    def test_missing_suspended_and_duplicate(self):
        self.rows[0]["price_change_ratio_pct"] = None
        self.rows[1]["volume"] = 0
        sample = select(self.stocks, self.rows + [self.rows[2]])
        result = breadth(sample)
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.data["valid"], 1)
        self.assertIsNone(result.data["up_down_ratio"])
        self.assertIsNone(turnover(sample).data["total"])

    def test_turnover(self):
        batch = select(self.stocks, self.rows, **SESSION)
        result = turnover(batch, previous=250)
        self.assertEqual(result.data["total"], 300)
        self.assertEqual(result.data["SH"], 100)
        self.assertEqual(result.data["SZ"], 100)
        self.assertEqual(result.data["change"], 50)
        self.rows[0]["turnover"] = None
        self.assertIsNone(turnover(select(self.stocks, self.rows, **SESSION)).data["total"])

    def test_confirmed_suspension(self):
        batch = select(self.stocks, self.rows, **SESSION, suspended={self.codes[1]})
        result = breadth(batch)
        self.assertEqual(result.data["valid"], 2)
        self.assertEqual(result.data["down"], 0)
        self.assertIsNone(result.data["up_down_ratio"])
        self.assertEqual(turnover(batch).data["total"], 200)

    async def test_interrupted_collection(self):
        async def fetch(offset):
            if offset:
                raise UpstreamFailure("transport")
            return dict(total=3, timestamp=123, item=self.rows[:2])
        batch = await collect(fetch, self.stocks, [], page_budget=2)
        self.assertIn("transport", batch.issues)
        self.assertEqual(breadth(batch).data["valid"], 2)
        self.assertIsNone(turnover(batch).data["SH"])

    async def test_pool_duplicates(self):
        async def fetch(side, day, page):
            return dict(item=self.rows[:1] * 2, timestamp=123,
                        pagination=dict(total=2, page=1, pages=1, size=200))
        result = await limits(fetch, date.today())
        self.assertIsNone(result.data["limit_up"])
        self.assertIsNone(result.data["limit_down"])

    async def test_overview_and_cache(self):
        paths = []

        def respond(request):
            path = request.url.path
            paths.append(path)
            params = request.url.params
            data = {"timestamp": 123}
            if path.endswith("/tickers/list"):
                self.assertEqual(params["asset_type"], "a-share")
                data["item"] = self.names
            elif path.endswith("/trading-days"):
                data["item"] = [{"date": params["end_date"]}]
            elif path.endswith("-pool"):
                self.assertIn("date_ms", params)
                data["pagination"] = dict(total=1, page=1, pages=1, size=200)
                data["item"] = [self.rows[int("down" in path)]]
            elif "a-share-index" in path:
                self.assertEqual(params["thscodes"], ",".join(NAMES))
                data["item"] = [dict(thscode=c, last_price=1) for c in NAMES]
            else:
                data.update(total=3, item=self.rows[:2])
            return httpx.Response(200, json={"code": 0, "data": data})

        settings = Settings(_env_file=None, financial_api_key="offline")
        app = create_app(settings)
        app.state.market = MarketService(FinancialAPIClient(settings, transport=httpx.MockTransport(respond)))
        with patch("app.services.market.market_overview_service.asyncio.sleep"):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                for route in ("overview", "breadth", "indices", "limit-up-down", "turnover"):
                    result = (await client.get("/api/v1/market/" + route)).json()
                    self.assertEqual(result["status"], "complete" if route=="limit-up-down" else "partial")
                    if route == "overview":
                        self.assertEqual(result["data"]["breadth"]["data"]["valid"], 2)
                        self.assertIsNone(result["data"]["turnover"]["data"]["total"])
        self.assertEqual(len(paths), 6)

    async def test_official_pools(self):
        async def fetch(side, day, page):
            return dict(item=[{"thscode": self.codes[int(side=="down")]}],
                        timestamp=123, pagination=dict(total=1, page=1, pages=1, size=200))
        result = await limits(fetch, date(2026, 12, 25))
        self.assertEqual(result.data["limit_up"], 1)
        self.assertEqual(result.data["limit_down"], 1)

    async def test_partial_page(self):
        async def fetch(offset):
            return dict(total=3, timestamp=123, item=self.rows[:1])
        batch = await collect(fetch, self.stocks, [])
        self.assertEqual(breadth(batch).status, "partial")
        self.assertEqual(breadth(batch).data["valid"], 1)

    async def test_routes_rate_limit(self):
        calls = []
        def reject(request):
            calls.append(request.url.path)
            return httpx.Response(429, json={"code": 1000})
        settings = Settings(_env_file=None, financial_api_key="offline")
        app = create_app(settings)
        app.state.market = MarketService(FinancialAPIClient(settings, transport=httpx.MockTransport(reject)))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            for route in ["overview","indices","breadth","turnover","limit-up-down"]:
                response = await client.get("/api/v1/market/" + route)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["status"], "unavailable")
                self.assertNotIn("offline", response.text)
        self.assertEqual(len(calls), 1)
