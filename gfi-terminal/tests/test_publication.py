import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import duckdb
from approval_fixture import signed_fixture
import test_warehouse as fixtures
from app.services.data_warehouse import revision, import_service
import test_import_safety as safety
from app.services.data_warehouse import duckdb_manager as manager, maintenance, recovery, schema_manifest

BACKEND = Path(__file__).resolve().parents[1] / "backend"


class PublicationTests(unittest.TestCase):
    setUp = fixtures.WarehouseTests.setUp
    dump = fixtures.WarehouseTests.dump
    load = safety.SafetyTests.load
    prepare = safety.SafetyTests.prepare
    switch = safety.SafetyTests.switch

    def rejected(self, sql):
        self.prepare()
        with manager.connect(self.work) as db:
            db.execute(sql)
        with self.assertRaises(ValueError):
            self.switch()
        self.assertEqual(self.target.read_bytes(), self.backup.read_bytes())

    def test_extra_namespace(self):
        self.rejected("CREATE SCHEMA unlisted; CREATE TABLE unlisted.k(x int)")

    def test_extra_macro(self):
        self.rejected("create macro unlisted(x) as x+1")

    def test_extra_sequence(self):
        self.rejected("create sequence unlisted")

    def test_progress(self):
        self.rejected("update import_jobs set processed_rows=0,current_batch=75 where last_position=2")

    def test_batch(self):
        self.rejected("update data_import_batches set row_count=999 where version='2'")

    def test_empty_report(self):
        self.rejected("update data_quality_reports set report='{}' where report_id in (select batch_id from data_import_batches where version='2')")

    def test_missing_log(self):
        self.prepare()
        self.switch()
        maintenance.journal(self.root).unlink()
        with self.assertRaises(RuntimeError):
            manager.connect(self.work).close()

    def test_false_commit(self):
        self.prepare()
        self.switch()
        log = maintenance.journal(self.root)
        entry = json.loads(log.read_text())
        entry["history"] = ["PREPARED", "COMMITTED"]
        log.write_text(json.dumps(entry))
        with self.assertRaises(RuntimeError):
            manager.connect(self.work).close()

    def test_report_deleted(self):
        self.rejected("delete from data_quality_reports where report_id in (select batch_id from data_import_batches where version='2')")

    def test_false_conflict(self):
        self.rejected("""insert into import_conflicts (import_id, decision)
                     select batch_id,'replaced' from data_import_batches where version='2'""")

    def test_task_status(self):
        self.rejected("update import_jobs set status='staging' where last_position=2")

    def test_contract_immutable(self):
        contract = schema_manifest.contract(False)
        contract['columns'].clear()
        self.assertTrue(schema_manifest.contract(False)['columns'])

    def test_unprovisioned(self):
        from app.services.data_warehouse import publisher
        self.prepare()
        with self.assertRaises(PermissionError):
            publisher.release(self.target, self.work, self.path)

    def test_terminal_db_modified(self):
        self.prepare()
        self.switch()
        with duckdb.connect(str(self.target)) as db:
            db.execute("insert into stock_universe(thscode) values ('000001.SZ')")
        self.assertEqual(maintenance.state(self.root)["state"], "RECOVERY_REQUIRED")
        with self.assertRaises(RuntimeError):
            recovery.recover_pending(self.target)

    def test_external_install(self):
        self.prepare()
        original = recovery.install
        other = self.root / "other.duckdb"
        shutil.copyfile(self.target, other)
        code = """
import sys
from app.services.data_warehouse.maintenance import install
try:
    install(sys.argv[1],sys.argv[2])
except PermissionError:
    sys.exit(73)
"""
        def attempt(source, target):
            child = subprocess.run([sys.executable, "-B", "-c", code, other, target],
                                   cwd=BACKEND, timeout=30)
            self.assertEqual(child.returncode, 73)
            original(source, target)

        with patch.object(recovery, "install", attempt):
            self.switch()
        self.assertTrue(other.exists())

    @unittest.skipUnless(os.name == "nt", "requires NTFS")
    def test_real_ntfs_denials(self):
        self.prepare()
        self.switch()
        # The caller owns this disposable subtree. Exercise enforced DACL denials
        # under the same SID; do not infer service-account isolation from this.
        folder = self.root / "acl"
        folder.mkdir()
        db = folder / "sealed.duckdb"
        log = folder / "release.json"
        shutil.copyfile(self.target, db)
        shutil.copyfile(maintenance.journal(self.root), log)
        src = self.root / "incoming.duckdb"
        shutil.copyfile(self.target, src)
        sid = subprocess.check_output(["pwsh", "-NoProfile", "-Command",
                    "[Security.Principal.WindowsIdentity]::GetCurrent().User.Value"], text=True).strip()
        child = """
import os,sys
from pathlib import Path
import duckdb
p,j,src=map(Path,sys.argv[1:])
with duckdb.connect(str(p),read_only=True) as db:
    assert db.sql('select count(*) from stock_daily_k').fetchone()==(2,)
for action in (lambda:p.rename(p.with_suffix('.changed')),p.unlink,lambda:os.replace(src,p),
               lambda:j.write_bytes(b'changed'),lambda:p.open('ab'),lambda:(p.parent/'new').touch()):
    try: action()
    except PermissionError: continue
    raise AssertionError('DACL did not prevent modification')
"""
        try:
            subprocess.run(["icacls", folder, "/deny", f"*{sid}:(OI)(CI)(DE,DC,WD,AD,WEA,WA)"],
                           stdout=subprocess.PIPE, check=True)
            subprocess.run([sys.executable, "-B", "-c", child, db, log, src], check=True, timeout=30)
        finally:
            subprocess.run(["icacls", folder, "/remove:d", "*"+sid], stdout=subprocess.PIPE, check=True)
        self.assertEqual(self.target.read_bytes(), db.read_bytes())
        self.assertEqual(log.read_bytes(), maintenance.journal(self.root).read_bytes())

    def revised(self):
        self.load([fixtures.bar()])
        self.db.close()
        self.target = self.root / "test.duckdb"
        self.backup = recovery.backup_database(self.target, self.root)
        self.work = recovery.restore_copy(self.backup, self.root / "candidate.duckdb")
        self.path = self.dump([fixtures.bar(price=11.)], fixtures.DAILY)
        with manager.connect(self.work) as db, patch.object(revision, "confirm", return_value="reviewed"):
            import_service.import_dump(db, self.path, policy="explicit_replace", approval="Audit-14")

    @signed_fixture
    def test_approver_changed(self):
        self.revised()
        with manager.connect(self.work) as db:
            db.execute("update revision_approvals set operator_name='another'")
        with self.assertRaises(ValueError):
            self.switch()

    @signed_fixture
    def test_reason_changed(self):
        self.revised()
        with manager.connect(self.work) as db:
            db.execute("update revision_approvals set reason='other'")
        with self.assertRaises(ValueError):
            self.switch()

    @signed_fixture
    def test_conflict_decision(self):
        self.revised()
        with manager.connect(self.work) as db:
            db.execute("update import_conflicts set decision='ignore'")
        with self.assertRaises(ValueError):
            self.switch()

    @signed_fixture
    def test_replay_after_rollback(self):
        self.revised()
        original = recovery._verify
        def fail(path, meta):
            if path == self.target and meta["counts"]["revision_approvals"] == 1:
                raise RuntimeError("Injected failure")
            original(path, meta)
        with patch.object(recovery, "_verify", fail), self.assertRaisesRegex(RuntimeError, "Injected"):
            self.switch()
        with self.assertRaises(FileExistsError):
            self.switch()
        self.assertEqual(self.target.read_bytes(), self.backup.read_bytes())

    @signed_fixture
    def test_forged_signature(self):
        with patch.object(revision, "signature_for", return_value="Zm9yZ2Vk"), self.assertRaisesRegex(ValueError,"signature"):
            self.revised()
        self.assertEqual(recovery._counts(self.work)["revision_approvals"], 0)

    def test_no_local_self_approval(self):
        with self.assertRaisesRegex(ValueError,"trust anchor"):
            self.revised()

    def test_kill_recovery(self):
        self.prepare()
        code = """
from app.services.data_warehouse import recovery as r
from pathlib import Path
import sys,time
stop=sys.argv[1]
original=r._record
def step(directory,entry,state):
    original(directory,entry,state)
    if state==stop:
        print('READY',flush=True)
        time.sleep(30)
r._record=step
if stop=='ROLLBACK_STARTED':r.recover_pending(Path(sys.argv[2]))
else:r.replace_verified(*map(Path,sys.argv[2:]))
"""
        for step in ("NEW_DATABASE_INSTALLED", "ROLLBACK_STARTED"):
            with subprocess.Popen([sys.executable,"-B","-c",code,step,self.target,self.work,
                                   self.backup,self.path],cwd=BACKEND,stdout=subprocess.PIPE) as process:
                try:
                    self.assertEqual(process.stdout.readline().strip(), b"READY")
                finally:
                    process.kill()
                    process.wait(timeout=15)
            with self.assertRaises(RuntimeError):
                maintenance.require_ready(self.root)
        recovery.recover_pending(self.target)
        recovery.recover_pending(self.target)
        self.assertEqual(maintenance.require_ready(self.root)["state"],"ROLLED_BACK")
        self.assertEqual(self.target.read_bytes(),self.backup.read_bytes())

    def test_resealed_false_terminal(self):
        self.prepare()
        self.switch()
        log = maintenance.journal(self.root)
        entry = json.loads(log.read_text())
        entry["history"] = ["PREPARED", "ROLLBACK_STARTED", "ROLLED_BACK"]
        entry["state"] = "ROLLED_BACK"
        entry["old"] = entry["new"]
        entry["checksum"] = maintenance.seal(entry)
        log.write_text(json.dumps(entry))
        self.assertEqual(maintenance.state(self.root)["state"], "RECOVERY_REQUIRED")
        with self.assertRaises(RuntimeError):
            recovery.recover_pending(self.target)

    def test_stage_progress(self):
        original = import_service._stage
        def disturb(*args):
            original(*args)
            self.db.execute("update import_jobs set processed_rows=0, current_batch=80")
        with patch.object(import_service, "_stage", disturb), self.assertRaisesRegex(ValueError, "progress"):
            self.load([fixtures.bar()])
        self.assertEqual(self.db.execute("select count(*) from stock_daily_k").fetchone(), (0,))

    def test_unapproved_view(self):
        self.rejected("create view shadow as select 1 as x")

    @signed_fixture
    def test_signed_reason_is_independently_verified(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self.revised()
        wrong = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        with patch.object(revision, "APPROVERS", {"isolated-test-reviewer": wrong}):
            with self.assertRaisesRegex(ValueError, "signature"):
                self.switch()
