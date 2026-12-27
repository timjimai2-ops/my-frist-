from math import isfinite


def number(value):
    return type(value) in (float, int) and isfinite(value)


def positive(value):
    return number(value) and value > 0


def valid_price(row):
    price = row.get("last_price")
    if not positive(price):
        return False
    for key in ("low_price", "high_price"):
        if key in row and not positive(row[key]):
            return False
    return row.get("low_price", price) <= price <= row.get("high_price", price)
