from .analytics_utils import CANDIDATES


class MarketCoverageService:
    kind = "calculated"
    lookback = "previous_day"
    warning = "5589 是历史候选数。差额不代表停牌或退市；状态未知数量只统计当日有记录的代码。"
    sql = f"""
        WITH daily AS (
            SELECT date_ms, count(*) AS record_count, countif(valid) AS valid_count
            FROM base GROUP BY date_ms
        )
        SELECT *, {CANDIDATES} AS candidate_count, {CANDIDATES} - valid_count AS candidate_gap,
               record_count - valid_count AS invalid_count,
               record_count AS unknown_listing_count, record_count AS unknown_suspension_count,
               valid_count / {CANDIDATES} AS coverage,
               lag(date_ms) OVER w AS previous_ms,
               (valid_count - lag(valid_count) OVER w) / {CANDIDATES} AS coverage_change
        FROM daily WINDOW w AS (ORDER BY date_ms)
    """
