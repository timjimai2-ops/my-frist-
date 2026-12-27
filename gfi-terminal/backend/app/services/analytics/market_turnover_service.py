class MarketTurnoverService:
    kind = "calculated"
    lookback = "previous_day"
    warning = "样本成交额单位为人民币元。变化仅比较相邻两个有记录日期的共同有效代码。"
    sql = """
        WITH days AS (
            SELECT date_ms, lag(date_ms) OVER (ORDER BY date_ms) AS previous_ms
            FROM (SELECT DISTINCT date_ms FROM base)
        ), amounts AS (
            SELECT date_ms, thscode, CAST(turnover AS DECIMAL(30,2)) AS amount
            FROM base WHERE valid
        ), daily AS (
            SELECT d.date_ms, d.previous_ms, count(a.amount) AS valid_count,
                   sum(a.amount) AS sample_total,
                   sum(a.amount) FILTER (right(a.thscode, 2)='SH') AS SH,
                   sum(a.amount) FILTER (right(a.thscode, 2)='SZ') AS SZ,
                   sum(a.amount) FILTER (right(a.thscode, 2)='BJ') AS BJ,
                   count(p.amount) AS comparable_count,
                   sum(a.amount) FILTER (p.amount IS NOT NULL) AS comparable_total,
                   sum(p.amount) AS previous_comparable_total
            FROM days d LEFT JOIN amounts a ON a.date_ms=d.date_ms
            LEFT JOIN amounts p ON p.thscode=a.thscode AND p.date_ms=d.previous_ms
            GROUP BY d.date_ms, d.previous_ms
        )
        SELECT *, 'CNY' AS currency, comparable_total - previous_comparable_total AS change,
               (comparable_total - previous_comparable_total) * 100 /
               nullif(previous_comparable_total,0) AS change_percent
        FROM daily
    """
