from app.schemas.market import MarketResult
from .snapshot_service import UpstreamFailure
from .data_quality.anomaly import number
from .data_timestamp_service import now
from .stock_universe_service import code_of


def breadth(batch):
    issues = list(batch.issues)
    changes = [r["price_change_ratio_pct"] for r in batch.rows.values()
               if number(r.get("price_change_ratio_pct"))]
    n = len(changes)
    if n != len(batch.rows):
        issues.append("missing_change")
    up = sum(x > 0 for x in changes)
    down = sum(x < 0 for x in changes)
    size = len(batch.stocks)
    return MarketResult(
        kind="calculated", status="unavailable" if not n else batch.quality["status"],
        fetched_at=batch.fetched_at, trading_date=batch.trading_date,
        data_timestamp=batch.timestamp, issues=issues,
        data={"quality": batch.quality, "pages": batch.pages,
              "scope": "sample" if issues else "A-share", "valid": n, "universe": size,
              "received": batch.fetched, "snapshot_total": batch.expected,
              "coverage": n / size if size else None,
              "up": up if n else None, "down": down if n else None,
              "flat": n - up - down if n else None,
              "up_ratio": up / n if n else None, "down_ratio": down / n if n else None,
              "up_down_ratio": up / down if down else None},
    )


async def limits(fetch, day):
    issues, timestamps, sets = [], {}, {}
    counts = {"limit_up": None, "limit_down": None}
    for side in ("up", "down"):
        codes = set()
        total = None
        try:
            for page in range(1, 4):
                data = await fetch(side, day, page)
                meta = data["pagination"]
                if (meta["page"] != page or meta["size"] != 200 or
                        (total is not None and meta["total"] != total)):
                    raise ValueError
                total = meta["total"]
                if type(total) is not int or total < 0:
                    raise ValueError
                timestamps[side] = data.get("timestamp")
                items = data["item"]
                if len(items) != min(200, total - (page - 1) * 200):
                    raise ValueError
                codes.update(code_of(row) for row in items)
                if page * 200 >= total:
                    if None in codes or len(codes) != total or meta["pages"] not in (
                            (0, 1) if total == 0 else (page,)):
                        raise ValueError
                    counts["limit_" + side] = total
                    sets[side] = codes
                    break
            else:
                issues.append(side + ":page_budget")
        except (ValueError, KeyError, TypeError) as exc:
            reason = str(exc) if isinstance(exc, UpstreamFailure) else "invalid_pool"
            issues.append(side + ":" + reason)
    if len(sets) == 2 and sets["up"] & sets["down"]:
        issues.append("pool_conflict")
        counts = dict.fromkeys(counts)
        sets.clear()
    stamps = [s for s in timestamps.values() if s is not None]
    return MarketResult(kind="calculated", trading_date=day, issues=issues,
                        fetched_at=now() if stamps else None, data_frequency="daily_pool",
                        data_timestamp=max(stamps, default=None),
                        status="unavailable" if not sets else "partial" if issues else "complete",
                        data={**counts, "pool_timestamps": timestamps, "scope": "official_pools"})
