"""Offline, append-only local research versions. No production cutover calls."""
import argparse
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

import duckdb

from . import recovery, schema_manifest
from .duckdb_manager import DEFAULT_DB, RESEARCH_ROOT, connect
from .import_service import import_dump
from .maintenance import checked_path, freeze, gate
from .parquet_reader import resolve, DAILY, RECENT

BASE_HASH = "555a3ba89228aa068448d04b2c1695b9eb1ebfe0ff62675f9d056f8761dcc121"


def _path(*parts):
    return checked_path(RESEARCH_ROOT.joinpath(*parts))


def _version(key):
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("Invalid snapshot ID")
    return key


def _checksum(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _save(path, data):
    tmp = checked_path(path.with_name(uuid4().hex + ".tmp"))
    with tmp.open("x", encoding="utf8") as stream:
        json.dump(dict(data, checksum=_checksum(data)), stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def _load(path):
    data = json.loads(path.read_text(encoding="utf8"))
    if not isinstance(data, dict) or data.pop("checksum", None) != _checksum(data):
        raise ValueError("Corrupt research metadata")
    return data


def _manifest(key):
    return _path("manifests", _version(key) + ".json")


def _verify(key):
    if key == "base":
        path = checked_path(DEFAULT_DB)
        if recovery._digest(path) != BASE_HASH:
            raise ValueError("Baseline changed")
        return path, BASE_HASH
    record = _load(_manifest(key))
    path = _path("snapshots", key + ".duckdb")
    if (record["snapshot_id"] != key or record["validation_status"] != "validated"
            or record["database_path"] != "snapshots/" + path.name
            or record["schema_version"] != schema_manifest.VERSION
            or recovery._digest(path) != record["database_sha256"]):
        raise ValueError("Unverified snapshot")
    schema = schema_manifest.inspect(path)
    schema_manifest.validate(schema, schema)
    return path, record["database_sha256"]


def select(key, confirm):
    """Explicitly initialize, switch or restore. Never called by build or startup."""
    _path().mkdir(parents=True, exist_ok=True)
    with gate(_path(), exclusive=True):
        _, digest = _verify(key)
        if confirm(f"Type {key} to select SHA256 {digest}: ") != key:
            raise ValueError("Selection not confirmed")
        _save(_path("selection.json"), dict(snapshot_id=key, database_sha256=digest))


@contextmanager
def serving():
    with gate(_path()):
        config = _load(_path("selection.json"))
        key = config["snapshot_id"]
        path, digest = _verify(key)
        with freeze(path, allow_rename=False):
            if digest != config["database_sha256"] or recovery._digest(path) != digest:
                raise ValueError("Selection changed")
            yield path


def _summary(path):
    with duckdb.connect(str(path), read_only=True) as db:
        n, stocks, first, last, keys = db.execute("""
            SELECT count(*), count(distinct thscode), min(date_ms), max(date_ms),
                   count(distinct (thscode,date_ms)) FROM stock_daily_k
        """).fetchone()
        if not n or n != keys:
            raise ValueError("Empty or duplicate history")
        def day(ms):
            return datetime.fromtimestamp(ms / 1000, timezone(timedelta(hours=8))).date().isoformat()
        return dict(row_count=n, stock_count=stocks, start_date=day(first), end_date=day(last))


def build(manifest, parent="base", resume=None):
    key = _version(resume) if resume is not None else uuid4().hex
    for folder in ("staging", "manifests", "snapshots", "backups"):
        _path(folder).mkdir(parents=True, exist_ok=True)
    folder = _path("staging", key)
    folder.mkdir(exist_ok=resume is not None)
    with gate(folder, exclusive=True), ExitStack() as stack:
        source, digest = _verify(parent)
        stack.enter_context(freeze(source, allow_rename=False))
        manifest = checked_path(manifest)
        stack.enter_context(freeze(manifest, allow_rename=False))
        resolved = resolve(manifest)
        file, kind, version, checksum, _, _ = resolved
        if kind not in (DAILY, RECENT):
            raise ValueError("Daily K only")
        stack.enter_context(freeze(checked_path(file), allow_rename=False))
        dest = _path("snapshots", key + ".duckdb")
        work = _path("staging", key, "work", "candidate.duckdb")
        record_file = _manifest(key)
        identity = dict(snapshot_id=key, parent=parent, parent_hash=digest,
                        source_file_hashes=[checksum], dump_id=kind, version=version,
                        manifest_hash=recovery._digest(manifest), database_path="snapshots/" + dest.name)
        if resume is None:
            backup = recovery.backup_database(source, _path("backups"))
            record = dict(identity, created_at=datetime.now(timezone.utc).isoformat(),
                          backup=backup.name, validation_status="building")
            if record_file.exists() or dest.exists():
                raise FileExistsError(key)
            _save(record_file, record)
        else:
            record = _load(record_file)
            if (record["validation_status"] not in {"building", "validating"}
                    or any(record[k] != v for k, v in identity.items())
                    or not re.fullmatch("[0-9a-f]{32}\\.duckdb\\.bak", record["backup"])):
                raise ValueError("Incompatible or closed snapshot task")
            backup = _path("backups", record["backup"])
        try:
            meta = recovery._metadata(backup)
            if meta["sha256"] != digest:
                raise ValueError("Backup mismatch")
            if not work.exists():
                work.parent.mkdir(exist_ok=True)
                recovery.restore_copy(backup, work)
            with connect(work) as db:
                report = import_dump(db, manifest, policy="reject_conflicts")
            record.update(validation_status="validating")
            _save(record_file, record)
            stack.enter_context(freeze(work, allow_rename=False))
            schema = schema_manifest.inspect(work)
            schema_manifest.validate(schema, meta["schema"])
            if recovery._validate_union(work, backup, meta, resolved):
                raise ValueError("Research revisions prohibited")
            expected = recovery._digest(work)
            summary = _summary(work)
            if not dest.exists():
                recovery._copy(work, dest)
            dest.chmod(stat.S_IREAD)
            with freeze(dest, allow_rename=False):
                if (recovery._digest(dest) != expected or schema_manifest.inspect(dest) != schema
                        or _summary(dest) != summary):
                    raise ValueError("Snapshot verification failed")
                record.update(summary, database_sha256=expected, schema_version=schema["version"],
                              quality_status="partial", quality_report=report, validation_status="validated")
                _save(record_file, record)
            return record
        except Exception as exc:
            record.update(validation_status="rejected", failure=type(exc).__name__)
            _save(record_file, record)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(required=True, dest="command")
    commands.add_parser("select").add_argument("key")
    create = commands.add_parser("build")
    create.add_argument("manifest", type=Path)
    create.add_argument("--parent", default="base")
    create.add_argument("--resume")
    args = parser.parse_args()
    if args.command == "select":
        select(args.key, input)
    else:
        print(build(args.manifest, args.parent, args.resume)["snapshot_id"])
