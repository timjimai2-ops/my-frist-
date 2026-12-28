"""Offline, single-writer workflow. Production may be backed up, never replaced here."""
import hashlib
from contextlib import ExitStack
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import duckdb

from .duckdb_manager import require_work_path
from . import revision, schema_manifest, reconciliation
from .maintenance import TERMINAL, checked_path, freeze, gate, install, journal, marker, seal, state, valid_steps, witness
from .import_service import _fields, _layout
from .parquet_reader import resolve, verify_chunks, verify_hash


def _closed(path):
    if Path(str(path) + ".wal").exists():
        raise ValueError("Pending WAL: close/recover the database first")


def _digest(path):
    _closed(path)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _counts(path):
    _closed(path)
    with duckdb.connect(str(path), read_only=True) as db:
        tables = db.execute("SHOW TABLES").fetchall()
        return {name: db.execute('SELECT count(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0]
                for name, in tables}


def _copy(source, destination):
    _closed(destination)
    created = False
    try:
        with source.open("rb") as src, destination.open("xb") as dst:
            created = True
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
    except BaseException:
        if created:
            destination.unlink(missing_ok=True)
        raise


def backup_database(source, directory):
    source, directory = checked_path(source), checked_path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with gate(directory):
        return _backup(source, directory)


def _backup(source, directory):
    backup = directory / (uuid4().hex + ".duckdb.bak")
    meta = dict(created_at=datetime.now(timezone.utc).isoformat(),
                sha256=_digest(source), size=source.stat().st_size, counts=_counts(source),
                schema=schema_manifest.inspect(source))
    _copy(source, backup)
    _verify(backup, meta)
    if _digest(source) != meta["sha256"]:
        raise ValueError("Source changed during backup")
    with Path(str(backup) + ".json").open("x", encoding="utf8") as stream:
        json.dump(meta, stream)
    return backup


def _verify(path, meta):
    if path.stat().st_size != meta["size"] or _digest(path) != meta["sha256"]:
        raise ValueError("Backup SHA256 or size mismatch")
    if _counts(path) != meta["counts"] or schema_manifest.inspect(path) != meta["schema"]:
        raise ValueError("Reopened database mismatch")


def _metadata(backup):
    meta = json.loads(Path(str(backup) + ".json").read_text(encoding="utf8"))
    _verify(backup, meta)
    return meta


def restore_copy(backup, destination):
    """Exclusive create, including when restoring after a failed cutover."""
    destination = require_work_path(destination)
    with gate(destination.parent):
        meta = _metadata(backup)
        _copy(backup, destination)
        _verify(destination, meta)
    return destination


def _validate_union(work, backup, meta, resolved):
    """One new committed manifest per cutover. Compare both old rows and incoming keys."""
    file, kind, version, checksum, info, _ = resolved
    table, day, _ = _layout(kind)
    with duckdb.connect(str(work), read_only=True) as db:
        quoted = str(backup.resolve()).replace("'", "''")
        db.execute(f"ATTACH '{quoted}' AS baseline (READ_ONLY)")
        row = db.execute("""
            SELECT j.import_id, j.committed_rows, j.policy, j.conflict_count, j.approval
            FROM import_jobs j JOIN data_import_batches b ON b.batch_id=j.import_id
            JOIN data_quality_reports r ON r.report_id=j.import_id
            WHERE b.dump_id=? AND b.version=? AND b.checksum=? AND j.source_file_hash=b.checksum
            AND j.status='committed' AND b.import_status='committed' AND j.last_position=?
        """, [kind, version, checksum, info["rows"]]).fetchone()
        if not row:
            raise ValueError("Missing completed job")
        job, written, policy, conflicts, approval = row
        verify_chunks(db, file, info["columns"], job)
        reconciliation.check_release(db, resolved, job, table, day, _fields(kind))
        revisions = db.execute("""
            SELECT count(*) FROM import_conflicts WHERE import_id=? AND decision='replaced'
        """, [job]).fetchone()[0]
        if revisions != conflicts or (conflicts and (policy != "explicit_replace" or not approval)):
            raise ValueError("Unapproved changes")
        if conflicts:
            revision.verify(db, job, checksum, meta["sha256"])
            if db.execute(f"""
                SELECT 1 FROM import_conflicts c
                LEFT JOIN baseline.{table} b ON b.thscode=c.thscode AND b.{day}=c.day_ms
                LEFT JOIN {table} t ON t.thscode=c.thscode AND t.{day}=c.day_ms
                WHERE c.import_id=? AND (b.thscode IS NULL OR t.batch_id IS DISTINCT FROM ?
                    OR c.old_record IS DISTINCT FROM to_json(b))
                LIMIT 1
            """, [job, job]).fetchone():
                raise ValueError("Unmatched revision archive")
        if db.execute("SELECT 1 FROM baseline.data_import_batches WHERE batch_id=?", [job]).fetchone():
            raise ValueError("Expected a new import job")
        for name, count in meta["counts"].items():
            if name == table:
                continue
            ident = '"' + name.replace('"', '""') + '"'
            if db.execute(f"SELECT * FROM baseline.{ident} EXCEPT ALL SELECT * FROM {ident} LIMIT 1").fetchone():
                raise ValueError("Changed baseline records")
            if name not in {"import_jobs", "import_chunks", "import_conflicts"}:
                extra = int(name in {"data_import_batches", "data_quality_reports"}
                            or (name == "revision_approvals" and conflicts > 0))
                if db.execute(f"SELECT count(*) FROM {ident}").fetchone()[0] != count + extra:
                    raise ValueError("Unexpected table size")
        if db.execute("SELECT count(*) FROM import_jobs WHERE status!='committed'").fetchone()[0]:
            raise ValueError("Unresolved jobs")
        if db.execute(f"""
            SELECT 1 FROM baseline.{table} b LEFT JOIN {table} t USING(thscode,{day})
            WHERE t.thscode IS NULL OR (b IS DISTINCT FROM t AND NOT EXISTS (
                SELECT 1 FROM import_conflicts c WHERE c.import_id=? AND c.decision='replaced'
                AND c.thscode=b.thscode AND c.day_ms=b.{day} AND c.old_record=to_json(b)
                AND t.batch_id=?)) LIMIT 1
        """, [job, job]).fetchone():
            raise ValueError("Unexpected change to original records")
        if db.execute(f"""
            SELECT 1 FROM read_parquet(?) s LEFT JOIN {table} t USING(thscode,{day})
            WHERE t.thscode IS NULL OR {_fields(kind)} <> '' LIMIT 1
        """, [str(file)]).fetchone():
            raise ValueError("Source mismatch")
        new = db.execute(f"""
            SELECT count(*) FROM (SELECT DISTINCT thscode,{day} FROM read_parquet(?)) s
            ANTI JOIN baseline.{table} USING(thscode,{day})
        """, [str(file)]).fetchone()[0]
        if db.execute(f"""
            SELECT 1 FROM {table} t ANTI JOIN read_parquet(?) s USING(thscode,{day})
            WHERE t.batch_id=? LIMIT 1
        """, [str(file), job]).fetchone():
            raise ValueError("Batch contains keys outside source")
        if (written != new + conflicts or
                db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] != meta["counts"][table] + new or
                db.execute(f"SELECT count(*) FROM {table} WHERE batch_id=?", [job]).fetchone()[0] != written):
            raise ValueError("Unexpected key union")
    verify_hash(file, checksum)
    return job if conflicts else None


