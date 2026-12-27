"""Times are independent. Only explicit evidence can supply a trading date."""
from datetime import datetime, timedelta, timezone

SH = timezone(timedelta(hours=8))


def now():
    return datetime.now(SH)


def from_ms(value):
    if type(value) is not int or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value / 1000, SH)
    except (ValueError, OverflowError, OSError):
        return None


def session_day(day, trading_days, start, end):
    """Use only a successfully verified calendar covering the entire interval."""
    if trading_days is None or not start <= day <= end:
        return None
    return day in trading_days
