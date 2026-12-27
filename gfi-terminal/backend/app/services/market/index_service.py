from app.schemas.market import IndexQuote, MarketResult
from .data_quality.anomaly import number
from .data_timestamp_service import now

NAMES = {"000001.SH": "上证指数", "399001.SZ": "深证成指",
         "399006.SZ": "创业板指", "000688.SH": "科创50"}


def indices(data):
    quotes, issues = [], []
    stamp = data.get("timestamp")
    fetched_at = now()
    for code, name in NAMES.items():
        matches = [r for r in data["item"] if r.get("thscode") == code]
        if len(matches) != 1:
            issues.append(f"missing_or_duplicate:{code}")
            continue
        row = matches[0]
        price = row.get("last_price")
        if not number(price) or price <= 0:
            issues.append(f"invalid_price:{code}")
            continue
        values = {}
        for key, field in (("previous_close", "prev_price"), ("change", "price_change"),
                           ("change_percent", "price_change_ratio_pct"), ("turnover", "turnover")):
            value = row.get(field)
            values[key] = value if number(value) else None
            if values[key] is None:
                issues.append(f"missing:{code}:{field}")
        quotes.append(IndexQuote(index_code=code, index_name=name, latest_price=price,
                                 data_timestamp=stamp, fetched_at=fetched_at, **values))
    issues.append("trading_date_unverified")
    return MarketResult(kind="direct", status="partial" if quotes else "unavailable",
                        data_timestamp=stamp, fetched_at=fetched_at, issues=issues, data={"indices": quotes})
