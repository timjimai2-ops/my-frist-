from ..data_timestamp_service import from_ms


def check_time(timestamp, trading_date, fetched_at, problems):
    ready = from_ms(timestamp)
    if ready is None:
        problems.add("invalid_ready_time")
    elif ready > fetched_at:
        problems.add("future_ready_time")
    if trading_date is None:
        problems.add("trading_date_unverified")
    elif trading_date.weekday() >= 5 or trading_date > fetched_at.date():
        problems.add("invalid_trading_date")
    elif ready and ready.date() < trading_date:
        problems.add("ready_before_session")
    return not problems.intersection({"invalid_ready_time", "future_ready_time",
                                      "outside_calendar",
                                      "different_page_times", "invalid_trading_date",
                                      "ready_before_session"})
