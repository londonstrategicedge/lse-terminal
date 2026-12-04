from datetime import datetime, timezone

import httpx
import pytest

from lse_terminal.engine.massive_history import (
    FINANCIAL_STATEMENTS, SEC_FIELDS, STOCK_SERIES, probe_stock_series,
    stock_series_request, stock_series_time,
)
from lse_terminal.providers.personal.base import MarketError
from lse_terminal.providers.personal.massive import Massive

CASES = [
    ("dividends", "/stocks/v1/dividends", "ex_dividend_date", "ticker", "ex_dividend_date", 5_000),
    ("splits", "/stocks/v1/splits", "execution_date", "ticker", "execution_date", 5_000),
    ("short_interest", "/stocks/v1/short-interest", "settlement_date", "ticker", "settlement_date", 50_000),
    ("short_volume", "/stocks/v1/short-volume", "date", "ticker", "date", 50_000),
    ("ipos", "/vX/reference/ipos", "listing_date", "ticker", "listing_date", 1_000),
    ("balance_sheets", "/stocks/financials/v1/balance-sheets", "filing_date", "tickers", "period_end", 50_000),
    ("income_statements", "/stocks/financials/v1/income-statements", "filing_date", "tickers", "period_end", 50_000),
    ("cash_flow_statements", "/stocks/financials/v1/cash-flow-statements", "filing_date", "tickers", "period_end", 50_000),
    ("sec_filings", "/stocks/filings/vX/index", "filing_date", "ticker", "filing_date", 10_000),
]


@pytest.mark.parametrize("product,path,date_field,query_ticker,sort_field,limit", CASES)
def test_stock_series_request_dates_symbol_sort_and_limit(product, path, date_field, query_ticker, sort_field, limit):
    start = datetime(2026, 1, 31, tzinfo=timezone.utc)
    end = datetime(2026, 2, 3, tzinfo=timezone.utc)
    endpoint, query = stock_series_request(product, "BRK.B", start, end, limit + 9999)
    assert endpoint == path
    expected = {query_ticker: "BRK.B", date_field + ".gte": "2026-01-31",
                date_field + ".lte": "2026-02-02", "limit": limit}
    if product == "ipos":
        expected.update(sort=sort_field, order="asc")
    else:
        expected["sort"] = sort_field + ".asc"
    if product == "sec_filings":
        expected["fields"] = SEC_FIELDS
    assert query == expected
    assert stock_series_request(product, "BRK.B", start, end, 25)[1]["limit"] == 25


@pytest.mark.parametrize("product", [case[0] for case in CASES])
def test_stock_series_timestamp_uses_exact_symbol_and_date(product):
    series = STOCK_SERIES[product]
    symbol_field = series.symbol_field
    symbols = ["BRK.A", "BRK.B"] if symbol_field == "tickers" else "BRK.B"
    row = {symbol_field: symbols, series.date_field: "2026-02-01", "period_end": "2025-12-31",
           "accession_number": "0000320193-25-000079"}
    stamp = datetime(2026, 2, 1, tzinfo=timezone.utc)
    assert stock_series_time(product, "BRK.B", row) == int(stamp.timestamp()) * 1_000_000_000
    with pytest.raises(MarketError, match="different stock"):
        stock_series_time(product, "BERK", row)
    wrong_shape = "BRK.B" if symbol_field == "tickers" else ["BRK.B"]
    with pytest.raises(MarketError, match="different stock"):
        stock_series_time(product, "BRK.B", {**row, symbol_field: wrong_shape})
    for invalid_day in (None, "20260201", "2026-02-01T00:00:00Z", "2026-02-31"):
        with pytest.raises(MarketError, match="valid date"):
            stock_series_time(product, "BRK.B", {**row, series.date_field: invalid_day})


@pytest.mark.parametrize("product,path,date_field,query_ticker,sort_field,limit", CASES)
def test_stock_series_probe_uses_bounded_authenticated_get(product, path, date_field, query_ticker, sort_field, limit):
    def fixture(request):
        assert request.method == "GET"
        assert request.url.host == "api.massive.com"
        assert request.url.path == path
        assert request.headers["Authorization"] == "Bearer fixture-stock-series-key"
        expected = {"limit": "1"}
        if product == "ipos":
            expected.update(sort=sort_field, order="desc")
        elif product == "sec_filings":
            expected.update(sort=sort_field + ".desc", ticker="AAPL", fields="accession_number,filing_date,ticker")
        else:
            expected.update(sort=sort_field + ".desc", fields=date_field)
        assert dict(request.url.params) == expected
        record = {date_field: "2025-10-31", "ticker": "AAPL", "accession_number": "0000320193-25-000079"}
        return httpx.Response(200, json={"status": "OK", "results": [record]})

    source = Massive("fixture-stock-series-key")
    headers = source.http.headers
    source.http.close()
    source.http = httpx.Client(base_url="https://api.massive.com", headers=headers, transport=httpx.MockTransport(fixture))
    try:
        assert probe_stock_series(product, source) == "available"
    finally:
        source.close()


def test_only_statements_reorder_filing_dates_and_index_requires_accession():
    assert FINANCIAL_STATEMENTS == {"balance_sheets", "income_statements", "cash_flow_statements"}
    with pytest.raises(MarketError, match="valid SEC accession"):
        stock_series_time("sec_filings", "AAPL", {"ticker": "AAPL", "filing_date": "2025-10-31"})
