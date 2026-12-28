import hashlib
from contextlib import contextmanager
from pathlib import Path

import duckdb

from .maintenance import checked_path, gate, marker

DEFAULT_DB = Path(__file__).resolve().parents[4] / "data" / "warehouse" / "gfi.duckdb"
RESEARCH_ROOT = DEFAULT_DB.parents[1] / "research"

DDL = """
CREATE TABLE IF NOT EXISTS warehouse_schema (
    version INTEGER PRIMARY KEY CHECK(version=3)
);
INSERT INTO warehouse_schema SELECT 3 WHERE NOT EXISTS (SELECT 1 FROM warehouse_schema);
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
CREATE TABLE IF NOT EXISTS import_jobs (
    import_id VARCHAR PRIMARY KEY, source_file_hash VARCHAR, file_size BIGINT,
    policy VARCHAR, approval VARCHAR, processed_rows BIGINT DEFAULT 0,
    committed_rows BIGINT DEFAULT 0, current_batch BIGINT DEFAULT 0,
    last_position BIGINT DEFAULT 0, conflict_count BIGINT DEFAULT 0,
    failure_reason VARCHAR, status VARCHAR DEFAULT 'staging'
);
CREATE TABLE IF NOT EXISTS import_chunks (
    import_id VARCHAR, batch_no BIGINT, rows_read BIGINT, rows_staged BIGINT,
    conflicts BIGINT, elapsed_ms DOUBLE, PRIMARY KEY(import_id,batch_no)
);
ALTER TABLE import_chunks ADD COLUMN IF NOT EXISTS content_sha256 VARCHAR;
CREATE TABLE IF NOT EXISTS revision_approvals (
    approval_id VARCHAR PRIMARY KEY, import_id VARCHAR NOT NULL UNIQUE,
    source_file_sha256 VARCHAR NOT NULL, target_database_sha256 VARCHAR NOT NULL,
    conflict_manifest_sha256 VARCHAR NOT NULL, reason VARCHAR NOT NULL, operator_name VARCHAR NOT NULL,
    authorized_at TIMESTAMPTZ NOT NULL, expires_at TIMESTAMPTZ NOT NULL,
    use_id VARCHAR NOT NULL UNIQUE, used_at TIMESTAMPTZ NOT NULL,
    signature VARCHAR NOT NULL
);
CREATE TABLE IF NOT EXISTS import_conflicts (
    import_id VARCHAR, thscode VARCHAR, day_ms BIGINT, fields VARCHAR,
    old_record JSON, incoming_record JSON, decision VARCHAR,
    recorded_at TIMESTAMPTZ DEFAULT current_timestamp
);
"""


def require_work_path(path):
    path = checked_path(path)
    if (RESEARCH_ROOT / "snapshots") in path.parents or (RESEARCH_ROOT / "backups") in path.parents:
        raise ValueError("Immutable research database")
    if (path == DEFAULT_DB.resolve() or (path.exists() and DEFAULT_DB.exists()
            and path.samefile(DEFAULT_DB)) or (DEFAULT_DB.parent / "backups").resolve() in path.parents
            or path.suffix.lower() in {".bak", ".wal"}):
        raise ValueError("Expected an independent working database")
    return path


class Writer:
    """Hold a shared lease for the connection lifetime, including transactions."""
    def __init__(self, path, *, initialize):
        self.path = require_work_path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if marker(self.path.parent).exists() and marker(self.path.parent).read_text(encoding="utf8") == self.path.name:
            raise RuntimeError("Published databases are immutable")
        self.lease = gate(self.path.parent)
        self.lease.__enter__()
        self.raw = None
        try:
            require_work_path(self.path)
            self.raw = duckdb.connect(str(self.path))
            if initialize:
                self.raw.execute("SET threads=2; SET preserve_insertion_order=false;")
                self.raw.execute(DDL)
        except BaseException:
            self.close()
            raise

    def revision_baseline(self):
        # Windows DuckDB holds an exclusive handle while open.
        self.raw.close()
        try:
            if Path(str(self.path) + ".wal").exists():
                raise ValueError("Unresolved database WAL")
            with self.path.open("rb") as stream:
                return hashlib.file_digest(stream, "sha256").hexdigest()
        finally:
            self.raw = duckdb.connect(str(require_work_path(self.path)))
            self.raw.execute("SET threads=2; SET preserve_insertion_order=false;")

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        if self.lease is not None:
            try:
                if self.raw is not None:
                    self.raw.close()
            finally:
                self.lease.__exit__(None, None, None)
                self.lease = None


def connect(path):
    return Writer(path, initialize=True)


@contextmanager
def transaction(db):
    db.execute("BEGIN")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
