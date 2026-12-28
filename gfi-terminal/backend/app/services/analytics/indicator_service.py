WINDOWS = (5, 10, 20, 60, 120, 250)


def averages():
    return ", ".join(
        f"CASE WHEN count(*) OVER ({frame}) = {n} THEN round(avg(close_price) OVER ({frame}),8) END AS ma{n}"
        for n in WINDOWS
        for frame in [f"PARTITION BY thscode ORDER BY date_ms ROWS BETWEEN {n-1} PRECEDING AND CURRENT ROW"]
    )


class IndicatorService:
    kind = "calculated"
    lookback = "ma"
    warning = "未复权日线，除权除息会影响均线。有效记录不足时留空。"
    sql = f"SELECT thscode,date_ms,close_price,adjusted,{averages()} FROM base WHERE valid"
