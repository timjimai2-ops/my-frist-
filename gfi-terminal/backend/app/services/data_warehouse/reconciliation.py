"""Recompute import evidence from sealed source and baseline."""
import json

from .validation_service import validate


def check_progress(db, job, position, info, meta, kind, version, checksum, committed=False):
    phase = "committed" if committed else "staging"
    row = db.execute("""
        WITH c AS (SELECT count(*) n, coalesce(max(batch_no),0) last_no,
                   coalesce(sum(rows_read),0) nr, coalesce(sum(rows_staged),0) nw,
                   count(*) filter(where conflicts is null or conflicts<0 or conflicts>rows_read
                       or elapsed_ms is null or not isfinite(elapsed_ms) or elapsed_ms<0) bad
                   FROM import_chunks WHERE import_id=?)
        SELECT 1 FROM import_jobs j JOIN data_import_batches b ON b.batch_id=j.import_id, c
        WHERE j.import_id=? AND processed_rows=? AND last_position=processed_rows
          AND staged_rows=processed_rows AND c.nr=processed_rows AND c.nw=processed_rows
          AND current_batch=c.n AND current_batch=c.last_no AND c.bad=0
          AND source_file_hash=? AND checksum=source_file_hash AND file_size=?
          AND row_count=? AND ticker_count=? AND dump_id=? AND version=?
          AND j.status=? AND b.import_status=j.status AND j.failure_reason IS NULL
          AND (j.status='committed' OR committed_rows=0)
    """, [job, job, position, checksum, info["bytes"], info["rows"], meta["ticker_count"],
          kind, version, phase]).fetchone()
    if not row:
        raise ValueError("Inconsistent import progress")


def check_release(db, resolved, job, table, day, differences):
    file, kind, version, checksum, info, meta = resolved
    tables = {name for name, in db.execute("SHOW TABLES").fetchall()}
    for name, key in (("stock_daily_k", "batch_id"), ("stock_adjustment_events", "batch_id"),
                      ("data_quality_reports", "report_id"), ("import_jobs", "import_id"),
                      ("stock_identity_history", "batch_id")):
        if name in tables and db.execute(f"""
            SELECT 1 FROM {name} a ANTI JOIN data_import_batches b ON a.{key}=b.batch_id LIMIT 1
        """).fetchone():
            raise ValueError("Missing parent batch")
    if "stock_identity_history" in tables and db.execute("""
        SELECT 1 FROM stock_universe u ANTI JOIN stock_identity_history h
        ON u.thscode=h.thscode AND u.raw_record_hash=h.raw_record_hash LIMIT 1
    """).fetchone():
        raise ValueError("Missing identity history")
    if db.execute("""
        SELECT 1 FROM data_import_batches b ANTI JOIN data_quality_reports r
        ON r.report_id=b.batch_id AND r.dump_id=b.dump_id LIMIT 1
    """).fetchone():
        raise ValueError("Missing quality evidence")
    check_progress(db, job, info["rows"], info, meta, kind, version, checksum, committed=True)
    literal = str(file).replace("'", "''")
    db.execute(f"CREATE TEMP VIEW source_rows AS SELECT * FROM read_parquet('{literal}')")
    truth = validate(db, "source_rows", kind, meta)
    identical, changed = db.execute(f"""
        SELECT count(*) FILTER (WHERE {differences}=''), count(*) FILTER (WHERE {differences}<>'')
        FROM (SELECT DISTINCT * FROM source_rows) s JOIN baseline.{table} t USING(thscode,{day})
    """).fetchone()
    new = info["rows"] - truth["duplicate_count"] - identical - changed
    row = db.execute("""
        SELECT j.policy,r.report,r.completeness,r.duplicate_count,r.anomaly_count
        FROM import_jobs j JOIN data_import_batches b ON b.batch_id=j.import_id
        JOIN data_quality_reports r ON r.report_id=b.batch_id
        WHERE j.import_id=? AND b.imported_at IS NOT NULL AND b.quality_status='partial'
        AND r.status=b.quality_status AND r.dump_id=b.dump_id AND r.checked_at IS NOT NULL
        AND j.committed_rows=? AND j.conflict_count=?
    """, [job, new+changed, changed]).fetchone()
    if not row:
        raise ValueError("Unverified import evidence")
    policy, raw, completeness, duplicates, anomalies = row
    if (policy not in ("insert_only","verify_existing","reject_conflicts","explicit_replace")
            or (policy == "insert_only" and identical) or (policy == "verify_existing" and new)
            or (policy == "explicit_replace") != bool(changed)):
        raise ValueError("Inconsistent policy")
    truth.update(batch_id=job, dump_id=kind, version=version, policy=policy, status="partial",
                 import_status="committed", inserted_count=new, identical_count=identical,
                 conflict_count=changed, replaced_count=changed, written_count=new+changed)
    report = json.loads(raw or "null")
    if (not isinstance(report, dict) or duplicates != truth["duplicate_count"] or anomalies != 0
            or completeness != report.get("completeness")
            or any(report.get(k) != v or type(report.get(k)) != type(v) for k, v in truth.items())):
        raise ValueError("Inconsistent quality report")
    if db.execute("""
            SELECT count(*),count(distinct(thscode,day_ms)),
            count(*) filter(where decision='replaced') FROM import_conflicts WHERE import_id=?
    """,[job]).fetchone() != (changed,changed,changed):
        raise ValueError("Unexpected conflict records")
    if changed and db.execute(f"""
        SELECT 1 FROM import_conflicts c
        LEFT JOIN (SELECT DISTINCT * FROM source_rows) s ON s.thscode=c.thscode AND s.{day}=c.day_ms
        LEFT JOIN baseline.{table} t ON t.thscode=c.thscode AND t.{day}=c.day_ms
        WHERE c.import_id=? AND (s.thscode IS NULL OR t.thscode IS NULL
        OR c.fields IS DISTINCT FROM {differences} OR {differences}=''
        OR c.incoming_record IS DISTINCT FROM to_json(s) OR c.old_record IS DISTINCT FROM to_json(t)) LIMIT 1
    """, [job]).fetchone():
        raise ValueError("Conflict evidence mismatch")
    for name, key in (("import_jobs","import_id"), ("import_chunks","import_id"),
                      ("import_conflicts","import_id"), ("revision_approvals","import_id")):
        query = f"SELECT * FROM {name} WHERE {key}<>? OR {key} IS NULL"
        if db.execute("SELECT 1 FROM duckdb_tables() WHERE database_name='baseline' AND table_name=?", [name]).fetchone():
            query += f" EXCEPT ALL SELECT * FROM baseline.{name}"
        if db.execute(query+" LIMIT 1", [job]).fetchone():
            raise ValueError("Unrelated import metadata")
    if db.execute("SELECT count(*) FROM revision_approvals WHERE import_id=?", [job]).fetchone()[0] != int(bool(changed)):
        raise ValueError("Approval count mismatch")
