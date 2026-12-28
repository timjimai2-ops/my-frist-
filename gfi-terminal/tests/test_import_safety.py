from approval_fixture import signed_fixture
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import duckdb

from app.services.data_warehouse import recovery

from app.services.data_warehouse import import_service as service
from app.services.data_warehouse.duckdb_manager import connect
import test_warehouse as fixtures
from test_warehouse import bar, event, DAILY, EVENTS


class SafetyTests(unittest.TestCase):
    setUp = fixtures.WarehouseTests.setUp
    dump = fixtures.WarehouseTests.dump

    def load(self, rows, **options):
        return service.import_dump(self.db, self.dump(rows, DAILY), **options)

    def test_default_never_overwrites(self):
        self.load([bar()])
        with self.assertRaisesRegex(ValueError, "conflict"):
            service.import_dump(self.db, self.dump([bar(price=11.), bar(3)]))
        self.assertEqual(self.db.sql("select close_price from stock_daily_k").fetchall(), [(10.,)])

    def test_multi_file_and_replay(self):
        first = self.load([bar(), bar()])
        path = self.dump([bar(), bar(3)])
        result = service.import_dump(self.db, path)
        self.assertEqual(service.import_dump(self.db, path), result)
        self.assertEqual((result["written_count"], result["identical_count"]), (1, 1))
        self.assertEqual(self.db.sql("select batch_id from stock_daily_k order by date_ms limit 1").fetchone(),
                         (first["batch_id"],))

    def test_field_differences(self):
        self.load([bar()])
        for field in ("volume", "turnover", "high_price"):
            with self.assertRaisesRegex(ValueError, "conflict"):
                self.load([bar() | {field: 102.}])
        self.assertEqual(set(self.db.sql("select fields from import_conflicts").fetchall()),
                         {("volume",), ("turnover",), ("high_price",)})
        self.assertEqual(self.db.sql("select count(*) from import_jobs where status='blocked'").fetchone(), (3,))

    def test_source_mismatch(self):
        self.load([bar()])
        self.db.execute("update stock_daily_k set source='other'")
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.load([bar()])
        self.assertEqual(self.db.sql("select fields from import_conflicts").fetchone(), ("source",))

    def test_policy_boundaries(self):
        self.load([bar()], policy="insert_only")
        with self.assertRaisesRegex(ValueError, "insert_only"):
            self.load([bar()], policy="insert_only")
        self.assertEqual(self.load([bar()], policy="verify_existing")["written_count"], 0)
        with self.assertRaisesRegex(ValueError, "verify_existing"):
            self.load([bar(3)], policy="verify_existing")
        for options in (dict(policy="invalid"), dict(policy="explicit_replace"),
                        dict(policy="explicit_replace", approval=" "), dict(approval="test")):
            with self.assertRaises(ValueError):
                self.load([bar(price=12.)], **options)

    @patch("app.services.data_warehouse.revision.confirm", new=lambda summary: "fixture review")
    @signed_fixture
    def test_revision_archive(self):
        first = self.load([bar()])
        self.load([bar(price=11.)], policy="explicit_replace", approval="review-1")
        old, new = self.db.sql("select old_record,incoming_record from import_conflicts").fetchone()
        self.assertEqual(json.loads(old)["batch_id"], first["batch_id"])
        self.assertEqual(json.loads(old)["close_price"], 10.)
        self.assertEqual(json.loads(new)["close_price"], 11.)

    def test_event_conflicts(self):
        service.import_dump(self.db, self.dump([event()], EVENTS))
        with self.assertRaisesRegex(ValueError, "conflict"):
            service.import_dump(self.db, self.dump([event() | {"dividend_per_share": 1.}], EVENTS))

    @patch("app.services.data_warehouse.revision.confirm", new=lambda summary: "fixture review")
    @signed_fixture
    def test_failure_after_replacement(self):
        self.load([bar()])
        publish = service.publish

        def abort(*args):
            publish(*args)
            raise RuntimeError

        with patch.object(service, "publish", abort), self.assertRaises(RuntimeError):
            self.load([bar(price=11.)], policy="explicit_replace", approval="review")
        self.assertEqual(self.db.sql("select close_price from stock_daily_k").fetchone(), (10.,))
        self.assertEqual(self.db.sql("select count(*) from import_conflicts").fetchone(), (0,))
        self.assertEqual(self.db.sql("select failure_reason,committed_rows from import_jobs where status='failed'")
                         .fetchone(), ("RuntimeError", 0))

    def test_resume_hash_change(self):
        path = self.dump([bar()], DAILY)
        with patch.object(service, "publish", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            service.import_dump(self.db, path)
        file = path.with_name("data.parquet")
        file.write_bytes(self.dump([bar(price=11.)], DAILY).with_name("data.parquet").read_bytes())
        with self.assertRaisesRegex(ValueError, "SHA256"):
            service.import_dump(self.db, path)
        meta = json.loads(path.read_text())
        meta["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()
        path.write_text(json.dumps(meta))
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            service.import_dump(self.db, path)

    def test_process_crash(self):
        path = self.dump([bar(), bar(3)], DAILY)
        db_path = self.root / "crash.duckdb"
        code = """
import os, sys
from app.services.data_warehouse import import_service as service
from app.services.data_warehouse.duckdb_manager import connect
original = service.batches
def crash(*args):
    yield next(original(*args))
    os._exit(23)
service.batches = crash
service.import_dump(connect(sys.argv[1]), sys.argv[2])
"""
        process = subprocess.run([sys.executable, "-B", "-c", code, db_path, path],
                                 cwd=Path(service.__file__).parents[3], timeout=30)
        self.assertEqual(process.returncode, 23)
        with connect(db_path) as db:
            self.assertEqual(service.import_dump(db, path)["resumed_rows"], 1)
            self.assertEqual(db.sql("select current_batch,last_position,committed_rows from import_jobs")
                             .fetchone(), (2, 2, 2))
            self.assertEqual(db.sql("select sum(rows_read),sum(rows_staged),min(elapsed_ms)>0 from import_chunks")
                             .fetchone(), (2, 2, True))

    def prepare(self):
        self.load([bar()])
        self.db.close()
        self.target = self.root / "test.duckdb"
        self.backup = recovery.backup_database(self.target, self.root)
        self.work = recovery.restore_copy(self.backup, self.root / "work.duckdb")
        self.path = self.dump([bar(), bar(3)], DAILY)
        with connect(self.work) as db:
            service.import_dump(db, self.path)

    def switch(self):
        recovery.replace_verified(self.target, self.work, self.backup, self.path)

    def test_restore_and_switch(self):
        self.prepare()
        self.switch()
        with duckdb.connect(str(self.target), read_only=True) as db:
            self.assertEqual(db.sql("select count(*) from stock_daily_k").fetchone(), (2,))
        restored = recovery.restore_copy(self.backup, self.work)
        self.assertEqual(recovery._counts(restored)["stock_daily_k"], 1)
        with self.assertRaises(FileExistsError):
            recovery.restore_copy(self.backup, self.target)

    def test_corrupt_backup(self):
        self.prepare()
        with self.backup.open("ab") as stream:
            stream.write(b"x")
        with self.assertRaisesRegex(ValueError, "SHA256"):
            self.switch()

    def test_atomic_failure(self):
        self.prepare()
        with patch.object(os, "replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            self.switch()
        self.assertEqual(self.target.read_bytes(), self.backup.read_bytes())

    def test_post_switch_failure(self):
        self.prepare()
        original = recovery._verify

        def fail_once(path, meta):
            if path == self.target and meta["counts"]["stock_daily_k"] == 2:
                raise RuntimeError("reopen")
            original(path, meta)

        with patch.object(recovery, "_verify", fail_once), self.assertRaisesRegex(RuntimeError, "reopen"):
            self.switch()
        self.assertEqual(self.target.read_bytes(), self.backup.read_bytes())
        self.assertTrue(self.work.exists())

    def test_tampered_work(self):
        self.prepare()
        with connect(self.work) as db:
            db.execute("update stock_daily_k set volume=999")
        with self.assertRaises(ValueError):
            self.switch()
        self.assertEqual(self.target.read_bytes(), self.backup.read_bytes())

    def test_protected_path(self):
        from app.services.data_warehouse.duckdb_manager import DEFAULT_DB, require_work_path
        with self.assertRaises(ValueError):
            require_work_path(DEFAULT_DB)

    def test_tampered_stage(self):
        path = self.dump([bar()], DAILY)
        with patch.object(service, "publish", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            service.import_dump(self.db, path)
        job = self.db.sql("select import_id from import_jobs").fetchone()[0]
        self.db.execute(f"update stage_{job} set volume=100")
        with self.assertRaisesRegex(ValueError, "Checkpoint data mismatch"):
            service.import_dump(self.db, path)

    def test_in_file_conflict(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.load([bar(), bar(price=11.)])
        self.assertEqual(self.db.sql("select conflict_count,status from import_jobs").fetchone(), (1, "blocked"))
        self.assertEqual(self.db.sql("select fields from import_conflicts").fetchone(), ("within_file",))

    def test_lossy_integer(self):
        with self.assertRaisesRegex(ValueError, "anomalies"):
            self.load([bar() | {"volume": 2**53+1}])

    @patch("app.services.data_warehouse.revision.confirm", new=lambda summary: "fixture review")
    @signed_fixture
    def test_authorized_switch(self):
        self.load([bar()])
        self.db.close()
        self.target = self.root / "test.duckdb"
        self.backup = recovery.backup_database(self.target, self.root)
        self.work = recovery.restore_copy(self.backup, self.root / "work.duckdb")
        self.path = self.dump([bar(price=11.)], DAILY)
        with connect(self.work) as db:
            service.import_dump(db, self.path, policy="explicit_replace", approval="review-2")
        self.switch()
        with duckdb.connect(str(self.target), read_only=True) as db:
            self.assertEqual(db.sql("select close_price from stock_daily_k").fetchone(), (11.,))

    def test_foreign_manifest(self):
        with self.assertRaisesRegex(ValueError, "source"):
            service.import_dump(self.db, self.dump([bar()], DAILY, source="other"))

    def test_changed_target(self):
        self.prepare()
        with connect(self.target) as db:
            db.execute("insert into stock_universe(thscode) values ('000001.SZ')")
        with self.assertRaisesRegex(ValueError, "SHA256"):
            self.switch()
        self.assertEqual(recovery._counts(self.target)["stock_universe"], 1)

    def test_changed_resume_policy(self):
        path = self.dump([bar()], DAILY)
        with patch.object(service, "publish", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            service.import_dump(self.db, path)
        with self.assertRaisesRegex(ValueError, "policy"):
            service.import_dump(self.db, path, policy="explicit_replace", approval="review")
