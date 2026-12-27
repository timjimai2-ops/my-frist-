"""Store events only. No adjusted quotes are exposed."""
from decimal import Decimal

from .parquet_reader import ACTIONS


def reference_ratio(previous_close, dividend, bonus, rights, rights_price):
    """Research only. One combined event per ex-date, all inputs per old share."""
    values = (previous_close, dividend, bonus, rights, rights_price)
    if any(v is None for v in values):
        raise ValueError("Missing event component")
    p, d, b, r, a = [Decimal(str(v)) for v in values]
    if min(p, d, b, r, a) < 0 or p <= d or (r and not a):
        raise ValueError("Invalid corporate action")
    return (p - d + r * a) / ((1 + b + r) * p)


def invalid_event():
    conditions = ["ticker IS NULL", "ticker <> left(thscode, 6)",
                  "(allotment_ratio > 0 AND allotment_price = 0)"]
    for name in ACTIONS[3:7]:
        conditions.append(f"{name} IS NULL OR NOT isfinite({name}) OR {name} < 0")
    return " OR ".join(conditions)
