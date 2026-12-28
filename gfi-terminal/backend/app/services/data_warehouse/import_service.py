import hashlib
import json
import re
from datetime import datetime
from time import perf_counter
from uuid import uuid4

import pyarrow.parquet as pq

from ..market.data_timestamp_service import SH, from_ms
from .duckdb_manager import Writer, require_work_path, transaction
from . import revision, reconciliation
from .incremental_sync import check_window
from .parquet_reader import (
    ACTIONS, BARS, EVENTS, RECENT, batches, checked_digest, inspect_file, resolve,
    verify_chunks, verify_hash,
)
from .validation_service import DuplicateConflict, validate


def _check_connection(db):
    if not isinstance(db, Writer):
        raise ValueError("Managed writer required")
    paths = db.sql("SELECT path FROM duckdb_databases() WHERE NOT internal").fetchall()
    if len(paths) != 1:
        raise ValueError("Use a single working database")
    if paths[0][0]:
        require_work_path(paths[0][0])


def _layout(kind):
    if kind == EVENTS:
        return "stock_adjustment_events", "ex_date_ms", ACTIONS
    return "stock_daily_k", "date_ms", BARS


def _fields(kind):
    _, day, columns = _layout(kind)
    expressions = [f"""IF(s."{c}" IS DISTINCT FROM t."{c}", '{c}', NULL)"""
                   for c in columns if c not in ("thscode", day)]
    if kind != EVENTS:
        expressions.append("IF(t.source IS DISTINCT FROM 'Financial-API','source',NULL)")
    return "concat_ws(','," + ",".join(expressions) + ")"


def _compare(db, stage, kind, batch_id, report, policy):
    target, day, _ = _layout(kind)
    incoming = f"(SELECT DISTINCT * FROM {stage})" if report["duplicate_count"] else stage
    join = f"FROM {incoming} s JOIN {target} t USING(thscode,{day})"
    matches, conflicts = db.execute(f"""
        SELECT count(*), count(*) FILTER (WHERE {_fields(kind)} <> '') {join}
    """).fetchone()
    new = report["row_count"] - report["duplicate_count"] - matches
    reason = None
    if conflicts and policy != "explicit_replace":
        reason = "Existing data conflict"
    elif policy == "insert_only" and matches:
        reason = "Existing keys in insert_only"
    elif policy == "verify_existing" and new:
        reason = "Missing keys in verify_existing"
    if conflicts:
        db.execute(f"""
            INSERT INTO import_conflicts
                (import_id,thscode,day_ms,fields,old_record,incoming_record,decision)
            SELECT ?, s.thscode, s.{day}, {_fields(kind)}, to_json(t), to_json(s), ?
            {join} WHERE {_fields(kind)} <> ''
        """, [batch_id, "rejected" if reason else "replaced"])
    report.update(policy=policy, identical_count=matches-conflicts, conflict_count=conflicts,
                  inserted_count=new, replaced_count=conflicts if not reason else 0)
    return reason


def publish(db, stage, kind, batch_id, report, *, insert_only=False):
    _check_connection(db)
    target, day, _ = _layout(kind)
    extra = "" if kind == EVENTS else "'Financial-API' AS source, current_timestamp AS ingested_at,"
    distinct = "DISTINCT" if report["duplicate_count"] else ""
    # Only the importer can authorize revisions, with a matching archived pre-image.
    if report.get("replaced_count"):
        authorized = db.execute("""
            SELECT 1 FROM import_jobs WHERE import_id=? AND policy='explicit_replace'
            AND length(trim(approval))>0 AND status='staging'
        """, [batch_id]).fetchone()
        if not authorized or insert_only:
            raise ValueError("Missing replacement approval")
        revision.verify(db, batch_id, report["source_file_sha256"], report["target_database_sha256"])
        removed = db.execute(f"""
            DELETE FROM {target} t USING import_conflicts c
            WHERE c.import_id=? AND c.decision='replaced' AND t.thscode=c.thscode
              AND t.{day}=c.day_ms AND to_json(t)=c.old_record
        """, [batch_id]).fetchone()[0]
        if removed != report["replaced_count"]:
            raise ValueError("Revision mismatch")
    written = db.execute(f"""
        INSERT INTO {target} BY NAME
        SELECT {distinct} s.*, {extra} ? AS batch_id FROM {stage} s
        ANTI JOIN {target} t USING(thscode,{day})
    """, [batch_id]).fetchone()[0]
    expected = report.get("inserted_count", report["row_count"]) + report.get("replaced_count", 0)
    if written != expected or db.execute(f"""
        SELECT 1 FROM {stage} s LEFT JOIN {target} t USING(thscode,{day})
        WHERE t.thscode IS NULL OR {_fields(kind)} <> '' LIMIT 1
    """).fetchone():
        raise ValueError("Published data mismatch")
    report["written_count"] = written
    db.execute("""UPDATE data_import_batches SET import_status='committed',
               imported_at=current_timestamp, quality_status=? WHERE batch_id=?""",
               [report["status"], batch_id])
    db.execute("""
        INSERT INTO data_quality_reports
        (report_id,dump_id,checked_at,completeness,duplicate_count,anomaly_count,status,report)
        VALUES (?, ?, current_timestamp, ?, ?, 0, ?, ?)
    """, [batch_id, kind, report.get("completeness"), report["duplicate_count"],
          report["status"], json.dumps(report)])
    db.execute(f"DROP TABLE {stage}")


