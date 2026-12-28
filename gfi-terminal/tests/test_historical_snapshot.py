"""Synthetic multi-batch research snapshot. Never selects a live database."""
import json
from unittest import TestCase

import duckdb

import test_research
from app.services.data_warehouse import research, parquet_reader


class HistoricalSnapshotTests(TestCase):
    setUp = test_research.ResearchTests.setUp
    tearDown = test_research.ResearchTests.tearDown
    dump = test_research.ResearchTests.dump

    def test_multibatch_and_conflicting_followup(self):
        folder = self.root / "synthetic"
        folder.mkdir()
        data = folder / "test.parquet"
        manifest = folder / "manifest.json"
        with duckdb.connect() as db:
            db.execute("""COPY (
                SELECT printf('%06d.SH',600001+i%5000) thscode,
                    'CNY' currency, '1d' AS "interval", 'none' adjusted,
                    1735833600000-(i//5000)*604800000 date_ms,
                    10 open_price, 12 high_price, 9 low_price, 11 close_price,
                    100 volume, 1100 turnover FROM range(100000) t(i)
            ) TO ? (FORMAT PARQUET, ROW_GROUP_SIZE 32768)""", [str(data)])
        manifest.write_text(json.dumps(dict(dump_id=parquet_reader.DAILY, version="test",
            file_name="synthetic/test.parquet", sha256=research.recovery._digest(data),
            row_count=100000, ticker_count=5000)))
        result = research.build(manifest)
        self.assertEqual(result["row_count"], 100000)
        key = result["snapshot_id"]
        path, digest = research._verify(key)
        with duckdb.connect(str(path), read_only=True) as db:
            count, total = db.execute("SELECT count(*), sum(rows_read) FROM import_chunks").fetchone()
            self.assertGreater(count, 1)
            self.assertEqual(total, 100000)
        with self.assertRaisesRegex(ValueError, "Existing data conflict"):
            research.build(self.manifest, parent=key)
        self.assertEqual(research._verify(key)[1], digest)
        with research.serving() as selected:
            self.assertEqual(selected, research.DEFAULT_DB)
