class IndicatorService:
    kind = "calculated"
    lookback = "ma"
    warning = "未复权，除权除息会影响均线。有效收盘价不足 5 或 10 条时对应均线为空。"
    sql = """
        SELECT thscode, date_ms, close_price, adjusted,
               CASE WHEN count(*) OVER w5 = 5 THEN round(avg(close_price) OVER w5, 8) END AS ma5,
               CASE WHEN count(*) OVER w10 = 10 THEN round(avg(close_price) OVER w10, 8) END AS ma10
        FROM base WHERE valid
        WINDOW w5 AS (PARTITION BY thscode ORDER BY date_ms ROWS BETWEEN 4 PRECEDING AND CURRENT ROW),
               w10 AS (PARTITION BY thscode ORDER BY date_ms ROWS BETWEEN 9 PRECEDING AND CURRENT ROW)
    """