def _reconcile(db, stage, file, info):
    columns = ",".join(f'"{c}"' for c in info["columns"])
    source_types = db.execute("DESCRIBE SELECT * FROM read_parquet(?)", [str(file)]).fetchall()
    stage_types = db.execute(f"DESCRIBE {stage}").fetchall()
    if sorted(row[:2] for row in source_types) != sorted(row[:2] for row in stage_types):
        raise ValueError("Unexpected staging column types")
    # Equal cardinality and multiset containment imply equality including NULLs.
    if db.execute(f"SELECT count(*) FROM {stage}").fetchone()[0] != info["rows"]:
        raise ValueError("Stage count mismatch")
    if db.execute(f"""
        SELECT 1 FROM (SELECT {columns} FROM {stage}
                       EXCEPT ALL SELECT {columns} FROM read_parquet(?)) LIMIT 1
    """, [str(file)]).fetchone():
        raise ValueError("Checkpoint data mismatch")


def _stage(db, file, info, kind, batch_id, offset, size, number):
    stage = "stage_" + batch_id
    target, day, _ = _layout(kind)
    if offset and db.execute(f"SELECT count(*) FROM {stage}").fetchone()[0] != offset:
        raise ValueError("Inconsistent checkpoint")
    start = perf_counter()
    for chunk in batches(file, info["columns"], offset, size):
        digest = checked_digest(chunk)
        number += 1
        db.register("input_chunk", chunk)
        try:
            with transaction(db):
                db.execute(f"CREATE TABLE IF NOT EXISTS {stage} AS SELECT * FROM input_chunk LIMIT 0")
                written = db.execute(f"INSERT INTO {stage} BY NAME SELECT * FROM input_chunk").fetchone()[0]
                conflicts = db.execute(f"""
                    SELECT count(*) FROM input_chunk s JOIN {target} t USING(thscode,{day})
                    WHERE {_fields(kind)} <> ''
                """).fetchone()[0]
                offset += written
                db.execute("UPDATE data_import_batches SET staged_rows=? WHERE batch_id=?", [offset, batch_id])
                db.execute("""UPDATE import_jobs SET processed_rows=?, last_position=?, current_batch=?,
                            conflict_count=conflict_count+? WHERE import_id=?""",
                           [offset, offset, number, conflicts, batch_id])
                db.execute("INSERT INTO import_chunks VALUES (?,?,?,?,?,?,?)",
                           [batch_id, number, len(chunk), written, conflicts, (perf_counter()-start)*1000, digest])
        finally:
            db.unregister("input_chunk")
        start = perf_counter()


