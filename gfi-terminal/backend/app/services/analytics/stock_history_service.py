class StockHistoryService:
    kind = "direct"
    lookback = "none"
    warning = "未复权日线，缺失日期未补值。"
    sql = """
        SELECT thscode, date_ms, open_price, high_price, low_price, close_price,
               volume, turnover, currency, adjusted, "interval", source, batch_id
        FROM base WHERE valid
    """
