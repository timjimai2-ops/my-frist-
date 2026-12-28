from datetime import date

from ..market.data_timestamp_service import from_ms
from .adjustment_service import invalid_event
from .parquet_reader import BARS, EVENTS


class DuplicateConflict(ValueError):
    """Multiple distinct source records share a business key."""


def validate(db, stage, kind, meta):
    day = "ex_date_ms" if kind == EVENTS else "date_ms"
    invalid = f"""
        thscode IS NULL OR NOT regexp_full_match(thscode, '[0-9]{{6}}[.](SH|SZ|BJ)')
        OR currency IS NULL OR currency <> 'CNY' OR {day} IS NULL OR {day} <= 0
        OR {day} % 86400000 <> 57600000
    """
    if kind == EVENTS:
        invalid += " OR " + invalid_event()
    else:
        invalid += """
            OR adjusted IS NULL OR adjusted <> 'none' OR "interval" IS NULL OR "interval" <> '1d'
            OR low_price <= 0 OR low_price > least(open_price,close_price)
            OR high_price < greatest(open_price,close_price)
        """
        for name in BARS[5:]:
            invalid += f" OR {name} IS NULL OR NOT isfinite({name}) OR {name} < 0"
    # Comparisons against DOUBLE must not silently round a different integer or decimal.
    for name, dtype, *_ in db.execute(f"DESCRIBE {stage}").fetchall():
        if (name not in ("thscode", "currency", "interval", "ticker", "adjusted", day)
                and dtype not in ("FLOAT", "DOUBLE")):
            invalid += f' OR TRY_CAST(CAST("{name}" AS DOUBLE) AS {dtype}) IS DISTINCT FROM "{name}"'
    rows, tickers, bad, first, last = db.execute(f"""
        SELECT count(*), count(distinct thscode), count(*) FILTER (WHERE {invalid}),
               min({day}), max({day}) FROM {stage}
    """).fetchone()
    if bad or rows != meta["row_count"] or tickers != meta["ticker_count"]:
        raise ValueError(f"Invalid records or manifest counts: {bad} anomalies")
    first_time, last_time = from_ms(first), from_ms(last)
    if not first_time or not last_time:
        raise ValueError("Invalid time bounds")
    for key in ("coverage_start_date", "start_date"):
        if meta.get(key) and date.fromisoformat(str(meta[key])) > first_time.date():
            raise ValueError("Data before manifest window")
    for key in ("coverage_end_date", "end_date"):
        if meta.get(key) and date.fromisoformat(str(meta[key])) < last_time.date():
            raise ValueError("Data after manifest window")
    unique = db.execute(f"SELECT count(*) FROM (SELECT DISTINCT thscode,{day} FROM {stage})").fetchone()[0]
    if rows != unique:
        distinct = db.execute(f"SELECT count(*) FROM (SELECT DISTINCT * FROM {stage})").fetchone()[0]
        if distinct != unique:
            raise DuplicateConflict("Conflicting duplicate keys")
    return dict(row_count=rows, ticker_count=tickers, duplicate_count=rows-unique,
                anomaly_count=bad, first_ms=first, last_ms=last)
