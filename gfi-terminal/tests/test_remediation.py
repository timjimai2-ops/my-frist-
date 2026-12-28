from approval_fixture import signed_fixture
import os
import stat
from pathlib import Path
from types import SimpleNamespace
import shutil
import subprocess
import sys
import unittest
from decimal import Decimal
from unittest.mock import patch

import duckdb

import test_import_safety as safety
import test_warehouse as fixtures
from test_warehouse import bar, DAILY, START
from app.services.data_warehouse import duckdb_manager as manager, recovery, import_service as service


BACKEND = Path(__file__).resolve().parents[1] / "backend"


class RemediationTests(unittest.TestCase):
    setUp = fixtures.WarehouseTests.setUp
    dump = fixtures.WarehouseTests.dump
    load = safety.SafetyTests.load
    prepare = safety.SafetyTests.prepare
    switch = safety.SafetyTests.switch

    def test_sealed_inputs(self):
        self.prepare()
        original = recovery.install

        def switch(source, target):
            for item in (self.path, self.path.with_name("data.parquet")):
                with self.assertRaises(PermissionError):
                    with item.open("ab") as stream:
                        stream.write(b"changed")
            original(source, target)

        with patch.object(recovery, "install", switch):
            self.switch()

    def test_candidate_chunk_digest(self):
        self.prepare()
        with manager.connect(self.work) as db:
            db.execute("""update import_chunks set content_sha256='invalid'
                          where import_id in (select batch_id from data_import_batches where version='2')""")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.switch()
        self.assertEqual(self.target.read_bytes(), self.backup.read_bytes())

    def test_no_constraints(self):
        self.prepare()
        with manager.connect(self.work) as db:
            db.execute("""CREATE TABLE altered AS FROM stock_daily_k;
                        DROP TABLE stock_daily_k; ALTER TABLE altered RENAME TO stock_daily_k""")
        with self.assertRaises(ValueError):
            self.switch()

    def test_first_stage(self):
        for field in ("turnover", "high_price"):
            path = self.dump([bar()], DAILY)
            original = service.verify_hash

            def tamper(*args):
                original(*args)
                job = self.db.sql("select batch_id from data_import_batches where import_status='staging'").fetchone()[0]
                self.db.execute(f"update stage_{job} set {field}=123")

            with patch.object(service, "verify_hash", tamper), self.assertRaises(ValueError):
                service.import_dump(self.db, path)
            self.assertEqual(self.db.sql("select count(*) from stock_daily_k").fetchone(), (0,))

    def test_operator_precision(self):
        path = self.dump([bar() | {"volume": 2**53+1}])
        file = path.with_name("data.parquet")
        with self.assertRaises(ValueError):
            service.import_confirmed_recent(self.db, file, checksum=recovery._digest(file),
                                            rows=1, tickers=1, calendar=[START])

    def test_schema_drift(self):
        for sql in ("drop table stock_universe", "alter table stock_universe alter ticker type bigint",
                    "alter table stock_universe rename ticker to other",
                    "alter table stock_universe alter ticker set not null"):
            with self.subTest(sql=sql):
                baseline = self.root / "contract.duckdb"
                with manager.connect(baseline) as db:
                    before = recovery.schema_manifest.snapshot(db)
                    db.execute("begin")
                    db.execute(sql)
                    with self.assertRaises(ValueError):
                        recovery.schema_manifest.validate(recovery.schema_manifest.snapshot(db), before)
                    db.execute("rollback")

    def test_dropped_index(self):
        self.db.execute("create index by_day on stock_daily_k(date_ms)")
        self.prepare()
        with manager.connect(self.work) as db:
            db.execute("drop index by_day")
        with self.assertRaisesRegex(ValueError, "Index"):
            self.switch()

    def test_decimal_and_integer(self):
        for field in ("volume", "turnover"):
            for value in [2**53+1, Decimal("0.1")]:
                with self.assertRaises(ValueError):
                    self.load([bar() | {field: value}])
        self.load([bar() | {"volume": 2**53+2, "turnover": Decimal("10.25")}])
        self.assertEqual(self.db.sql("select volume::bigint, turnover from stock_daily_k").fetchone(),
                         (2**53+2, 10.25))

    def test_chunk_ledger(self):
        path = self.dump([bar(), bar(3)], DAILY)
        with patch.object(service, "publish", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            service.import_dump(self.db, path)
        self.db.execute("update import_chunks set content_sha256='changed' where batch_no=1")
        with self.assertRaisesRegex(ValueError, "digest"):
            service.import_dump(self.db, path)

    def test_no_unattended_revisions(self):
        self.load([bar()])
        for ref in (".", "__", "-.", " ", "review-1"):
            with patch.object(sys.stdin, "isatty", return_value=False), self.assertRaises(ValueError):
                self.load([bar(price=11.)], policy="explicit_replace", approval=ref)
        self.assertEqual(self.db.sql("select close_price from stock_daily_k").fetchone(), (10.,))

    def test_invalid_review_number(self):
        for ref in ("...", "", "--", "  ", "ticket?"):
            with patch.object(service.revision, "confirm", return_value="reviewed") as prompt:
                with self.assertRaises(ValueError):
                    self.load([bar()], policy="explicit_replace", approval=ref)
                prompt.assert_not_called()

    @signed_fixture
    def test_reuse_and_binding(self):
        self.load([bar()])
        with patch.object(service.revision, "confirm", return_value="correct source"):
            self.load([bar(price=11.)], policy="explicit_replace", approval="audit-123")
            with self.assertRaisesRegex(ValueError, "consumed"):
                self.load([bar(price=12.)], policy="explicit_replace", approval="audit-123")
        args = self.db.sql("select import_id,source_file_sha256,target_database_sha256 from revision_approvals").fetchone()
        service.revision.verify(self.db, *args)
        for changed in ((args[0], "wrong", args[2]), (args[0], args[1], "wrong")):
            with self.assertRaises(ValueError):
                service.revision.verify(self.db, *changed)
        self.db.execute("update import_conflicts set fields='changed'")
        with self.assertRaises(ValueError):
            service.revision.verify(self.db, *args)

    @signed_fixture
    def test_source_changed_during_confirmation(self):
        self.load([bar()])
        path = self.dump([bar(price=11.)], DAILY)

        def change(summary):
            path.with_name("data.parquet").write_bytes(b"changed")
            return "approved"

        with patch.object(service.revision, "confirm", change), self.assertRaisesRegex(ValueError, "SHA256"):
            service.import_dump(self.db, path, policy="explicit_replace", approval="audit-234")
        self.assertEqual(self.db.sql("select count(*) from revision_approvals").fetchone(), (0,))
        self.assertEqual(self.db.sql("select close_price from stock_daily_k").fetchone(), (10.,))

    def test_archive_failure(self):
        self.load([bar()])
        self.db.execute("create unique index force_failure on import_conflicts(thscode)")
        self.db.execute("insert into import_conflicts(thscode) values ('600001.SH')")
        with patch.object(service.revision, "confirm", return_value="approved"), self.assertRaises(duckdb.ConstraintException):
            self.load([bar(price=11.)], policy="explicit_replace", approval="audit-345")
        self.assertEqual(self.db.sql("select close_price from stock_daily_k").fetchone(), (10.,))
        self.assertEqual(self.db.sql("select count(*) from revision_approvals").fetchone(), (0,))

    def test_restore_disk_failure(self):
        self.prepare()
        dest = self.root / "retry.duckdb"

        def full(src, dst):
            dst.write(src.read(1024))
            raise OSError(28, "disk full")

        with patch.object(shutil, "copyfileobj", full), self.assertRaises(OSError):
            recovery.restore_copy(self.backup, dest)
        self.assertFalse(dest.exists())
        recovery.restore_copy(self.backup, dest)
        self.assertEqual(recovery._digest(dest), recovery._digest(self.target))

    def test_disk_full_after_swap(self):
        self.prepare()
        original = recovery._verify
        copy = shutil.copyfileobj
        installed = False

        def check(path, meta):
            nonlocal installed
            if path == self.target and meta["counts"]["stock_daily_k"] == 2:
                installed = True
                raise RuntimeError("post check")
            original(path, meta)

        def maybe_full(src, dst):
            if installed:
                raise OSError(28, "full")
            copy(src, dst)

        with patch.object(recovery, "_verify", check), patch.object(shutil, "copyfileobj", maybe_full):
            with self.assertRaisesRegex(RuntimeError, "post check"):
                self.switch()
        self.assertTrue(installed)
        self.assertEqual(recovery.state(self.root)["state"], "ROLLED_BACK")
        self.assertEqual(self.backup.read_bytes(), self.target.read_bytes())

    def test_locked_by_other_process(self):
        self.prepare()
        code = """
import sys
from app.services.data_warehouse.duckdb_manager import connect
with connect(sys.argv[1]):
    print('open', flush=True)
    sys.stdin.readline()
"""
        with subprocess.Popen([sys.executable, "-B", "-c", code, self.target],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=BACKEND) as proc:
            try:
                self.assertEqual(proc.stdout.readline().strip(), b"open")
                with self.assertRaises(OSError):
                    self.switch()
            finally:
                proc.communicate(input=b"stop\n", timeout=20)
        self.assertEqual(self.backup.read_bytes(), self.target.read_bytes())

    def test_native_and_managed_writers(self):
        self.prepare()
        original = recovery.install
        code = """
import duckdb,sys
from app.services.data_warehouse.duckdb_manager import connect
for factory in (connect, duckdb.connect):
    try:
        with factory(sys.argv[1]) as db:
            db.execute("insert into stock_universe(thscode) values ('000001.SZ')")
    except (OSError, RuntimeError, duckdb.IOException):
        continue
    raise AssertionError('Unexpected commit')
"""
        phases = []

        def attempt(source, target):
            for where in ("before", "after"):
                if where == "after":
                    original(source, target)
                subprocess.run([sys.executable, "-B", "-c", code, target], check=True, timeout=20, cwd=BACKEND)
                phases.append(where)

        with patch.object(recovery, "install", attempt):
            self.switch()
        self.assertEqual(phases, ["before", "after"])
        self.assertEqual(recovery._counts(self.target)["stock_universe"], 0)
        self.assertEqual(recovery.state(self.root)["state"], "COMMITTED")

    def test_pending_crash(self):
        self.prepare()
        code = """
import os,sys
from pathlib import Path
from app.services.data_warehouse import recovery as r
original = r._record
def cut(folder, entry, state):
    original(folder, entry, state)
    if state == sys.argv[1]:
        os._exit(51)
r._record = cut
if sys.argv[1]=='ROLLBACK_STARTED':
    r.recover_pending(Path(sys.argv[2]))
else:
    r.replace_verified(*(Path(arg) for arg in sys.argv[2:]))
"""
        for stage in ("NEW_DATABASE_INSTALLED", "ROLLBACK_STARTED"):
            process = subprocess.run([sys.executable, "-B", "-c", code, stage, self.target, self.work,
                                      self.backup, self.path], timeout=30, cwd=BACKEND)
            self.assertEqual(process.returncode, 51)
            with self.assertRaises(RuntimeError):
                manager.connect(self.target)
        recovery.recover_pending(self.target)
        recovery.recover_pending(self.target)
        self.assertEqual(recovery.state(self.root)["state"], "ROLLED_BACK")
        self.assertEqual(self.target.read_bytes(), self.backup.read_bytes())

    def test_recovery_required(self):
        self.prepare()
        install = recovery.install

        def interrupted(source, target):
            if source == self.work:
                install(source, target)
            raise PermissionError("interrupted")

        with patch.object(recovery, "install", interrupted), self.assertRaises(PermissionError):
            self.switch()
        self.assertEqual(recovery.state(self.root)["state"], "RECOVERY_REQUIRED")
        with self.assertRaises(RuntimeError):
            manager.connect(self.target)
        recovery.recover_pending(self.target)
        self.assertEqual(self.target.read_bytes(), self.backup.read_bytes())

    def test_relative_case_and_hard_links(self):
        path = self.root / "test.duckdb"
        self.db.close()
        hard = self.root / "link.duckdb"
        hard.hardlink_to(path)
        with patch.object(manager, "DEFAULT_DB", path):
            for alias in (hard, path.with_name("TEST.DUCKDB"), self.root / ".." / self.root.name / path.name):
                with self.assertRaises(ValueError):
                    manager.require_work_path(alias)

    def test_file_symlink(self):
        link = self.root / "alias.duckdb"
        try:
            link.symlink_to(self.root / "test.duckdb")
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows did not grant symbolic link creation")
            raise
        with self.assertRaises(ValueError):
            manager.connect(link)

    def test_junction(self):
        directory = self.root / "db"
        directory.mkdir()
        alias = self.root / "alias"
        subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command",
                        "$null=New-Item -ItemType Junction -Path $env:TEST_ALIAS -Target $env:TEST_DIRECTORY"],
                       env=dict(os.environ, TEST_ALIAS=str(alias), TEST_DIRECTORY=str(directory)),
                       check=True, timeout=20)
        with self.assertRaises(ValueError):
            manager.connect(alias / "candidate.duckdb")

    def test_open_reader_refuses_swap(self):
        self.prepare()
        with self.target.open("rb"), self.assertRaises(PermissionError):
            self.switch()
        self.assertEqual(self.target.read_bytes(), self.backup.read_bytes())

    def test_journal_full_during_recovery(self):
        self.prepare()
        original = recovery._record

        def full(folder, entry, state):
            if state in ("PREPARED", "BACKUP_VERIFIED", "OLD_DATABASE_PRESERVED", "SWAP_STARTED"):
                return original(folder, entry, state)
            raise OSError(28, "journal full")

        with patch.object(recovery, "_record", full), self.assertRaises(OSError):
            self.switch()
        self.assertEqual(self.target.read_bytes(), self.backup.read_bytes())
        self.assertEqual(recovery.state(self.root)["state"], "SWAP_STARTED")
        with self.assertRaises(RuntimeError):
            manager.connect(self.target)
        recovery.recover_pending(self.target)
        self.assertEqual(recovery.state(self.root)["state"], "ROLLED_BACK")

    def test_version_mismatch(self):
        self.prepare()
        with manager.connect(self.work) as db:
            db.execute("delete from warehouse_schema")
        with self.assertRaisesRegex(ValueError, "schema version"):
            self.switch()

    def test_missing_table(self):
        self.prepare()
        with manager.connect(self.work) as db:
            db.execute("drop table stock_universe")
        with self.assertRaisesRegex(ValueError, "Schema"):
            self.switch()

    @signed_fixture
    def test_expired_approval_and_source_change(self):
        self.load([bar()])
        with patch.object(service.revision, "confirm", return_value="reviewed"):
            self.load([bar(price=11.)], policy="explicit_replace", approval="review-12")
        args = self.db.sql("select import_id,source_file_sha256,target_database_sha256 from revision_approvals").fetchone()
        self.db.execute("""UPDATE revision_approvals SET authorized_at=now()-interval '2 hours',
                         used_at=now()-interval '2 hours', expires_at=now()-interval '1 hour'""")
        with self.assertRaises(ValueError):
            service.revision.verify(self.db, *args)

    def test_human_must_confirm_digest(self):
        with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True), \
                patch("builtins.print"), patch("builtins.input", side_effect=["confirmed", "yes"]):
            with self.assertRaisesRegex(ValueError, "not confirmed"):
                service.revision.confirm({"conflict_manifest_sha256": "fixture"})

    def test_reparse_attribute(self):
        # Deterministic branch test in addition to real Windows link fixtures.
        link = self.root / "test.duckdb"
        original = Path.lstat

        def flagged(path):
            if path == link:
                return SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return original(path)

        with patch.object(Path, "lstat", flagged), self.assertRaisesRegex(ValueError, "reparse"):
            manager.require_work_path(link)
