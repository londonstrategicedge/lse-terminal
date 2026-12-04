from lse_terminal.engine.import_identity import catalogue_rows


def test_index_ticker_is_searchable_without_rewriting_vault_symbol():
    rows = [
        {"symbol": "XNDX.IDX", "name": "US Tech 100 with dividends"},
        {"symbol": "NDX.IDX", "name": "US Tech 100"},
        {"symbol": "SPX.IDX", "name": "US 500"},
    ]
    assert catalogue_rows(rows, "index", "NDX")[0]["symbol"] == "NDX.IDX"
    hit, = catalogue_rows(rows, "index", "Nasdaq-100")
    assert (hit["symbol"], hit["ticker"], hit["category"]) == ("NDX.IDX", "NDX", "Indices")
    sp500, = catalogue_rows(rows, "index", "S&P 500")
    assert sp500["symbol"] == "SPX.IDX"
    assert catalogue_rows(rows, "stocks", "Nasdaq-100") == []


def test_alias_and_stock_country_use_distinct_identity_and_real_art():
    futures = [{"symbol": "SP500.F", "name": "S&P 500 Futures"}]
    hit, = catalogue_rows(futures, "futures", "ES.F")
    assert hit["symbol"] == hit["ticker"] == "SP500.F"
    assert catalogue_rows(futures, "stocks", "ES.F") == []
    stocks = [{"symbol": "SHEL", "name": "Shell plc"},
              {"symbol": "SHEL.UK", "name": "Shell plc"}]
    us, uk = catalogue_rows(stocks, "stocks", "SHEL")
    assert us["photo"] != uk["photo"]
    assert uk["symbol"] == "SHEL.UK" and uk["ticker"] == "SHEL"
    assert catalogue_rows(stocks, "stocks", "Shell United Kingdom") == [uk]
    assert "photo" not in catalogue_rows(stocks, "fx")[0]
    unknown, = catalogue_rows([{"symbol": "SAP.EU", "name": "SAP SE"}], "stocks", "SAP")
    assert unknown["listing_market"] == "eu_stocks" and "photo" not in unknown


def test_compact_fx_query_and_exotic_pair_use_exact_catalogue_photo():
    rows = [{"symbol": "EUR/HUF", "name": "Euro / Hungarian Forint"},
            {"symbol": "USD/PLN", "name": "US Dollar / Polish Złoty"}]
    hit, = catalogue_rows(rows, "fx", "usdpln")
    assert hit["symbol"] == "USD/PLN"
    assert hit["photo"]["light"] == "https://londonstrategicedge.com/market_photos/forex/USD_PLN.webp"
    assert catalogue_rows(rows, "fx", "usd pln") == [hit]
    assert catalogue_rows(rows, "fx", "Polish zloty") == [hit]


def test_v3_search_and_photos_respect_raw_market_identity():
    from lse_terminal.engine.import_identity import catalogue_query

    assert catalogue_query("forex", "usd pln") == "USD/PLN"
    assert catalogue_query("forex", "usdpln") == "USD/PLN"
    assert catalogue_query("indices", "NDX.IDX") == "NDX"
    assert catalogue_query("indices", "S&P 500") == "SPX"
    assert catalogue_query("futures", "ES.F") == "SP500"
    assert catalogue_query("stocks", "ES.F") == "ES.F"
    assert catalogue_query("crypto", "BTC/USD") == "BTC/USD"
    assert catalogue_query("uk_stocks", "SHEL.UK") == "SHEL"
    fx, = catalogue_rows([{"symbol":"USD_PLN","name":"USD/PLN"}], "forex")
    assert fx["symbol"] == "USD_PLN" and fx["ticker"] == "USD/PLN" and fx["photo"]
    native = {"symbol":"ABX","name":"Barrick Mining",
              "photo":{"light":"/v3/photo/company/40/light?v=aabb","dark":"/v3/photo/company/40/dark?v=aabb"}}
    ca, = catalogue_rows([native], "ca_stocks")
    us, = catalogue_rows([{"symbol":"ABX","name":"Abacus Global Management"}], "us_stocks")
    assert ca["listing_market"] == "ca_stocks" and ca["ticker"] == "ABX"
    assert ca["photo"]["light"].endswith("/company/40/light.webp?v=aabb")
    assert us["photo"] != ca["photo"]
    unknown, = catalogue_rows([{"symbol":"ABX","name":"Canadian listing"}], "ca_stocks")
    assert "photo" not in unknown


def test_same_ticker_keeps_distinct_provider_ids():
    rows = [{"symbol": "TEST", "pair_id": "id-1"}, {"symbol": "TEST", "pair_id": "id-2"},
            {"symbol": "TEST", "pair_id": "id-1"}]
    assert [row["pair_id"] for row in catalogue_rows(rows, "us_stocks")] == ["id-1", "id-2"]
