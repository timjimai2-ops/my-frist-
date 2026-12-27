import re

from app.schemas.market import Stock


def code_of(row):
    code = str(row.get("thscode", "")).strip().upper()
    return code if re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", code) else None


def universe(rows, timestamp=None):
    stocks = {}
    issues = set()
    for row in rows:
        if row.get("asset_type") != "a-share":
            continue
        code = code_of(row)
        if (not code or code[-2:] != row.get("exchange") or not row.get("name")
                or row.get("currency") != "CNY"):
            issues.add("invalid_stock")
            continue
        if code in stocks:
            issues.add("duplicate_stock")
            continue
        stocks[code] = Stock(code=code, name=row["name"], exchange=row["exchange"],
                             board="北京证券交易所" if code.endswith(".BJ") else None,
                             updated_at=timestamp)
    return stocks, sorted(issues)
