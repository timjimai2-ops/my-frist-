"""Import one authorized A-share snapshot into an isolated warehouse copy."""
import asyncio
import hashlib
import json
import shutil
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

import duckdb
import pyarrow as pa

from ..market.data_timestamp_service import from_ms, now
from ..market.stock_universe_service import code_of
from .duckdb_manager import transaction, DEFAULT_DB, Writer
from .maintenance import checked_path, gate

HISTORY_DDL = """CREATE TABLE IF NOT EXISTS stock_identity_history (
            thscode VARCHAR, batch_id VARCHAR, observed_at TIMESTAMPTZ, raw_record_hash VARCHAR,
            attributes JSON, PRIMARY KEY(thscode,batch_id))"""
SOURCE = "同花顺 Financial-API /api/meta/tickers/list"
DATASET = "a-share-tickers"
DATES = ("list_date", "end_date", "last_trade_date", "last_delivery_date")
EXTRA = {**dict.fromkeys(DATES, "DATE"), "currency": "VARCHAR", "source": "VARCHAR",
         "source_timestamp_ms": "BIGINT", "fetched_at": "TIMESTAMPTZ",
         "batch_id": "VARCHAR", "raw_record_hash": "VARCHAR"}


async def fetch_snapshot(client, *, page_budget=1):
    """One page by default. A full last page cannot prove completeness."""
    rows = []
    stamp = None
    for page in range(page_budget):
        if page:
            await asyncio.sleep(1)
        payload = await client.stock_list(len(rows))
        data = payload["data"]
        items = data["item"]
        if (not isinstance(items, list) or len(items) > 10000 or not from_ms(data["timestamp"])
                or (stamp is not None and stamp != data["timestamp"])):
            raise ValueError("Inconsistent catalog page")
        stamp = data["timestamp"]
        fields = ("thscode", "ticker", "name", "exchange", "asset_type", "currency", *DATES)
        rows.extend({k: row.get(k) for k in fields} for row in items)
        if len(items) < 10000 and rows:
            return dict(timestamp=stamp, fetched_at=now().isoformat(), item=rows)
    raise ValueError("Incomplete snapshot or page budget exhausted")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def backup(path, target):
    target = checked_path(target)
    with gate(target.parent):
        return _backup(path, target)


def _backup(path, target):
    if Path(str(path) + ".wal").exists():
        raise ValueError("Unresolved WAL")
    before = digest(path)
    with path.open("rb") as src, target.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    if before != digest(target) or before != digest(path):
        raise ValueError("Backup checksum mismatch")
    with duckdb.connect(str(target), read_only=True) as db:
        return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                for t in ("stock_daily_k", "stock_universe", "stock_adjustment_events",
                          "data_import_batches", "data_quality_reports")}


def normalize(item):
    code = code_of(item)
    exchange = str(item.get("exchange")).strip().upper()
    name = item.get("name")
    if (not code or item.get("ticker") != code[:6] or exchange != code[-2:]
            or item.get("asset_type") != "a-share" or item.get("currency") != "CNY"
            or not isinstance(name, str) or not name.strip() or not name.isprintable()
            or "�" in name):
        raise ValueError("Invalid stock identity")
    row = dict(thscode=code, ticker=code[:6], stock_name=name, exchange=exchange,
               asset_type="a-share", currency="CNY")
    for field in DATES:
        value = item.get(field)
        if value is not None and date.fromisoformat(value).isoformat() != value:
            raise ValueError("Invalid security date")
        row[field] = value
    payload = json.dumps(item, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    row["raw_record_hash"] = hashlib.sha256(payload.encode()).hexdigest()
    return row


def sync_copy(path, snapshot, expected_count):
    """Caller verifies the accepted snapshot size. Do not publish from this function."""
    path = Path(path)
    if (not path.is_file() or (DEFAULT_DB.exists() and path.samefile(DEFAULT_DB))
            or (DEFAULT_DB.parent / "backups").resolve() in path.resolve().parents):
        raise ValueError("An existing independent copy is required")
    stamp = snapshot["timestamp"]
    fetched = datetime.fromisoformat(snapshot["fetched_at"])
    rows = [normalize(x) for x in snapshot["item"]]
    if (not from_ms(stamp) or fetched.tzinfo is None
            or not rows or len(rows) != expected_count or len({r["thscode"] for r in rows}) != len(rows)):
        raise ValueError("Invalid timestamp, count or duplicate security")
    checksum = hashlib.sha256("".join(sorted(r["raw_record_hash"] for r in rows)).encode()).hexdigest()
    version = str(stamp)
    batch = uuid4().hex
    with Writer(path, initialize=False) as db, transaction(db):
        for col, kind in EXTRA.items():
            db.execute(f"ALTER TABLE stock_universe ADD COLUMN IF NOT EXISTS {col} {kind}")
        db.execute(HISTORY_DDL)
        last = db.execute("SELECT max(source_timestamp_ms) FROM stock_universe").fetchone()[0]
        if last and stamp < last:
            raise ValueError("Stale catalog")
        prior = db.execute("""SELECT checksum, batch_id FROM data_import_batches
                            WHERE dump_id=? AND version=?""", [DATASET, version]).fetchone()
        if prior:
            if prior[0] != checksum:
                raise ValueError("Conflicting snapshot version")
            return dict(batch_id=prior[1], changed=0, replay=True)
        db.register("incoming", pa.Table.from_pylist(rows))
        if db.sql("SELECT count(*) FROM stock_universe ANTI JOIN incoming USING(thscode)").fetchone()[0]:
            raise ValueError("Missing previously observed securities require review")
        db.execute("""CREATE TEMP TABLE revisions AS
            SELECT i.* FROM incoming i LEFT JOIN stock_universe u USING(thscode)
            WHERE u.raw_record_hash IS DISTINCT FROM i.raw_record_hash""")
        changed = db.sql("SELECT count(*) FROM revisions").fetchone()[0]
        db.execute("""INSERT INTO stock_identity_history
            SELECT thscode, ?, ?, raw_record_hash, to_json(r) FROM revisions r""", [batch, fetched])
        db.execute("""INSERT OR REPLACE INTO stock_universe BY NAME
            SELECT i.*, ? AS source, ? AS source_timestamp_ms, ? AS fetched_at, ? AS batch_id,
            CASE WHEN i.raw_record_hash = u.raw_record_hash THEN u.updated_at
                 ELSE current_timestamp END AS updated_at
            FROM incoming i LEFT JOIN stock_universe u USING(thscode)""",
                   [SOURCE, stamp, fetched, batch])
        db.execute("""INSERT INTO data_import_batches
            (batch_id,dump_id,version,row_count,ticker_count,checksum,import_status,
             staged_rows,imported_at,source_verification_status,quality_status)
            VALUES (?,?,?,?,?,?,'committed',?,current_timestamp,'operator_confirmed','partial')""",
                   [batch, DATASET, version, len(rows), len(rows), checksum, len(rows)])
        report = dict(changed=changed, missing={k: sum(r[k] is None for r in rows) for k in DATES})
        db.execute("""INSERT INTO data_quality_reports
            (report_id,dump_id,checked_at,duplicate_count,anomaly_count,status,report)
            VALUES (?,?,current_timestamp,0,0,'partial',?)""", [batch, DATASET, json.dumps(report)])
    return dict(batch_id=batch, changed=changed, replay=False)
