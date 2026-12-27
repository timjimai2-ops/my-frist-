from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.schemas.market import Stock
from .data_quality.validation import validate
from .data_timestamp_service import SH, now, session_day


@dataclass
class Checkpoint:
    """In-process only. Keep the validated raw page boundaries for a single run."""
    universe: tuple | None = None
    rows: list[dict] = field(default_factory=list)
    pages: list[dict] = field(default_factory=list)
    total: int | None = None


@dataclass
class Batch:
    stocks: dict[str, Stock]
    rows: dict[str, dict]
    issues: list[str]
    timestamp: int | None
    expected: int | None
    fetched: int
    quality: dict
    trading_date: date | None
    fetched_at: datetime
    pages: list[dict]


def select(stocks, rows, *, verified=False, suspended=(), issues=(), timestamp=None,
           total=None, trading_date=None, fetched_at=None, pages=(), calendar=None):
    # verified attests eligibility, trading calendar, target session and suspension checks.
    problems = set(issues)
    if not verified:
        problems.add("session_and_suspension_unverified")
    eligible = {c: s for c, s in stocks.items() if c not in suspended}
    if total is not None and total != len(stocks):
        problems.add("universe_mismatch")
    fetched_at = fetched_at or now()
    if fetched_at.tzinfo is None:
        raise ValueError("A timezone-aware collection time is required")
    fetched_at = fetched_at.astimezone(SH)
    if trading_date is not None:
        confirmed = session_day(trading_date, *calendar) if calendar else None
        if confirmed is not True:
            problems.add("outside_calendar" if confirmed is False else "calendar_unverified")
            trading_date = None
    valid, quality = validate(eligible, rows, suspended, timestamp, trading_date, fetched_at, problems)
    return Batch(eligible, valid, sorted(problems), timestamp, total, len(rows),
                 quality, trading_date, fetched_at, list(pages))


async def collect(fetch, stocks, issues, *, page_budget=1, checkpoint=None):
    if not 1 <= page_budget <= 100:
        raise ValueError("Invalid page budget")
    cp = checkpoint or Checkpoint()
    scope = tuple(sorted((code, stock.updated_at) for code, stock in stocks.items()))
    if cp.universe is not None and cp.universe != scope:
        raise ValueError("Checkpoint universe changed")
    if cp.pages and (now() - cp.pages[0]["fetched_at"] >= timedelta(seconds=60)
                     or cp.pages[0]["fetched_at"].date() != now().date()):
        raise ValueError("Checkpoint expired")
    cp.universe = scope
    problems = list(issues)
    for _ in range(page_budget):
        offset = len(cp.rows)
        if offset == cp.total:
            break
        try:
            data = await fetch(offset)
            fetched_at = now()
            page = data["item"]
            count = data["total"]
            if type(count) is not int or count < 0 or (cp.total is not None and cp.total != count):
                problems.append("unstable_total")
                break
            if (not isinstance(page, list) or not page or offset + len(page) > count
                    or not all(isinstance(row, dict) for row in page)):
                problems.append("invalid_page")
                break
            cp.total = count
            cp.pages.append({"offset": offset, "count": len(page), "fetched_at": fetched_at,
                             "data_timestamp": data.get("timestamp")})
            cp.rows.extend(page)
        except (ValueError, KeyError, TypeError) as exc:
            if not cp.rows:
                raise
            problems.append(str(exc) if isinstance(exc, UpstreamFailure) else "invalid_page")
            break
    if len(cp.rows) != cp.total:
        problems.append("pages_incomplete")
    stamp = cp.pages[0]["data_timestamp"] if cp.pages else None
    if any(p["data_timestamp"] != stamp for p in cp.pages):
        problems.append("different_page_times")
        stamp = None
    return select(stocks, cp.rows, issues=problems, timestamp=stamp, total=cp.total,
                  fetched_at=cp.pages[-1]["fetched_at"] if cp.pages else None, pages=cp.pages)


class UpstreamFailure(ValueError):
    """Only safe error categories may cross the API boundary."""
