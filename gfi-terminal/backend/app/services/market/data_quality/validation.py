from .anomaly import number, positive, valid_price
from .completeness import coverage, ratio
from .duplication import deduplicate
from .freshness import check_time


def validate(stocks, rows, suspended, timestamp, trading_date, fetched_at, problems):
    seen, conflicts, duplicates, outside = deduplicate(rows, stocks, suspended)
    consistent = check_time(timestamp, trading_date, fetched_at, problems)
    if outside:
        problems.add("outside_universe")
    if duplicates:
        problems.add("duplicate_quote")
    if not stocks or len(seen) != len(stocks):
        problems.add("incomplete_coverage")
    accepted = {}
    prices = usable = anomalies = 0
    for code, row in seen.items():
        if code in conflicts or not valid_price(row):
            problems.add("invalid_or_conflicting_price")
            anomalies += 1
            continue
        prices += 1
        if not positive(row.get("volume")):
            problems.add("invalid_or_no_trade")
            anomalies += 1
            continue
        accepted[code] = row
        if not number(row.get("price_change_ratio_pct")) or not positive(row.get("turnover")):
            problems.add("incomplete_quote")
            anomalies += 1
        else:
            usable += 1
    quality = coverage(len(stocks), len(seen), usable, prices)
    quality.update(
        time_consistent=consistent,
        duplicate_ratio=ratio(duplicates, len(rows)),
        anomaly_count=anomalies + outside,
        status="unavailable" if not accepted else "partial" if problems else "complete",
    )
    return accepted, quality
