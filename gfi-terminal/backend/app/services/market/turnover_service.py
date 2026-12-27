from decimal import Decimal

from app.schemas.market import MarketResult
from .data_quality.anomaly import number


def turnover(batch, previous=None):
    issues = list(batch.issues)
    amounts = dict.fromkeys(("SH", "SZ", "BJ"), Decimal(0))
    valid = 0
    for code, row in batch.rows.items():
        value = row.get("turnover")
        if not number(value) or value <= 0:
            issues.append("invalid_turnover")
            continue
        amounts[batch.stocks[code].exchange] += Decimal(str(value))
        valid += 1
    total = sum(amounts.values()) if not issues and batch.quality["status"] == "complete" else None
    change = None
    if total is not None and previous is not None:
        change = total - Decimal(str(previous))
    return MarketResult(
        kind="calculated", status="unavailable" if not valid else batch.quality["status"],
        fetched_at=batch.fetched_at, trading_date=batch.trading_date,
        data_timestamp=batch.timestamp, issues=sorted(set(issues)),
        data={"quality": batch.quality, "pages": batch.pages,
              "unit": "CNY", "scope": "A-share SH/SZ/BJ", "valid": valid,
              "coverage": valid / len(batch.stocks) if batch.stocks else None,
              "change_status": "unavailable" if change is None else "complete",
              "universe": len(batch.stocks), "total": total, "change": change,
              **{k: v if total is not None else None for k, v in amounts.items()}},
    )
