from ..market.data_timestamp_service import from_ms


def check_window(db, stage, calendar=None):
    """Calendar must cover the intended window and any bridge from the previous load."""
    observed = dict(db.execute(f"""
        SELECT thscode, list(distinct date_ms ORDER BY date_ms)
        FROM {stage} GROUP BY thscode
    """).fetchall())
    days = sorted({d for dates in observed.values() for d in dates})
    if len(days) > 10:
        raise ValueError("More than ten daily sessions in recent dump")
    previous = db.sql("SELECT max(date_ms) FROM stock_daily_k").fetchone()[0]
    if previous is not None and previous > days[-1]:
        raise ValueError("Stale incremental window")
    verified = calendar is not None
    reference = sorted(set(calendar)) if verified else days
    if not set(days).issubset(reference) or any(
        type(d) is not int or d % 86400000 != 57600000 or not from_ms(d)
        or from_ms(d).weekday() >= 5 for d in reference
    ):
        raise ValueError("Invalid trading dates")
    expected = reference[-10:]
    if days[0] < expected[0]:
        raise ValueError("Window not aligned to supplied calendar")
    bridge = [d for d in reference if previous is not None and previous < d < days[0]]
    bridge_unknown = previous is not None and previous < days[0] and (
        not verified or previous < reference[0])
    coverage = {}
    candidates = set(observed)
    candidates.update(row[0] for row in db.execute("""
        SELECT thscode FROM stock_universe WHERE asset_type='a-share'
        UNION SELECT DISTINCT thscode FROM stock_daily_k
    """).fetchall())
    for code in sorted(candidates):
        dates = observed.get(code, [])
        coverage[code] = {
            "count": len(dates), "first_ms": min(dates, default=None),
            "last_ms": max(dates, default=None),
            "missing": sorted(set(expected) - set(dates)),
        }
    return dict(coverage=coverage, calendar_supplied=verified, observed_days=days,
                missing_sessions=sorted(set(expected) - set(days)), bridge_gaps=bridge,
                bridge_unknown=bridge_unknown, previous_last_ms=previous,
                completeness=sum(len(ds) for ds in observed.values()) / (10 * len(candidates)))
