def ratio(count, total):
    return count / total if total else None


def coverage(expected, received, usable, prices):
    return {
        "code_coverage": ratio(received, expected),
        "quote_success_rate": ratio(usable, expected),
        "valid_price_ratio": ratio(prices, received),
        "missing_ratio": ratio(expected - received, expected),
    }
