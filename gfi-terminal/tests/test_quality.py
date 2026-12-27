import unittest
from datetime import date, datetime, timedelta

from app.services.market.data_timestamp_service import SH, from_ms, session_day
from app.services.market.snapshot_service import Checkpoint, collect, select
from app.services.market.stock_universe_service import universe
from app.services.market.breadth_service import breadth, limits
from app.services.market.turnover_service import turnover

DAY = date(2026, 12, 25)
STAMP = 1798361575000


class QualityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.rows = [{"thscode": code, "last_price": 10, "volume": 10,
                      "turnover": 100, "price_change_ratio_pct": change}
                     for code, change in (("600001.SH", 1), ("000001.SZ", -1))]
        self.stocks = universe([dict(thscode=r["thscode"], name="test", currency="CNY",
                                     exchange=r["thscode"][-2:], asset_type="a-share")
                                for r in self.rows])[0]

    def test_time_conversion(self):
        self.assertEqual(from_ms(STAMP), datetime(2026, 12, 27, 16, 52, 55, tzinfo=SH))
        self.assertIsNone(from_ms(None))

    def test_calendar_and_holiday(self):
        self.assertTrue(session_day(DAY, {DAY}, DAY, DAY))
        self.assertFalse(session_day(date(2026, 10, 1), set(), date(2026, 10, 1), DAY))
        self.assertIsNone(session_day(date(2026, 12, 28), {DAY}, DAY, DAY))

    def test_weekend(self):
        weekend = from_ms(STAMP).date()
        self.assertFalse(session_day(weekend, {DAY}, DAY, weekend))
        sample = select(self.stocks, self.rows, timestamp=STAMP, verified=True)
        self.assertIsNone(breadth(sample).trading_date)
        self.assertIsNone(turnover(sample).data["total"])

    def test_unknown_status(self):
        self.assertTrue(all(s.listing_status is None for s in self.stocks.values()))
        batch = select(self.stocks, self.rows, timestamp=STAMP, trading_date=DAY)
        self.assertEqual(batch.quality["status"], "partial")

    def test_missing(self):
        batch = select(self.stocks, self.rows[:1])
        self.assertEqual(batch.quality["missing_ratio"], 0.5)
        self.assertEqual(batch.quality["code_coverage"], 0.5)

    def test_duplicate_conflict(self):
        batch = select(self.stocks, self.rows + [dict(self.rows[0], last_price=11)])
        self.assertEqual(batch.quality["duplicate_ratio"], 1/3)
        self.assertEqual(len(batch.rows), 1)

    def test_abnormal_price(self):
        self.rows[0]["last_price"] = float("nan")
        batch = select(self.stocks, self.rows)
        self.assertEqual(batch.quality["anomaly_count"], 1)
        self.assertEqual(batch.quality["valid_price_ratio"], 0.5)

    def test_status(self):
        valid = select(self.stocks, self.rows, timestamp=STAMP, trading_date=DAY, verified=True,
                       fetched_at=from_ms(STAMP), calendar=({DAY}, DAY, DAY))
        self.assertEqual(valid.quality["status"], "complete")
        empty = select(self.stocks, [])
        self.assertEqual(empty.quality["status"], "unavailable")
        self.assertEqual(breadth(empty).status, "unavailable")
        self.assertEqual(turnover(empty).status, "unavailable")

    async def test_pages_inconsistent(self):
        async def fetch(offset):
            return dict(timestamp=STAMP+offset, item=[self.rows[offset]], total=2)
        batch = await collect(fetch, self.stocks, [], page_budget=2)
        self.assertFalse(batch.quality["time_consistent"])
        self.assertEqual(batch.quality["status"], "partial")
        self.assertIsNone(batch.timestamp)

    async def test_resume(self):
        offsets = []
        async def fetch(offset):
            offsets.append(offset)
            return dict(timestamp=STAMP, item=[self.rows[offset]], total=2)
        cp = Checkpoint()
        first = await collect(fetch, self.stocks, [], checkpoint=cp)
        self.assertEqual(first.quality["status"], "partial")
        second = await collect(fetch, self.stocks, [], checkpoint=cp)
        self.assertEqual(second.fetched, 2)
        self.assertEqual([p["count"] for p in second.pages], [1, 1])
        self.assertEqual(len(first.pages), 1)
        await collect(fetch, self.stocks, [], checkpoint=cp)
        self.assertEqual(offsets, [0, 1])
        with self.assertRaises(ValueError):
            await collect(fetch, {}, [], checkpoint=cp)
        cp.pages[0]["fetched_at"] -= timedelta(minutes=2)
        with self.assertRaises(ValueError):
            await collect(fetch, self.stocks, [], checkpoint=cp)

    def test_holiday_blocks_publication(self):
        batch = select(self.stocks, self.rows, timestamp=STAMP, trading_date=DAY, verified=True,
                       fetched_at=from_ms(STAMP), calendar=(set(), DAY, DAY))
        self.assertIn("outside_calendar", batch.issues)
        self.assertIsNone(turnover(batch).data["total"])

    async def test_pool_conflict(self):
        async def fetch(side, day, page):
            return dict(timestamp=STAMP, item=self.rows[:1],
                        pagination=dict(page=1, pages=1, size=200, total=1))
        result = await limits(fetch, DAY)
        self.assertEqual(result.status, "unavailable")
        self.assertIn("pool_conflict", result.issues)

    def test_reconciliation(self):
        batch = select(self.stocks, self.rows, timestamp=STAMP, trading_date=DAY, verified=True,
                       fetched_at=from_ms(STAMP), calendar=({DAY}, DAY, DAY))
        b, t = breadth(batch).data, turnover(batch).data
        self.assertEqual(b["up"] + b["down"] + b["flat"], b["valid"])
        self.assertEqual(b["up_down_ratio"], b["up"] / b["down"])
        self.assertEqual(t["SH"] + t["SZ"] + t["BJ"], t["total"])
        self.assertEqual(t["coverage"], 1)
