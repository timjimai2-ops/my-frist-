import hashlib
import json
import re
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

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
