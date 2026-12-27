import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import httpx
from fastapi import FastAPI

from app.api.routes.analytics import router
from app.services.data_warehouse.duckdb_manager import connect
from app.services.market.data_timestamp_service import SH

DATES = [f"2026-12-{d}" for d in (14, 15, 16, 17, 18, 21, 22, 23, 24, 25)]
STOCK = "/api/v1/stocks/600519.SH/daily-k"
MA = "/api/v1/indicators/ma?thscode=600519.SH"
MARKET = "/api/v1/market/history/"


class AnalyticsTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.path = Path(temp.name) / "unit.duckdb"
        rows = []
        for code, prices in {
            "600519.SH": list(range(1, 11)),
            "000001.SZ": [12, 11, None, 13],
            "920000.BJ": [5, 5, 0, 4],
            "600001.SH": [None, 20],
        }.items():
            for i, price in enumerate(prices):
                if price is None:
                    continue
                ms = int(datetime.fromisoformat(DATES[i]).replace(tzinfo=SH).timestamp()*1000)
                rows.append((code, ms, price, price, price, price, price*10))
        with connect(cls.path) as db:
            db.executemany("""INSERT INTO stock_daily_k VALUES
                (?, 'CNY','1d','none',?,?,?,?,?,10,?,'unit',current_timestamp,'unit-batch')""", rows)

    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(router)
        app.state.analytics_db = self.path
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def get(self, url):
        response = await self.client.get(url)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def test_warehouse_summary_includes_all_stored_rows(self):
        summary = await self.get(MARKET + "summary")
        self.assertEqual((summary["row_count"], summary["ticker_count"]), (18, 4))
        self.assertEqual((summary["start_date"], summary["end_date"]), (DATES[0], DATES[-1]))
        self.assertEqual(summary["source"], ["unit"])
        self.assertEqual(summary["adjusted"], ["none"])
        self.assertEqual(summary["quality_status"], "partial")

    async def test_maotai(self):
        data = await self.get(STOCK)
        self.assertEqual(data["total"], 10)
        self.assertEqual([r["trading_date"] for r in data["items"]], DATES)
        self.assertEqual(data["items"][-1]["close_price"], 10)

    async def test_shenzhen(self):
        self.assertEqual((await self.get("/api/v1/stocks/000001.SZ/daily-k"))["total"], 3)

    async def test_beijing_invalid_price(self):
        self.assertEqual((await self.get("/api/v1/stocks/920000.BJ/daily-k"))["total"], 3)

    async def test_date_range(self):
        data = await self.get(STOCK+"?start_date=2026-12-15&end_date=2026-12-16")
        self.assertEqual([r["trading_date"] for r in data["items"]], DATES[1:3])

    async def test_recent_and_pagination(self):
        data = await self.get(STOCK+"?recent=3&page=2&page_size=2")
        self.assertEqual((data["total"], data["items"][0]["trading_date"]), (3, DATES[-1]))

    async def test_missing(self):
        for url in ("/api/v1/stocks/999999.SH/daily-k", STOCK+"?start_date=2030-01-01"):
            self.assertEqual((await self.client.get(url)).status_code, 404)

    async def test_invalid_code(self):
        for code in ("bad", "600519.HK", "600519.SH%27%20OR%201=1"):
            self.assertEqual((await self.client.get(f"/api/v1/stocks/{code}/daily-k")).status_code, 422)

    async def test_breadth(self):
        rows = (await self.get(MARKET+"breadth"))["items"]
        r = rows[1]
        self.assertEqual((r["up"], r["down"], r["flat"], r["comparable_count"]), (1,1,1,3))
        self.assertEqual(r["up_down_ratio"], 1)
        self.assertAlmostEqual(r["up_ratio"], 1/3)
        self.assertEqual(rows[3]["up"], 2)
        self.assertEqual(rows[3]["down"], 1)
        self.assertEqual(rows[3]["gap_comparisons"], 2)

    async def test_first_session(self):
        r = (await self.get(MARKET+"breadth"))["items"][0]
        self.assertEqual(r["comparable_count"], 0)
        self.assertEqual(r["gap_comparisons"], 0)
        self.assertIsNone(r["up"])
        self.assertIsNone(r["up_ratio"])

    async def test_turnover(self):
        r = (await self.get(MARKET+"turnover?start_date=2026-12-15"))["items"][0]
        self.assertEqual((r["sample_total"], r["SH"], r["SZ"], r["BJ"]), (380,220,110,50))
        self.assertEqual((r["comparable_count"],r["change"],r["change_percent"]), (3,0,0))

    async def test_coverage(self):
        r = (await self.get(MARKET+"coverage"))["items"][2]
        self.assertEqual((r["record_count"],r["valid_count"],r["candidate_gap"]), (2,1,5588))
        self.assertEqual(r["unknown_listing_count"], 2)
        self.assertAlmostEqual(r["coverage"], 1/5589)
        self.assertAlmostEqual(r["coverage_change"], -3/5589)

    async def test_ma5(self):
        self.assertEqual((await self.get(MA))["items"][4]["ma5"], 3)

    async def test_ma10_uses_pre_range(self):
        r = (await self.get(MA+"&start_date=2026-12-25"))["items"][0]
        self.assertEqual((r["ma5"],r["ma10"]), (8,5.5))

    async def test_warmup(self):
        r = (await self.get(MA))["items"]
        self.assertIsNone(r[3]["ma5"])
        self.assertIsNone(r[8]["ma10"])

    async def test_unadjusted(self):
        for url in (MA, STOCK):
            self.assertEqual((await self.get(url))["items"][0]["adjusted"], "none")

    async def test_partial(self):
        for url in (MA, STOCK, MARKET+"breadth", MARKET+"coverage", MARKET+"turnover"):
            self.assertEqual((await self.get(url))["quality_status"], "partial")

    async def test_bad_params(self):
        for params in ("page=0","page_size=1001","recent=-1","start_date=2026-02-31",
                       "start_date=2026-12-15&end_date=2026-12-14","bogus=1","end_date=20261225"):
            self.assertEqual((await self.client.get(STOCK+"?"+params)).status_code, 422)

    async def test_market_ranges_use_previous_history(self):
        for name in ("breadth", "coverage", "turnover"):
            all_days = await self.get(MARKET+name)
            page = await self.get(MARKET+name+"?start_date=2026-12-17&page_size=1")
            self.assertEqual(page["items"], all_days["items"][3:4])

    async def test_missing_store_does_not_create_database(self):
        missing = self.path.with_name("missing.duckdb")
        app = FastAPI()
        app.include_router(router)
        app.state.analytics_db = missing
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            self.assertEqual((await client.get(STOCK)).status_code, 503)
        self.assertFalse(missing.exists())

    async def test_provenance(self):
        result = await self.get(STOCK)
        self.assertEqual(result["source"], ["unit"])
        self.assertEqual(result["batch_ids"], ["unit-batch"])
        self.assertEqual(result["kind"], "direct")
        self.assertTrue(result["fetched_at"].endswith("+08:00"))
        self.assertEqual((await self.get(MA))["kind"], "calculated")
