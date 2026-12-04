"""Dated stock records supported by Massive's historical REST importer."""
from datetime import date, datetime, timedelta, timezone
import re
from typing import NamedTuple

from lse_terminal.providers.personal.base import MarketError


class StockSeries(NamedTuple):
    path: str
    date_field: str
    symbol_field: str = "ticker"
    sort_field: str = ""
    max_limit: int = 50_000

    @property
    def sort_key(self):
        return self.sort_field or self.date_field


STOCK_SERIES = {
    "dividends": StockSeries("/stocks/v1/dividends", "ex_dividend_date", max_limit=5_000),
    "splits": StockSeries("/stocks/v1/splits", "execution_date", max_limit=5_000),
    "short_interest": StockSeries("/stocks/v1/short-interest", "settlement_date"),
    "short_volume": StockSeries("/stocks/v1/short-volume", "date"),
    "ipos": StockSeries("/vX/reference/ipos", "listing_date", max_limit=1_000),
    "balance_sheets": StockSeries("/stocks/financials/v1/balance-sheets", "filing_date", "tickers", "period_end"),
    "income_statements": StockSeries("/stocks/financials/v1/income-statements", "filing_date", "tickers", "period_end"),
    "cash_flow_statements": StockSeries("/stocks/financials/v1/cash-flow-statements", "filing_date", "tickers", "period_end"),
    "sec_filings": StockSeries("/stocks/filings/vX/index", "filing_date", max_limit=10_000),
}
FINANCIAL_STATEMENTS = frozenset(name for name, series in STOCK_SERIES.items() if series.sort_key != series.date_field)
SEC_FIELDS = "accession_number,cik,filing_date,filing_url,form_type,issuer_name,ticker"
ACCESSION = re.compile(r"[0-9]{10}-[0-9]{2}-[0-9]{6}")


def _sort(product, direction):
    series = STOCK_SERIES[product]
    if product == "ipos":
        return {"sort": series.sort_key, "order": direction}
    return {"sort": series.sort_key + "." + direction}


def _stock_day(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except (ValueError, TypeError):
        pass
    return None


def probe_stock_series(product, source):
    from lse_terminal.providers.personal.massive_history import historical_get

    series = STOCK_SERIES[product]
    # A single representative result verifies the protected endpoint.
    params = {"limit": 1, **_sort(product, "desc")}
    if product == "sec_filings":
        params.update(ticker="AAPL", fields="accession_number,filing_date,ticker")
    elif product != "ipos":
        params["fields"] = series.date_field
    rows = historical_get(source, series.path, params, timeout=5).get("results", [])
    if not isinstance(rows, list) or len(rows) > 1:
        raise MarketError("Massive returned an unreadable access check.", 502)
    if not rows or not isinstance(rows[0], dict) or _stock_day(rows[0].get(series.date_field)) is None:
        return "missing"
    if product == "sec_filings":
        stock_series_time(product, "AAPL", rows[0])
    return "available"


def stock_series_request(product, symbol, start, end, limit):
    series = STOCK_SERIES[product]
    field = series.date_field
    # The financial statements filter on filing_date but only support
    # period_end sorting. The importer orders the validated filing dates locally.
    params = {series.symbol_field: symbol, field + ".gte": start.date().isoformat(),
              field + ".lte": (end - timedelta(days=1)).date().isoformat(),
              "limit": min(limit, series.max_limit), **_sort(product, "asc")}
    if product == "sec_filings":
        params["fields"] = SEC_FIELDS
    return series.path, params


def stock_series_time(product, symbol, row):
    series = STOCK_SERIES[product]
    tickers = row.get(series.symbol_field) if isinstance(row, dict) else None
    matches = (isinstance(tickers, list) and symbol in tickers if series.symbol_field == "tickers"
               else isinstance(tickers, str) and symbol == tickers)
    if not matches:
        raise MarketError("Massive returned records for a different stock.", 502)
    parsed = _stock_day(row.get(series.date_field))
    if parsed is None:
        raise MarketError("Massive returned a stock record without a valid date.", 502)
    if product == "sec_filings":
        accession = row.get("accession_number")
        if not isinstance(accession, str) or not ACCESSION.fullmatch(accession):
            raise MarketError("Massive returned a filing without a valid SEC accession number.", 502)
    return int(datetime.combine(parsed, datetime.min.time(), timezone.utc).timestamp()) * 1_000_000_000
