from .analytics_utils import CANDIDATES


class MarketBreadthService:
    kind = "calculated"
    lookback = "stock_history"
    warning = "以上一条有效未复权收盘价比较，可能跨缺日或除权日。覆盖分母为历史候选数。"
    sql = f"""
        WITH quotes AS (
            SELECT date_ms, valid, close_price,
                   lag(CASE WHEN valid THEN date_ms END IGNORE NULLS)
                   OVER (PARTITION BY thscode ORDER BY date_ms) AS prior_date,
                   lag(CASE WHEN valid THEN close_price END IGNORE NULLS)
                   OVER (PARTITION BY thscode ORDER BY date_ms) AS previous
            FROM base
        ), dates AS (
            SELECT date_ms, lag(date_ms) OVER (ORDER BY date_ms) AS previous_ms
            FROM (SELECT DISTINCT date_ms FROM base)
        ), daily AS (
            SELECT date_ms, count(*) AS record_count, countif(valid) AS valid_count,
                   countif(valid AND previous IS NOT NULL) AS comparable_count,
                   count(*) FILTER (valid AND prior_date < previous_ms) AS gap_comparisons,
                   countif(valid AND close_price > previous) AS rising,
                   countif(valid AND close_price < previous) AS falling,
                   countif(valid AND close_price = previous) AS unchanged
            FROM quotes JOIN dates USING (date_ms) GROUP BY date_ms
        )
        SELECT date_ms, record_count, valid_count, comparable_count, gap_comparisons,
               valid_count - comparable_count AS missing_previous,
               {CANDIDATES} AS candidate_count, {CANDIDATES} - valid_count AS candidate_gap,
               valid_count / {CANDIDATES} AS coverage, comparable_count / {CANDIDATES} AS comparable_coverage,
               CASE WHEN comparable_count > 0 THEN rising END AS up,
               CASE WHEN comparable_count > 0 THEN falling END AS down,
               CASE WHEN comparable_count > 0 THEN unchanged END AS flat,
               rising / nullif(comparable_count, 0) AS up_ratio,
               falling / nullif(comparable_count, 0) AS down_ratio,
               rising / nullif(falling, 0) AS up_down_ratio
        FROM daily
    """