def _record(directory, entry, state):
    log = journal(directory)
    tmp = log.with_name(uuid4().hex + ".tmp")
    history = [*entry["history"], state]
    if not valid_steps(history):
        raise RuntimeError("Illegal publication transition")
    if state == "PREPARED" and not marker(directory).exists():
        with marker(directory).open("x", encoding="utf8") as anchor:
            anchor.write(entry["target"])
            anchor.flush()
            os.fsync(anchor.fileno())
    updated = dict(entry, state=state, history=history)
    updated["checksum"] = seal(updated)
    try:
        if state in TERMINAL:
            with tmp.open("x", encoding="ascii") as stream:
                stream.write(updated["checksum"])
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, witness(directory))
        with tmp.open("x", encoding="utf8") as stream:
            json.dump(updated, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, log)
        entry.update(updated)
    finally:
        tmp.unlink(missing_ok=True)


def _rollback(target, saved, entry):
    directory = target.parent
    try:
        try:
            _record(directory, entry, "ROLLBACK_STARTED")
        except OSError:
            # The last durable nonterminal state still blocks new managed writers.
            pass
        digest = _digest(target)
        if digest != entry["old"]["sha256"]:
            if digest != entry["new"]["sha256"]:
                raise RuntimeError("Unknown target state, manual recovery required")
            _verify(saved, entry["old"])
            if _digest(target) != digest:
                raise RuntimeError("Target changed during rollback")
            install(saved, target)
        _verify(target, entry["old"])
        _record(directory, entry, "ROLLED_BACK")
    except BaseException:
        _record(directory, entry, "RECOVERY_REQUIRED")
        raise


