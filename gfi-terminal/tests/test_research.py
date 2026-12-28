import asyncio
import time
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import duckdb
import httpx

import test_warehouse as fixtures
from app.services.data_warehouse import research as r, publisher, duckdb_manager as manager
from app.local_research import app


class ResearchTests(unittest.TestCase):
    dump = fixtures.WarehouseTests.dump

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        base = self.root / "base.duckdb"
        with manager.connect(base):
            pass
        self.digest = r.recovery._digest(base)
        for module in (manager, publisher, r):
            self.enterContext(patch.object(module, "RESEARCH_ROOT", self.root / "research"))
        self.enterContext(patch.multiple(r, DEFAULT_DB=base, BASE_HASH=self.digest))
        self.manifest = self.dump([fixtures.bar()])
        r.select("base", lambda _: "base")

    def tearDown(self):
        self.assertEqual(r.recovery._digest(r.DEFAULT_DB), self.digest)

    def build(self):
        return r.build(self.manifest)["snapshot_id"]

    def choose(self, key):
        r.select(key, lambda _: key)

    def test_version(self):
        key = self.build()
        meta = r._load(r._manifest(key))
        self.assertEqual((meta["row_count"], meta["stock_count"], meta["quality_status"]), (1,1,"partial"))
        self.assertEqual(meta["validation_status"], "validated")
        with r.serving() as path:
            self.assertEqual(path, r.DEFAULT_DB)

    def test_selection_missing_or_corrupt(self):
        selection = r._path("selection.json")
        selection.write_text("{}")
        for error in (ValueError, FileNotFoundError):
            with self.assertRaises(error), r.serving():
                self.fail()
            selection.unlink(missing_ok=True)

    def test_unvalidated(self):
        for status in ("validating", "building", "rejected"):
            key = "f"*32
            r._path("manifests").mkdir(exist_ok=True)
            r._save(r._manifest(key), dict(snapshot_id=key, validation_status=status))
            with self.assertRaises(ValueError):
                self.choose(key)
        with self.assertRaises(ValueError):
            self.choose("../base")

    def test_reject_conflict(self):
        key = self.build()
        with self.assertRaises(ValueError):
            r.build(self.dump([fixtures.bar(price=12.)]), key)
        self.assertIn("rejected", [r._load(p)["validation_status"] for p in r._path("manifests").glob("*.json")])
        self.assertEqual(len(list(r._path("snapshots").glob("*.duckdb"))), 1)

    def test_bad_snapshot(self):
        key = self.build()
        self.choose(key)
        path = r._verify(key)[0]
        path.chmod(0o600)
        with path.open("ab") as dst:
            dst.write(b"corrupt")
        with self.assertRaises(ValueError), r.serving():
            self.fail()

    def test_copy_validation(self):
        original = r.recovery._copy
        def faulty(source, target):
            original(source, target)
            if target.parent == r._path("snapshots"):
                with target.open("ab") as stream:
                    stream.write(b"changed")
        with patch.object(r.recovery, "_copy", faulty), self.assertRaisesRegex(ValueError, "verification"):
            self.build()
        key = next(r._path("manifests").glob("*.json")).stem
        with self.assertRaises(ValueError):
            self.choose(key)

    def test_two_versions(self):
        first = self.build()
        second = r.build(self.dump([fixtures.bar(3)]), first)
        self.assertEqual(second["row_count"], 2)
        self.choose(second["snapshot_id"])
        self.choose(first)
        with r.serving() as path:
            self.assertEqual(r._summary(path)["row_count"], 1)

    def test_disk_failure(self):
        with patch.object(r.os, "replace", side_effect=OSError("ENOSPC")), self.assertRaises(OSError):
            self.build()
        with r.serving() as path:
            self.assertEqual(path, r.DEFAULT_DB)

    def test_weekend_is_rejected(self):
        first = self.build()
        with self.assertRaisesRegex(ValueError, "Invalid trading dates"):
            r.build(self.dump([fixtures.bar(1)]), first)

    def test_disk_failure_during_selection(self):
        key = self.build()
        with patch.object(r.os, "replace", side_effect=OSError("ENOSPC")), self.assertRaises(OSError):
            self.choose(key)
        with r.serving() as path:
            self.assertEqual(path, r.DEFAULT_DB)

    def test_read_only_restore(self):
        key = self.build()
        self.choose(key)
        with r.serving() as path:
            with self.assertRaises(ValueError):
                manager.connect(path)
            with duckdb.connect(str(path), read_only=True) as db:
                self.assertEqual(db.sql("select count(*) from stock_daily_k").fetchone()[0], 1)
                with self.assertRaises(duckdb.Error):
                    db.execute("delete from stock_daily_k")
            with self.assertRaises(OSError):
                self.choose("base")
        self.choose("base")
        with r.serving() as path:
            self.assertEqual(path, r.DEFAULT_DB)

    def test_no_production(self):
        with self.assertRaises(PermissionError):
            publisher.check_scope(r.RESEARCH_ROOT)
        with self.assertRaises(PermissionError):
            publisher.release(r.DEFAULT_DB, r._path("candidate"), self.manifest)

    def test_explicit_confirmation(self):
        with self.assertRaises(ValueError):
            r.select("base", lambda _: "yes")

    def test_api(self):
        self.choose(self.build())

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                url = "/api/v1/stocks/600001.SH/daily-k"
                self.assertEqual((await client.get(url)).status_code, 503)
                async with app.router.lifespan_context(app):
                    result = await client.get(url, params={"database_path": str(r.DEFAULT_DB)})
                    self.assertEqual(result.status_code, 422)
                    result = await client.get(url)
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertEqual(result.json()["total"], 1)
                    self.assertEqual((await client.post(url)).status_code, 405)
                    self.assertEqual((await client.get("/api/v1/market/history/coverage")).status_code, 200)
        asyncio.run(check())

    def test_process_exit_resume(self):
        code = """
from app.services.data_warehouse import research as r
import sys, time
from pathlib import Path
r.RESEARCH_ROOT, r.DEFAULT_DB, manifest = map(Path,sys.argv[1:])
r.BASE_HASH = r.recovery._digest(r.DEFAULT_DB)
def pause(path):
    (r.RESEARCH_ROOT / 'ready').touch()
    time.sleep(120)
r._summary = pause
r.build(manifest)
"""
        with subprocess.Popen([sys.executable, "-B", "-c", code, r.RESEARCH_ROOT,
                               r.DEFAULT_DB, self.manifest], cwd=Path(__file__).resolve().parents[1]/"backend") as child:
            try:
                deadline = time.monotonic() + 60
                while not r._path("ready").exists():
                    self.assertIsNone(child.poll())
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.05)
            finally:
                child.kill()
                child.wait(timeout=10)
            self.assertNotEqual(child.returncode, 0)
        key = next(r._path("manifests").glob("*.json")).stem
        with self.assertRaises(ValueError):
            self.choose(key)
        self.assertEqual(r.build(self.manifest, resume=key)["row_count"], 1)
        self.choose(key)
