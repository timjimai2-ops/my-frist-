"""Long-period API contracts on isolated DuckDB data only."""
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest

import httpx
import test_research
from fastapi import FastAPI

from app.api.routes.analytics import router
from app.services.analytics.analytics_utils import midnight
from app.services.analytics.long_history import ResearchCache
from app.services.data_warehouse.duckdb_manager import connect
from app.services.data_warehouse import research


class ActivationTests(unittest.TestCase):
    setUp = test_research.ResearchTests.setUp
    tearDown = test_research.ResearchTests.tearDown
    dump = test_research.ResearchTests.dump
    build = test_research.ResearchTests.build
    choose = test_research.ResearchTests.choose

    def test_readonly_and_rollback(self):
        key = self.build()
        self.choose(key)
        with research.serving() as db:
            self.assertEqual(db.stem, key)
            with self.assertRaises(ValueError):
                connect(db)
        self.choose("base")
        with research.serving() as db:
            self.assertEqual(db, research.DEFAULT_DB)

    def test_corrupt_target_leaves_previous_selection(self):
        key = self.build()
        before = research._path("selection.json").read_bytes()
        target, _ = research._verify(key)
        target.chmod(0o600)
        with target.open("ab") as f:
            f.write(b"broken")
        with self.assertRaises(ValueError):
            self.choose(key)
        self.assertEqual(before, research._path("selection.json").read_bytes())


class LongHistoryTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.path = Path(temp.name) / "sample.duckdb"
        # 521 Mondays plus the Friday in the first week.
        cls.start = date(2016, 1, 4)
        cls.last = cls.start + timedelta(weeks=520)
        with connect(cls.path) as db:
            db.execute("""INSERT INTO stock_daily_k
                SELECT '600519.SH', 'CNY','1d','none',?+i*604800000::BIGINT,
                       2+i,5+i,1+i,3+i,10,100,'unit',current_timestamp,'batch'
                FROM range(521) t(i)""", [midnight(cls.start)])
            db.execute("""INSERT INTO stock_daily_k VALUES
                ('600519.SH','CNY','1d','none',?,10,15,7,12,25,240,'unit',current_timestamp,'batch')""",
                       [midnight(cls.start+timedelta(days=4))])

    async def asyncSetUp(self):
        app = FastAPI()
        app.state.analytics_db = self.path
        app.state.research_cache = ResearchCache("unit")
        app.include_router(router)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def bars(self, params=""):
        r = await self.client.get("/api/v1/stocks/600519.SH/candles?"+params)
        self.assertEqual(r.status_code, 200, r.text[:200])
        return r.json()

    async def test_day(self):
        first = (await self.bars())["items"][0]
        self.assertEqual((first["sessions"],first["close_price"],first["adjusted"]), (1,3,"none"))

    async def test_week(self):
        data = await self.bars("interval=1w&page_size=1000")
        first = data["items"][0]
        self.assertEqual([first[k] for k in ("open_price","high_price","low_price","close_price",
                         "volume","turnover","sessions")], [2,15,1,12,35,340,2])
        self.assertFalse(first["incomplete"])
        self.assertTrue(data["items"][-1]["incomplete"])

    async def test_month(self):
        first = (await self.bars("interval=1mo"))["items"][0]
        self.assertEqual((first["sessions"],first["close_price"],first["volume"]), (5,6,65))
        self.assertEqual(first["turnover"],640)

    async def test_multi_period_warmup(self):
        for interval in ("1d","1w"):
            r = await self.bars(f"interval={interval}&start_date={self.last}")
            self.assertEqual(r["total"],1)
            for n in (5,10,20,60,120,250):
                self.assertEqual(r["items"][0]["ma"+str(n)],523-(n-1)/2)

    async def test_monthly_warmup(self):
        data = (await self.bars("interval=1mo&page_size=500"))["items"]
        self.assertIsNone(data[-1]["ma250"])
        self.assertAlmostEqual(data[-1]["ma60"],sum(r["close_price"] for r in data[-60:])/60)
        self.assertIsNone(data[18]["ma20"])

    async def test_end_cutoff(self):
        r = await self.bars("interval=1w&end_date=2016-01-06")
        self.assertEqual(r["items"][0]["close_price"],3)
        self.assertTrue(r["items"][0]["incomplete"])

    async def test_ten_year_pagination(self):
        pages = [await self.bars(f"span=10y&page_size=200&page={i}") for i in range(1,4)]
        days = [item["trading_date"] for part in pages for item in part["items"]]
        self.assertEqual(days,sorted(set(days)))
        self.assertEqual(len(days),522)
        self.assertEqual(pages[0]["total"],522)

    async def test_relative_to_data(self):
        for span in ("1m","3m","6m","1y","3y","5y","10y","all"):
            data = await self.bars("span="+span)
            self.assertEqual(data["end_date"],str(self.last))
        self.assertEqual((await self.bars("span=1m"))["total"],5)

    async def test_invalid(self):
        for query in ("interval=5m","page_size=1001","span=1m&start_date=2010-01-01","database_path=x"):
            response = await self.client.get("/api/v1/stocks/600519.SH/candles?"+query)
            self.assertEqual(response.status_code,422)
        self.assertEqual((await self.client.get("/api/v1/stocks/000001.SZ/candles")).status_code,404)

    async def test_trend_quality(self):
        uri = "/api/v1/market/history/trends"
        data = (await self.client.get(uri)).json()
        self.assertEqual(data["quality_status"], "partial")
        self.assertIsNone(data["items"][0]["up"])
        self.assertEqual(data["items"][1]["adjacent_count"],1)
        self.assertIn("幸存者偏差",data["warnings"][0])
        self.assertEqual((await self.client.get(uri+"?span=1m")).json()["total"],5)

    async def test_existing_ma(self):
        res = await self.client.get(f"/api/v1/indicators/ma?thscode=600519.SH&start_date={self.last}")
        self.assertEqual(res.json()["items"][0]["ma250"], 398.5)
