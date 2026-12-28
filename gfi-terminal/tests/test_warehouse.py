from approval_fixture import signed_fixture
import hashlib
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

from app.services.data_warehouse.duckdb_manager import connect
from app.services.data_warehouse.adjustment_service import reference_ratio
from app.services.data_warehouse import import_service
from app.services.data_warehouse.import_service import import_dump
from app.services.data_warehouse.parquet_reader import DAILY, RECENT, EVENTS, inspect_file

DAY = 86400000
START = 1735833600000


def bar(day=0, price=10.0, code="600001.SH"):
    return dict(thscode=code, currency="CNY", interval="1d", adjusted="none",
                date_ms=START + DAY * day, open_price=price, high_price=price,
                low_price=price, close_price=price, volume=10, turnover=10 * price)


def event():
    return dict(thscode="600001.SH", ticker="600001", currency="CNY", ex_date_ms=START,
                dividend_per_share=0.2, per_share_bonus=0.0, allotment_ratio=0.0,
                allotment_price=0.0)


class WarehouseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = connect(self.root / "test.duckdb")
        self.addCleanup(self.db.close)

    def dump(self, rows, kind=RECENT, **changes):
        version = str(len(list(self.root.glob("v*"))) + 1)
        folder = self.root / ("v" + version)
        folder.mkdir()
        file = folder / "data.parquet"
        pq.write_table(pa.Table.from_pylist(rows), file, row_group_size=1)
        meta = dict(dump_id=kind, version=version,
                    file_name=file.relative_to(self.root).as_posix(),
                    sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
                    row_count=len(rows), ticker_count=len({r["thscode"] for r in rows}))
        path = folder / "manifest.json"
        path.write_text(json.dumps(meta | changes), encoding="utf8")
        return path

    def test_schema(self):
        with self.assertRaises(ValueError):
            inspect_file(self.dump([{"thscode": "bad"}]).with_name("data.parquet"))

    def test_manifest(self):
        for kw in (dict(file_name="../data.parquet"), dict(row_count=5),
                   dict(mode="FULL"), dict(adjusted="forward")):
            with self.assertRaises(ValueError):
                import_dump(self.db, self.dump([bar()], **kw))

    def test_checksum(self):
        with self.assertRaisesRegex(ValueError, "SHA256"):
            import_dump(self.db, self.dump([bar()], sha256="0"*64))

    def test_duplicates(self):
        manifest = self.dump([bar(), bar()])
        result = import_dump(self.db, manifest, batch_size=1)
        self.assertEqual(result["duplicate_count"], 1)
        self.assertEqual(import_dump(self.db, manifest)["batch_id"], result["batch_id"])
        self.assertEqual(self.db.sql("select count(*) from stock_daily_k").fetchone(), (1,))

    @patch("app.services.data_warehouse.revision.confirm", new=lambda summary: "fixture review")
    @signed_fixture
    def test_increment(self):
        import_dump(self.db, self.dump([bar()], DAILY))
        import_dump(self.db, self.dump([bar(0, 11.), bar(3)]),
                    policy="explicit_replace", approval="test-reviewed-correction")
        self.assertEqual(self.db.sql("select close_price, adjusted from stock_daily_k order by date_ms").fetchall(),
                         [(11., "none"), (10., "none")])

    def test_resume(self):
        path = self.dump([bar(), bar(3)])
        with patch("app.services.data_warehouse.import_service.publish", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                import_dump(self.db, path, batch_size=1)
        self.assertEqual(self.db.sql("select count(*) from stock_daily_k").fetchone(), (0,))
        with connect(self.root / "test.duckdb") as db:
            self.assertEqual(import_dump(db, path)["resumed_rows"], 2)

    def test_rollback(self):
        import_dump(self.db, self.dump([bar()], DAILY))
        with self.assertRaises(ValueError):
            import_dump(self.db, self.dump([bar(0, 12.), bar(3), bar(3, 11.)]))
        self.assertEqual(self.db.sql("select close_price from stock_daily_k").fetchall(), [(10.,)])

    def test_events(self):
        import_dump(self.db, self.dump([event()], EVENTS))
        self.assertEqual(self.db.sql("select dividend_per_share from stock_adjustment_events").fetchone(), (0.2,))
        with self.assertRaises(ValueError):
            import_dump(self.db, self.dump([event() | {"allotment_ratio": -1.}], EVENTS))

    def test_coverage(self):
        result = import_dump(self.db, self.dump([bar(), bar(4), bar(3, code="000001.SZ")]),
                             calendar=[START, START+3*DAY, START+4*DAY])
        self.assertEqual(result["coverage"]["600001.SH"]["missing"], [START+3*DAY])
        self.assertEqual(result["coverage"]["000001.SZ"]["count"], 1)
        self.assertEqual(result["status"], "partial")

    def test_reject_adjusted(self):
        with self.assertRaises(ValueError):
            import_dump(self.db, self.dump([bar() | {"adjusted": "forward"}]))

    def test_operator_import(self):
        path = self.dump([bar()])
        checksum = json.loads(path.read_text())["sha256"]
        file = path.with_name("data.parquet")
        with self.assertRaisesRegex(ValueError, "SHA256"):
            import_service.import_confirmed_recent(self.db, file, checksum="0"*64,
                                                   rows=1, tickers=1, calendar=[START])
        report = import_service.import_confirmed_recent(self.db, file, checksum=checksum,
                                                       rows=1, tickers=1, calendar=[START])
        self.assertEqual(report["status"], "partial")
        self.assertEqual(self.db.sql("""
            SELECT version, imported_at IS NOT NULL, source_verification_status,
                   file_integrity_status, official_checksum_status, quality_status
            FROM data_import_batches
        """).fetchone(), (None, True, "operator_confirmed", "local_hash_verified", "unavailable", "partial"))
        with self.assertRaisesRegex(ValueError, "already"):
            import_service.import_confirmed_recent(self.db, file, checksum=checksum,
                                                   rows=1, tickers=1, calendar=[START])

    def test_operator_conflict_rollback(self):
        import_dump(self.db, self.dump([bar()], DAILY))
        path = self.dump([bar(3), bar(0, 11.)])
        checksum = json.loads(path.read_text())["sha256"]
        with self.assertRaisesRegex(ValueError, "existing"):
            import_service.import_confirmed_recent(self.db, path.with_name("data.parquet"),
                                                   checksum=checksum, rows=2, tickers=1,
                                                   calendar=[START, START+3*DAY])
        self.assertEqual(self.db.sql("SELECT close_price FROM stock_daily_k").fetchall(), [(10.,)])
        self.assertEqual(self.db.sql("SELECT count(*) FROM data_import_batches").fetchone(), (1,))

    def test_interrupt_after_first_commit(self):
        path = self.dump([bar(), bar(3)])
        original = import_service.batches

        def interrupted(*args):
            yield next(original(*args))
            raise InterruptedError

        with patch.object(import_service, "batches", interrupted):
            with self.assertRaises(InterruptedError):
                import_dump(self.db, path, batch_size=1)
        self.assertEqual(self.db.sql("SELECT staged_rows FROM data_import_batches").fetchone(), (1,))
        report = import_dump(self.db, path)
        self.assertEqual(report["resumed_rows"], 1)
        self.assertEqual(self.db.sql("SELECT count(*) FROM stock_daily_k").fetchone(), (2,))

    def test_rollback_after_write(self):
        path = self.dump([bar()])
        original = import_service.publish

        def abort(*args):
            original(*args)
            raise RuntimeError

        with patch.object(import_service, "publish", abort):
            with self.assertRaises(RuntimeError):
                import_dump(self.db, path)
        for table in ("stock_daily_k", "data_quality_reports"):
            self.assertEqual(self.db.sql(f"SELECT count(*) FROM {table}").fetchone(), (0,))
        self.assertEqual(import_dump(self.db, path)["resumed_rows"], 1)

    def test_compact_manifest(self):
        path = self.dump([bar()], file_name=None, compact_file={"path": "v1/data.parquet"})
        self.assertEqual(import_dump(self.db, path)["row_count"], 1)

    def test_window_and_missing_symbol(self):
        with self.assertRaises(ValueError):
            import_dump(self.db, self.dump([bar()], coverage_start_date="2025-01-06"))
        import_dump(self.db, self.dump([bar(code="000001.SZ")], DAILY))
        result = import_dump(self.db, self.dump([bar(4)]),
                             calendar=[START, START+3*DAY, START+4*DAY])
        self.assertEqual(result["coverage"]["000001.SZ"]["count"], 0)
        self.assertEqual(result["bridge_gaps"], [START+3*DAY])

    def test_public_reference_examples(self):
        # Issuer example calculations, not vendor-adjusted series.
        for p, d, b, expected in (("46.78", "0.4", 0, "46.38"),
                                  ("227.48", "1.06964", "0.4", "161.72169")):
            price = Decimal(p) * reference_ratio(p, d, b, 0, 0)
            self.assertEqual(price.quantize(Decimal(expected)), Decimal(expected))
        with self.assertRaises(ValueError):
            reference_ratio(20, None, 0, 0, 0)
