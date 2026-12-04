"""Representative pricing evidence from free authenticated Databento metadata."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import time

from .lse_import import ImportProblem
from lse_terminal.providers.personal.base import utc

SAMPLE_AGE_DAYS = 14
PREFERRED = ("ohlcv-1d", "ohlcv-1h", "ohlcv-1m", "ohlcv-1s", "trades")


def quote_cost(source, params):
    pricing = {key: value for key, value in params.items() if key != "stype_out"}
    raw = source._post_json("metadata.get_cost", pricing, parse_float=Decimal)
    try:
        cost = Decimal(str(raw))
    except InvalidOperation:
        cost = None
    if cost is None or not cost.is_finite() or cost < 0 or abs(cost.as_tuple().exponent) > 128:
        raise ImportProblem("Databento did not confirm a valid archive cost.", 502)
    return cost


def sample_parameters(dataset, schemas, now=None):
    today = (now or datetime.now(timezone.utc)).replace(hour=0, minute=0, second=0, microsecond=0)
    oldest = today - timedelta(days=SAMPLE_AGE_DAYS)
    entries = {row["id"]: row for offered in schemas.values() for row in offered}
    order = dict.fromkeys([*PREFERRED, *entries])
    for schema in order:
        if schema not in entries:
            continue
        row = entries[schema]
        end = min(today, utc(row["end"]).replace(hour=0, minute=0, second=0, microsecond=0))
        start = end - timedelta(days=1)
        while start.weekday() >= 5:
            start -= timedelta(days=1)
        if start < max(oldest, utc(row["start"])):
            continue
        end = start + timedelta(days=1)
        return {"dataset": dataset, "symbols": "ALL_SYMBOLS", "stype_in": "raw_symbol",
                "schema": schema, "start": start.isoformat(), "end": end.isoformat()}
    return None


def pricing_sample(source, dataset, schemas, deadline):
    """Read metadata only and quote a single whole, nonempty sample window."""
    params = sample_parameters(dataset, schemas)
    if params is None or source.closed:
        return None
    if time.monotonic() >= deadline:
        raise TimeoutError
    # Midnight aligns both the daily and ten-minute rounding modes documented
    # for metadata.get_record_count. A zero count confers no price evidence.
    rows = source._post_json("metadata.get_record_count", params)
    if type(rows) is not int or rows <= 0 or source.closed:
        return None
    if time.monotonic() >= deadline:
        raise TimeoutError
    cost = quote_cost(source, params)
    return {"usd": "0" if not cost else format(cost, "f"),
            **{key: params[key] for key in ("schema", "start", "end")}}
