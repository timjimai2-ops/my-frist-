"""Read only the local, last accepted securities catalog."""
import duckdb

from ..data_warehouse.stock_catalog import SOURCE, DATES
from .data_timestamp_service import from_ms, now


def lookup(path, *, keyword=None, code=None, exchange=None, page=1, page_size=10):
    with duckdb.connect(str(path), read_only=True) as db:
        if not db.sql("SELECT 1 FROM stock_universe LIMIT 1").fetchone():
            return None
        if code is not None:
            condition, args = "thscode = ?", [code]
        else:
            condition = "(thscode = ? OR ticker = ? OR contains(stock_name, ?))"
            args = [keyword.upper(), keyword, keyword]
        if exchange:
            condition += " AND exchange = ?"
            args.append(exchange)
        total = db.execute("SELECT count(*) FROM stock_universe WHERE " + condition, args).fetchone()[0]
        term = keyword or code
        result = db.execute(f"""
            SELECT thscode, ticker, stock_name AS name, exchange, asset_type, currency,
                   list_date, end_date, last_trade_date, last_delivery_date, source,
                   epoch_ms(fetched_at) AS fetched_at, epoch_ms(updated_at) AS updated_at,
                   source_timestamp_ms, batch_id
            FROM stock_universe WHERE {condition}
            ORDER BY CASE WHEN thscode=? THEN 0 WHEN ticker=? THEN 1
                          WHEN stock_name=? THEN 2 ELSE 3 END, thscode
            LIMIT ? OFFSET ?
        """, [*args, term.upper(), term, term, page_size, (page - 1) * page_size])
        fields = [d[0] for d in result.description]
        items = [dict(zip(fields, row)) for row in result.fetchall()]
    for item in items:
        for key in ("fetched_at", "updated_at"):
            item[key] = from_ms(item[key])
        missing = [field for field in DATES if item[field] is None]
        item.update(listing_status="unknown", suspension_status="unknown", delisting_status="unknown",
                    missing_fields=missing, completeness_status="partial", data_quality="partial")
    return dict(data_source=SOURCE, fetched_at=now(), completeness_status="partial",
                data_quality="partial", missing_fields=sorted({k for i in items for k in i["missing_fields"]}),
                items=items, total=total, page=page, page_size=page_size)
