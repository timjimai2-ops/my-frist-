from contextlib import contextmanager
from pathlib import Path

import duckdb

DEFAULT_DB = Path(__file__).resolve().parents[4] / "data" / "warehouse" / "gfi.duckdb"

DDL = """
CREATE TABLE IF NOT EXISTS stock_daily_k (
    thscode VARCHAR, currency VARCHAR NOT NULL CHECK(currency='CNY'),
    "interval" VARCHAR NOT NULL CHECK("interval"='1d'),
    adjusted VARCHAR NOT NULL CHECK(adjusted='none'), date_ms BIGINT,
    open_price DOUBLE NOT NULL, high_price DOUBLE NOT NULL, low_price DOUBLE NOT NULL,
    close_price DOUBLE NOT NULL, volume DOUBLE NOT NULL, turnover DOUBLE NOT NULL,
    source VARCHAR NOT NULL, ingested_at TIMESTAMPTZ NOT NULL, batch_id VARCHAR NOT NULL,
    PRIMARY KEY(thscode,date_ms)
);
CREATE TABLE IF NOT EXISTS stock_adjustment_events (
    thscode VARCHAR, ticker VARCHAR NOT NULL, ex_date_ms BIGINT,
    dividend_per_share DOUBLE, per_share_bonus DOUBLE, allotment_ratio DOUBLE,
    allotment_price DOUBLE, currency VARCHAR NOT NULL CHECK(currency='CNY'),
    batch_id VARCHAR NOT NULL, PRIMARY KEY(thscode,ex_date_ms)
);
CREATE TABLE IF NOT EXISTS stock_universe (
    thscode VARCHAR PRIMARY KEY, ticker VARCHAR, stock_name VARCHAR,
    exchange VARCHAR, asset_type VARCHAR, updated_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS data_import_batches (
    batch_id VARCHAR PRIMARY KEY, dump_id VARCHAR, version VARCHAR,
    downloaded_at TIMESTAMPTZ, row_count BIGINT, ticker_count BIGINT,
    checksum VARCHAR, import_status VARCHAR, staged_rows BIGINT DEFAULT 0,
    UNIQUE(dump_id,version)
);
CREATE TABLE IF NOT EXISTS data_quality_reports (
    report_id VARCHAR PRIMARY KEY, dump_id VARCHAR, checked_at TIMESTAMPTZ,
    completeness DOUBLE, duplicate_count BIGINT, anomaly_count BIGINT,
    status VARCHAR, report JSON
);
ALTER TABLE data_import_batches ADD COLUMN IF NOT EXISTS imported_at TIMESTAMPTZ;
ALTER TABLE data_import_batches ADD COLUMN IF NOT EXISTS source_verification_status VARCHAR;
ALTER TABLE data_import_batches ADD COLUMN IF NOT EXISTS file_integrity_status VARCHAR;
ALTER TABLE data_import_batches ADD COLUMN IF NOT EXISTS official_checksum_status VARCHAR;
ALTER TABLE data_import_batches ADD COLUMN IF NOT EXISTS quality_status VARCHAR;
"""


def connect(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = duckdb.connect(str(path))
    db.execute("SET threads=2; SET preserve_insertion_order=false;")
    db.execute(DDL)
    return db


@contextmanager
def transaction(db):
    db.execute("BEGIN")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
