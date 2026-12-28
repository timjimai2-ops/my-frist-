import hashlib
import json
import re
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pyarrow.compute as pc
from decimal import Decimal

DAILY = "a_share_daily_k_1d_none_10y"
RECENT = "a_share_daily_k_1d_none_10d"
EVENTS = "a_share_adjustment_factors_event_none_all"
BARS = ("thscode", "currency", "interval", "adjusted", "date_ms", "open_price",
        "high_price", "low_price", "close_price", "volume", "turnover")
ACTIONS = ("thscode", "ticker", "ex_date_ms", "dividend_per_share", "per_share_bonus",
           "allotment_ratio", "allotment_price", "currency")


def inspect_file(path):
    path = Path(path)
    with pq.ParquetFile(path) as file:
        schema = file.schema_arrow
        columns = ACTIONS if "ex_date_ms" in schema.names else BARS
        if len(schema) != len(columns) or set(schema.names) != set(columns):
            raise ValueError("Unexpected Parquet schema")
        for field in schema:
            t = field.type
            if field.name in ("thscode", "currency", "ticker", "interval", "adjusted"):
                valid = pa.types.is_string(t) or pa.types.is_large_string(t)
            elif field.name.endswith("_ms"):
                valid = pa.types.is_int64(t)
            else:
                valid = pa.types.is_integer(t) or pa.types.is_floating(t) or pa.types.is_decimal(t)
            if not valid:
                raise ValueError("Invalid column type: " + field.name)
        return {"rows": file.metadata.num_rows, "columns": columns, "bytes": path.stat().st_size}


def verify_hash(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("SHA256 mismatch")


def resolve(manifest):
    path = Path(manifest).resolve()
    meta = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(meta, dict):
        raise ValueError("Invalid manifest")
    if meta.get("source", "Financial-API") != "Financial-API":
        raise ValueError("Unrecognized dump source")
    kind = meta.get("dump_id")
    if kind not in (DAILY, RECENT, EVENTS):
        raise ValueError("Unknown dump_id")
    mode = "RECENT_TRADING_DAYS" if kind == RECENT else "FULL"
    dtype = "adjustment_factors" if kind == EVENTS else "daily_k"
    if (meta.get("mode", mode) != mode or meta.get("data_type", dtype) != dtype
            or meta.get("adjusted", "none") != "none"):
        raise ValueError("Unexpected dump parameters")
    version = str(meta.get("version", ""))
    if type(meta.get("version")) not in (int, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", version):
        raise ValueError("Invalid version")
    for name in ("row_count", "ticker_count"):
        if type(meta.get(name)) is not int or meta[name] < 1:
            raise ValueError("Invalid " + name)
    if meta.get("failed_tickers"):
        raise ValueError("Source reported failed tickers")
    compact = meta.get("compact_file") or {}
    if not isinstance(compact, dict):
        raise ValueError("Invalid compact_file")
    filename = meta.get("file_name") or compact.get("path")
    if not isinstance(filename, str) or not re.fullmatch(r"[\w./-]+\.parquet", filename):
        raise ValueError("Expected a local Parquet file")
    relative = Path(filename)
    if relative.anchor or ".." in relative.parts:
        raise ValueError("Unsafe manifest path")
    root = path.parent.parent
    file = (root / relative).resolve()
    if not file.is_relative_to(root):
        raise ValueError("File outside dump root")
    checksum = meta.get("sha256")
    if not isinstance(checksum, str) or not re.fullmatch("[0-9a-fA-F]{64}", checksum):
        raise ValueError("Missing or invalid SHA256")
    verify_hash(file, checksum.lower())
    info = inspect_file(file)
    if info["rows"] != meta["row_count"] or (info["columns"] == ACTIONS) != (kind == EVENTS):
        raise ValueError("Manifest does not match Parquet")
    return file, kind, version, checksum.lower(), info, meta


def batches(path, columns, offset, size):
    with pq.ParquetFile(path) as file:
        for group in range(file.num_row_groups):
            count = file.metadata.row_group(group).num_rows
            if offset >= count:
                offset -= count
                continue
            for batch in file.iter_batches(batch_size=size, row_groups=[group], columns=list(columns)):
                if offset >= len(batch):
                    offset -= len(batch)
                    continue
                yield batch.slice(offset)
                offset = 0

def checked_digest(chunk):
    """Normalize slice boundaries and null padding before hashing typed Arrow IPC."""
    normalized = []
    for field, values in zip(chunk.schema, chunk.columns):
        dtype = field.type
        if pa.types.is_decimal(dtype):
            if dtype.precision > 38 or not 0 <= dtype.scale <= dtype.precision:
                raise ValueError("Unsupported DECIMAL precision")
            for value in values.to_pylist():
                if value is not None and Decimal.from_float(float(value)) != value:
                    raise ValueError("Inexact DOUBLE conversion: " + field.name)
        elif pa.types.is_integer(dtype) and not field.name.endswith("_ms"):
            low, high = pc.min_max(values).as_py().values()
            if low is not None and (low < -(2**53) or high > 2**53):
                if any(v is not None and int(float(v)) != v for v in values.to_pylist()):
                    raise ValueError("Invalid records: precision anomalies in " + field.name)
        normalized.append(pa.concat_arrays([values]))
    batch = pa.RecordBatch.from_arrays(normalized, names=chunk.schema.names)
    digest = hashlib.sha256(batch.schema.serialize())
    digest.update(batch.serialize())
    return digest.hexdigest()


def verify_chunks(db, file, columns, job):
    """Rebuild the original chunk boundaries even if the resume batch size changed."""
    stream = batches(file, columns, 0, 65536)
    part = None
    count = 0
    ledger = db.execute("""
        SELECT batch_no,rows_read,rows_staged,content_sha256 FROM import_chunks
        WHERE import_id=? ORDER BY batch_no
    """, [job])
    while record := ledger.fetchone():
        number, read, written, digest = record
        count += 1
        if count != number or read != written or not 1 <= read <= 65536:
            raise ValueError("Invalid chunk ledger")
        if part is None or not len(part):
            part = next(stream, None)
        if part is None:
            raise ValueError("Unexpected chunk")
        # A resumed job may straddle a 65536 boundary.
        pieces = []
        while read:
            if not len(part):
                part = next(stream, None)
                if part is None:
                    raise ValueError("Truncated source")
            take = min(read, len(part))
            pieces.append(part.slice(0, take))
            part = part.slice(take)
            read -= take
        chunk = pa.Table.from_batches(pieces).combine_chunks().to_batches()[0]
        if checked_digest(chunk) != digest:
            raise ValueError("Chunk digest mismatch")
    if (part is not None and len(part)) or next(stream, None) is not None:
        raise ValueError("Missing chunk")
