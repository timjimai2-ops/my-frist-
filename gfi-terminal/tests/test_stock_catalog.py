import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import duckdb
import httpx
from fastapi import FastAPI

from app.api.routes.stocks import router
from app.services.data_warehouse.duckdb_manager import connect
from app.services.data_warehouse.stock_catalog import backup, digest, fetch_snapshot, sync_copy

ROOT = "/api/v1/stocks/"


def snapshot(stamp=1798358420935):
    return dict(timestamp=stamp, fetched_at="2026-12-27T21:45:42+08:00", item=[
        dict(thscode=code, ticker=code[:6], exchange=code[-2:].lower(), name=name,
             currency="CNY", asset_type="a-share", list_date=day)
        for code, name, day in [("600519.SH", "贵州茅台", "2001-08-27"),
                                ("000001.SZ", "测试股份", None),
                                ("920000.BJ", "测试", None)]])


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name) / "old.duckdb"
        cls.work = cls.base.with_name("catalog.duckdb")
        with connect(cls.base) as db:
            db.execute("""INSERT INTO stock_daily_k VALUES
                ('600519.SH','CNY','1d','none',1797177600000,1,1,1,1,1,1,'unit',now(),'test')""")
        backup(cls.base, cls.work)
        sync_copy(cls.work, snapshot(), 3)

    async def asyncSetUp(self):
        app = FastAPI()
        self.app = app
        app.state.analytics_db = self.work
        app.include_router(router)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    def copy(self):
        dest = self.work.with_name(self._testMethodName + ".duckdb")
        backup(self.work, dest)
        return dest

    def test_backup_restore_and_bars(self):
        saved = self.base.with_name("saved.duckdb")
        restored = self.base.with_name("restored.duckdb")
        self.assertEqual(backup(self.base, saved)["stock_daily_k"], 1)
        backup(saved, restored)
        self.assertEqual(digest(restored), digest(self.base))
        with self.assertRaises(FileExistsError):
            backup(self.base, saved)
        with duckdb.connect(str(restored), read_only=True) as db:
            db.execute(f"ATTACH '{self.work.as_posix()}' AS migrated (READ_ONLY)")
            self.assertEqual(db.sql("SELECT * FROM stock_daily_k EXCEPT ALL SELECT * FROM migrated.stock_daily_k").fetchall(), [])
            self.assertEqual(db.sql("SELECT count(*) FROM migrated.stock_daily_k").fetchone()[0], 1)

    def test_primary_key(self):
        with duckdb.connect(str(self.copy())) as db:
            with self.assertRaises(duckdb.ConstraintException):
                db.execute("INSERT INTO stock_universe SELECT * FROM stock_universe LIMIT 1")

    async def test_page_budget(self):
        client = AsyncMock()
        data = snapshot()
        client.stock_list.return_value = {"data": data}
        self.assertEqual(len((await fetch_snapshot(client))["item"]), 3)
        data["item"] = [data["item"][0]] * 10000
        with self.assertRaises(ValueError):
            await fetch_snapshot(client)
        self.assertEqual(client.stock_list.await_count, 2)

    def test_stale_and_missing(self):
        path = self.copy()
        with self.assertRaises(ValueError):
            sync_copy(path, snapshot(1798358420934), 3)
        data = snapshot(1798358421935)
        data["item"].pop()
        with self.assertRaises(ValueError):
            sync_copy(path, data, 2)

    async def test_unsynced(self):
        self.app.state.analytics_db = self.base
        result = await self.client.get(ROOT+"search?keyword=600519")
        self.assertEqual(result.status_code, 503)

    def test_duplicate_input(self):
        data = snapshot()
        data["item"].append(data["item"][0])
        with self.assertRaises(ValueError):
            sync_copy(self.copy(), data, 4)

    def test_changed_snapshot(self):
        path = self.copy()
        self.assertTrue(sync_copy(path, snapshot(), 3)["replay"])
        data = snapshot(1798358421935)
        data["item"][1]["name"] = "变更"
        self.assertEqual(sync_copy(path, data, 3)["changed"], 1)
        with duckdb.connect(str(path), read_only=True) as db:
            self.assertEqual(db.sql("SELECT count(*) FROM stock_identity_history").fetchone()[0], 4)
            self.assertEqual(db.sql("SELECT stock_name FROM stock_universe WHERE ticker='000001'").fetchone()[0], "变更")

    def test_conflict_rollback(self):
        path = self.copy()
        data = snapshot()
        data["item"][0]["name"] = "冲突"
        with self.assertRaises(ValueError):
            sync_copy(path, data, 3)
        with duckdb.connect(str(path), read_only=True) as db:
            self.assertEqual(db.sql("SELECT count(*) FROM stock_universe WHERE stock_name='冲突'").fetchone()[0], 0)
            self.assertEqual(db.sql("SELECT count(*) FROM data_import_batches").fetchone()[0], 1)

    async def search(self, term, **params):
        res = await self.client.get(ROOT+"search", params=dict(keyword=term, **params))
        self.assertEqual(res.status_code, 200)
        return res.json()

    async def test_chinese_and_code(self):
        for keyword in ["贵州茅台", "茅台", "600519", "600519.sh"]:
            self.assertEqual((await self.search(keyword))["items"][0]["thscode"], "600519.SH")

    async def test_empty(self):
        for keyword in ["不存在", "%", "' OR 1=1 --"]:
            self.assertEqual((await self.search(keyword))["items"], [])
        self.assertEqual((await self.client.get(ROOT+"999999.SH/profile")).status_code, 404)

    async def test_invalid(self):
        for params in ["keyword=", "keyword=%20", "keyword=a&page=0", "keyword=a&exchange=HK",
                       "keyword=a&page_size=51"]:
            self.assertEqual((await self.client.get(ROOT+"search?"+params)).status_code, 422)
        self.assertEqual((await self.client.get(ROOT+"bad/profile")).status_code, 422)

    async def test_order_and_pagination(self):
        first = await self.search("测试", page_size=1)
        self.assertEqual(first["total"], 2)
        self.assertEqual(first["items"][0]["exchange"], "BJ")
        self.assertEqual((await self.search("测试", page_size=1, page=2))["items"][0]["exchange"], "SZ")
        self.assertEqual((await self.search("测试", page=4))["items"], [])

    async def test_exchange(self):
        for exchange in ["BJ", "SZ", "SH"]:
            data = await self.search("茅台" if exchange == "SH" else "测试", exchange=exchange)
            self.assertEqual([i["exchange"] for i in data["items"]], [exchange])

    async def test_profile(self):
        data = (await self.client.get(ROOT+"000001.SZ/profile")).json()
        self.assertEqual(data["completeness_status"], "partial")
        self.assertIn("list_date", data["missing_fields"])
        self.assertIsNone(data["items"][0]["list_date"])
        self.assertEqual(data["items"][0]["listing_status"], "unknown")
        self.assertEqual(data["items"][0]["suspension_status"], "unknown")
        self.assertTrue(data["items"][0]["updated_at"])