def recover_pending(target):
    """Conservatively revert any interrupted, uncommitted cutover."""
    target = require_work_path(target)
    from .publisher import check_scope
    check_scope(target.parent)
    with gate(target.parent, exclusive=True, recovering=True), ExitStack() as stack:
        entry = state(target.parent)
        if not entry or entry.get("invalid"):
            raise RuntimeError("RECOVERY_REQUIRED: independent evidence needed")
        if entry["target"] != target.name:
            raise ValueError("Different target has an unfinished cutover")
        if entry["state"] in TERMINAL:
            return
        saved = checked_path(target.with_name(entry["saved"]))
        if saved.suffix != ".bak" or saved == target:
            raise ValueError("Invalid recovery path")
        stack.enter_context(freeze(target))
        if saved.exists():
            stack.enter_context(freeze(saved))
        _rollback(target, saved, entry)


def replace_verified(target, work, backup, manifest):
    """Only isolated sibling files. Keep native write exclusion through both renames."""
    target, work = require_work_path(target), require_work_path(work)
    backup = checked_path(backup)
    directory = target.parent
    if work.parent != directory or work.samefile(target) or target.stat().st_dev != work.stat().st_dev:
        raise ValueError("Expected separate sibling files")
    from .publisher import check_scope
    check_scope(directory)
    with gate(directory, exclusive=True), ExitStack() as stack:
        if marker(directory).exists() and marker(directory).read_text(encoding="utf8") != target.name:
            raise ValueError("Unregistered target")
        for path in (target, work):
            stack.enter_context(freeze(path))
        manifest = checked_path(manifest)
        for path in (backup, checked_path(str(backup) + ".json"), manifest):
            stack.enter_context(freeze(path, allow_rename=False))
        resolved = resolve(manifest)
        stack.enter_context(freeze(checked_path(resolved[0]), allow_rename=False))
        meta = _metadata(backup)
        _verify(target, meta)
        sealed = dict(sha256=_digest(work), size=work.stat().st_size, counts=_counts(work),
                      schema=schema_manifest.inspect(work))
        schema_manifest.validate(sealed["schema"], meta["schema"])
        revision_job = _validate_union(work, backup, meta, resolved)
        saved = directory / (uuid4().hex + ".rollback.bak")
        entry = dict(target=target.name, saved=saved.name, old=meta, new=sealed, history=[])
        _record(directory, entry, "PREPARED")
        try:
            _verify(backup, meta)
            _record(directory, entry, "BACKUP_VERIFIED")
            _copy(backup, saved)
            stack.enter_context(freeze(saved))
            _verify(saved, meta)
            _record(directory, entry, "OLD_DATABASE_PRESERVED")
            _verify(work, sealed)
            _record(directory, entry, "SWAP_STARTED")
            if revision_job:
                with duckdb.connect(str(work), read_only=True) as db:
                    use_id = revision.verify(db, revision_job, resolved[3], meta["sha256"])
                # Fail closed even on a later rollback. Never recycle a consumed grant.
                receipt = directory / (".gfi-used-" + hashlib.sha256(use_id.encode()).hexdigest())
                with receipt.open("xb") as consumed:
                    consumed.write(sealed["sha256"].encode())
                    consumed.flush()
                    os.fsync(consumed.fileno())
            _verify(target, meta)
            install(work, target)
            _record(directory, entry, "NEW_DATABASE_INSTALLED")
            _verify(target, sealed)
            _record(directory, entry, "NEW_DATABASE_VERIFIED")
            _record(directory, entry, "COMMITTED")
        except BaseException:
            if not work.exists():
                # Preserve diagnostics when possible. Rollback never depends on this copy.
                try:
                    _copy(target, work)
                except OSError:
                    pass
            _rollback(target, saved, entry)
            raise
