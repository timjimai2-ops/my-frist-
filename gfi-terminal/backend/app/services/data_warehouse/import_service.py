import hashlib
import json
import re
from datetime import datetime
from uuid import uuid4

import pyarrow.parquet as pq

from ..market.data_timestamp_service import SH, from_ms
from .duckdb_manager import transaction
from .incremental_sync import check_window
from .parquet_reader import BARS, DAILY, EVENTS, RECENT, batches, inspect_file, resolve, verify_hash
from .validation_service import validate


def publish(db, stage, kind, batch_id, report, *, insert_only=False):
    # All identifiers are internal constants or generated hexadecimal IDs.
    target = "stock_adjustment_events" if kind == EVENTS else "stock_daily_k"
    extra = "" if kind == EVENTS else "'Financial-API', current_timestamp,"
    conflict = "" if insert_only else ("OR IGNORE" if kind == DAILY else "OR REPLACE")
    distinct = "DISTINCT" if report["duplicate_count"] else ""
    db.execute(f"""
        INSERT {conflict} INTO {target}
        SELECT {distinct} *, {extra} ? FROM {stage}
    """, [batch_id])
    db.execute("""UPDATE data_import_batches SET import_status='committed',
               imported_at=current_timestamp, quality_status=? WHERE batch_id=?""",
               [report["status"], batch_id])
    db.execute("""
        INSERT INTO data_quality_reports VALUES (?, ?, current_timestamp, ?, ?, 0, ?, ?)
    """, [batch_id, kind, report.get("completeness"), report["duplicate_count"],
          report["status"], json.dumps(report)])
    db.execute(f"DROP TABLE {stage}")


def import_dump(db, manifest, *, calendar=None, batch_size=65536, downloaded_at=None):
    if not 1 <= batch_size <= 65536:
        raise ValueError("Invalid batch size")
    file, kind, version, checksum, info, meta = resolve(manifest)
    row = db.execute("""
        SELECT batch_id, checksum, staged_rows, import_status, ticker_count
        FROM data_import_batches WHERE dump_id=? AND version=?
    """, [kind, version]).fetchone()
    if row:
        batch_id, old_checksum, offset, status, tickers = row
        if (old_checksum != checksum or tickers != meta["ticker_count"]
                or not re.fullmatch("[0-9a-f]{32}", batch_id)):
            raise ValueError("Version or checkpoint changed")
        if status == "committed":
            return json.loads(db.execute("SELECT report FROM data_quality_reports WHERE report_id=?",
                                         [batch_id]).fetchone()[0])
    else:
        batch_id, offset = uuid4().hex, 0
        db.execute("""
            INSERT INTO data_import_batches (batch_id, dump_id, version, downloaded_at,
                row_count, ticker_count, checksum, import_status, staged_rows)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'staging', 0)
        """, [batch_id, kind, version, downloaded_at, info["rows"], meta["ticker_count"], checksum])

    stage = "stage_" + batch_id
    if offset and db.execute(f"SELECT count(*) FROM {stage}").fetchone()[0] != offset:
        raise ValueError("Inconsistent checkpoint")
    for chunk in batches(file, info["columns"], offset, batch_size):
        db.register("input_chunk", chunk)
        try:
            with transaction(db):
                db.execute(f"CREATE TABLE IF NOT EXISTS {stage} AS SELECT * FROM input_chunk LIMIT 0")
                db.execute(f"INSERT INTO {stage} SELECT * FROM input_chunk")
                db.execute("""
                    UPDATE data_import_batches SET staged_rows=staged_rows+? WHERE batch_id=?
                """, [len(chunk), batch_id])
        finally:
            db.unregister("input_chunk")

    verify_hash(file, checksum)
    with transaction(db):
        report = validate(db, stage, kind, meta)
        # A valid artifact alone does not prove whole-market coverage.
        report.update(batch_id=batch_id, dump_id=kind, version=version, resumed_rows=offset,
                      status="partial", import_status="committed")
        if kind == RECENT:
            report.update(check_window(db, stage, calendar))
        publish(db, stage, kind, batch_id, report)
    return report


def import_confirmed_recent(db, file, *, checksum, rows, tickers, calendar):
    """Explicit operator approval only. The expected digest comes from prior local review."""
    verify_hash(file, checksum)
    info = inspect_file(file)
    if info["columns"] != BARS or info["rows"] != rows or not rows or not tickers:
        raise ValueError("Unexpected recent daily file")
    schema = pq.read_schema(file).remove_metadata().serialize().to_pybytes()
    batch_id = uuid4().hex
    with transaction(db):
        if db.execute("SELECT 1 FROM data_import_batches WHERE checksum=?", [checksum]).fetchone():
            raise ValueError("File already imported")
        micros = db.sql("SELECT epoch_us(current_timestamp)").fetchone()[0]
        imported = datetime.fromtimestamp(micros / 1_000_000, SH)
        manifest = dict(
            manifest_type="local_operator", file_name=file.name, file_size=info["bytes"],
            dump_id=RECENT, batch_id=batch_id, version=None, downloaded_at=None,
            imported_at=imported.isoformat(), row_count=rows, ticker_count=tickers,
            source="同花顺 Financial-API Market Dumps（用户从官方页面下载）",
            source_verification_status="operator_confirmed", file_integrity_status="local_hash_verified",
            official_checksum_status="unavailable", sha256=checksum,
            schema_sha256=hashlib.sha256(schema).hexdigest(),
            adjusted="none", currency="CNY", interval="1d", quality_status="partial",
        )
        db.execute("""CREATE TEMP TABLE confirmed_rows AS SELECT * EXCLUDE
                   (source, ingested_at, batch_id) FROM stock_daily_k LIMIT 0""")
        for chunk in batches(file, BARS, 0, 4096):
            db.register("input_chunk", chunk)
            try:
                db.execute("INSERT INTO confirmed_rows BY NAME SELECT * FROM input_chunk")
            finally:
                db.unregister("input_chunk")
        report = validate(db, "confirmed_rows", RECENT, manifest)
        if report["duplicate_count"]:
            raise ValueError("Duplicate daily keys")
        if db.sql("""SELECT 1 FROM confirmed_rows JOIN stock_daily_k
                     USING (thscode,date_ms) LIMIT 1""").fetchone():
            raise ValueError("Conflict with existing daily keys")
        report.update(check_window(db, "confirmed_rows", calendar))
        if report["observed_days"] != sorted(calendar):
            raise ValueError("Unexpected trading calendar")
        manifest.update(start_date=from_ms(report["first_ms"]).date().isoformat(),
                        end_date=from_ms(report["last_ms"]).date().isoformat())
        report.update(batch_id=batch_id, dump_id=RECENT, manifest=manifest,
                      status="partial", import_status="committed")
        db.execute("""INSERT INTO data_import_batches
            (batch_id,dump_id,row_count,ticker_count,checksum,staged_rows,
             source_verification_status,file_integrity_status,official_checksum_status)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            [batch_id, RECENT, rows, tickers, checksum, rows, manifest["source_verification_status"],
             manifest["file_integrity_status"], manifest["official_checksum_status"]])
        publish(db, "confirmed_rows", RECENT, batch_id, report, insert_only=True)
        verify_hash(file, checksum)
    return report