def import_dump(db, manifest, *, calendar=None, batch_size=65536, downloaded_at=None,
                policy="reject_conflicts", approval=None):
    _check_connection(db)
    if type(batch_size) is not int or not 1 <= batch_size <= 65536:
        raise ValueError("Invalid batch size")
    if policy not in ("reject_conflicts", "insert_only", "verify_existing", "explicit_replace"):
        raise ValueError("Unknown policy")
    if policy == "explicit_replace":
        revision.check_id(approval)
    elif approval is not None:
        raise ValueError("Unexpected approval")
    file, kind, version, checksum, info, meta = resolve(manifest)
    row = db.execute("""
        SELECT batch_id, checksum, staged_rows, import_status, ticker_count
        FROM data_import_batches WHERE dump_id=? AND version=?
    """, [kind, version]).fetchone()
    if policy == "explicit_replace":
        if row:
            raise ValueError("Revision requires a fresh job and unchanged baseline policy")
        baseline = db.revision_baseline()
    if row:
        batch_id, old_checksum, offset, status, tickers = row
        if (old_checksum != checksum or tickers != meta["ticker_count"]
                or not re.fullmatch("[0-9a-f]{32}", batch_id)):
            raise ValueError("Version or checkpoint changed")
        job = db.execute("""SELECT source_file_hash,file_size,policy,approval,last_position,
                            current_batch,status FROM import_jobs WHERE import_id=?""", [batch_id]).fetchone()
        if not job or job[:5] != (checksum, info["bytes"], policy, approval, offset):
            raise ValueError("Incompatible checkpoint or policy")
        number = job[5]
        if status == job[6] == "committed":
            return json.loads(db.execute("SELECT report FROM data_quality_reports WHERE report_id=?",
                                         [batch_id]).fetchone()[0])
        if job[6] not in ("staging", "failed") or status not in ("staging", "failed"):
            raise ValueError("Blocked import requires review")
        with transaction(db):
            db.execute("UPDATE import_jobs SET status='staging',failure_reason=NULL WHERE import_id=?", [batch_id])
            db.execute("UPDATE data_import_batches SET import_status='staging' WHERE batch_id=?", [batch_id])
            reconciliation.check_progress(db, batch_id, offset, info, meta, kind, version, checksum)
    else:
        batch_id, offset, number = uuid4().hex, 0, 0
        with transaction(db):
            db.execute("""
                INSERT INTO data_import_batches (batch_id, dump_id, version, downloaded_at,
                    row_count, ticker_count, checksum, import_status, staged_rows)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'staging', 0)
            """, [batch_id, kind, version, downloaded_at, info["rows"], meta["ticker_count"], checksum])
            db.execute("""INSERT INTO import_jobs (import_id,source_file_hash,file_size,policy,approval)
                        VALUES (?,?,?,?,?)""", [batch_id, checksum, info["bytes"], policy, approval])

    stage = "stage_" + batch_id
    try:
        _stage(db, file, info, kind, batch_id, offset, batch_size, number)
        verify_hash(file, checksum)
        with transaction(db):
            reconciliation.check_progress(db, batch_id, info["rows"], info, meta, kind, version, checksum)
            verify_chunks(db, file, info["columns"], batch_id)
            _reconcile(db, stage, file, info)
            report = validate(db, stage, kind, meta)
            report.update(batch_id=batch_id, dump_id=kind, version=version, resumed_rows=offset,
                          status="partial", import_status="committed")
            reason = _compare(db, stage, kind, batch_id, report, policy)
            if not reason:
                if kind == RECENT:
                    report.update(check_window(db, stage, calendar))
                if policy == "explicit_replace":
                    revision.authorize(db, batch_id, approval, checksum, baseline)
                    report.update(source_file_sha256=checksum, target_database_sha256=baseline)
                verify_hash(file, checksum)
                if policy == "explicit_replace":
                    _reconcile(db, stage, file, info)
                publish(db, stage, kind, batch_id, report)
            state = "blocked" if reason else "committed"
            db.execute("""UPDATE import_jobs SET status=?, failure_reason=?, committed_rows=?,
                          conflict_count=? WHERE import_id=?""",
                       [state, reason, report.get("written_count", 0), report["conflict_count"], batch_id])
            if reason:
                db.execute("UPDATE data_import_batches SET import_status='blocked' WHERE batch_id=?", [batch_id])
    except Exception as error:
        with transaction(db):
            db.execute("UPDATE data_import_batches SET import_status='failed' WHERE batch_id=?", [batch_id])
            reason = type(error).__name__
            if isinstance(error, ValueError):
                reason += ": " + str(error)
            db.execute("UPDATE import_jobs SET status='failed',failure_reason=? WHERE import_id=?",
                       [reason, batch_id])
            if isinstance(error, DuplicateConflict):
                day = _layout(kind)[1]
                count = db.execute(f"""
                    INSERT INTO import_conflicts
                        (import_id,thscode,day_ms,fields,old_record,incoming_record,decision)
                    SELECT ?, thscode, {day}, 'within_file', NULL, to_json(list(s)), 'rejected'
                    FROM (SELECT DISTINCT * FROM {stage}) s
                    GROUP BY thscode,{day} HAVING count(*)>1
                """, [batch_id]).fetchone()[0]
                db.execute("UPDATE import_jobs SET status='blocked',conflict_count=? WHERE import_id=?",
                           [count, batch_id])
                db.execute("UPDATE data_import_batches SET import_status='blocked' WHERE batch_id=?", [batch_id])
        raise
    if reason:
        raise ValueError(reason)
    return report


def import_confirmed_recent(db, file, *, checksum, rows, tickers, calendar):
    """Explicit operator approval only. The expected digest comes from prior local review."""
    _check_connection(db)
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
        start = perf_counter()
        for number, chunk in enumerate(batches(file, BARS, 0, 4096), 1):
            digest = checked_digest(chunk)
            db.register("input_chunk", chunk)
            try:
                db.execute("CREATE TEMP TABLE IF NOT EXISTS confirmed_rows AS FROM input_chunk LIMIT 0")
                written = db.execute("INSERT INTO confirmed_rows BY NAME SELECT * FROM input_chunk").fetchone()[0]
                db.execute("INSERT INTO import_chunks VALUES (?,?,?,?,?,?,?)",
                           [batch_id, number, len(chunk), written, 0, (perf_counter()-start)*1000, digest])
                start = perf_counter()
            finally:
                db.unregister("input_chunk")
        verify_chunks(db, file, BARS, batch_id)
        _reconcile(db, "confirmed_rows", file, info)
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
