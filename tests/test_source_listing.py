"""A connected source's lists made readable (engine/source_listing.py): our archive's names and photos on a vendor's
tickers, the exchange in words, a search by company name. The fixtures are the vendor's own spellings and
descriptions as read on 2026-12-09."""
import json
import threading
import time
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lse_terminal.engine import personal_feeds, source_listing as sl
from lse_terminal.providers.personal.databento import Databento, dataset_name
from lse_terminal.engine.registry import Registry

PHOTO = {"light": "https://api.londonstrategicedge.com/catalogue-photos/company/1330/light.webp?v=39ad8be0dba8",
         "dark": "https://api.londonstrategicedge.com/catalogue-photos/company/1330/dark.webp?v=39ad8be0dba8"}
ARCHIVE = {
    "A": ["Agilent Technologies, Inc. Common Stock", PHOTO],
    "AAA": ["Alternative Access First Priority CLO Bond ETF", PHOTO],
    "AAC": ["Ares Acquisition Corporation III Class A Ordinary Shares", {}],
    "AAC=": ["Ares Acquisition Corporation III Units, each consisting of one Class A ordinary share", {}],
    "AAC+": ["Ares Acquisition Corporation III Redeemable warrants", {}],
    "ABR-D": ["Arbor Realty Trust 6.375% Series D Cumulative Redeemable Preferred Stock", PHOTO],
    "AHL.PRD": ["Aspen Insurance Holdings Limited 5.625% Preference Shares", {}],
    "AGM.A": ["Federal Agricultural Mortgage Corporation Common Stock", PHOTO],
    "AIIA^": ["AI Infrastructure Acquisition Corp. Rights", {}],
    "AAPL": ["Apple Inc. - Common Stock", PHOTO],
    "APLE": ["Apple Hospitality REIT, Inc. Common Shares", {}],
    "MLP": ["Maui Land & Pineapple Company, Inc. Common Stock", {}],
    "GOOGL": ["Alphabet Inc. - Class A Common Stock", PHOTO],
}


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    """Each test its own profile and an empty listing; no test asks the network unless it says so."""
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(sl, "_state", {"rows": None, "at": 0.0, "tried": 0.0, "busy": False})
    monkeypatch.setattr(sl, "_arrived", threading.Event())
    monkeypatch.setattr(sl, "_fetch", lambda: dict(ARCHIVE) | {f"ZZ{i}": [f"Filler {i}", {}] for i in range(1000)})
    yield


def held(monkeypatch, rows=ARCHIVE):
    monkeypatch.setattr(sl, "_state", {"rows": dict(rows), "at": time.time(), "tried": time.time(), "busy": False})


def test_a_plain_share_loses_only_the_words_every_share_ends_in():
    assert sl.short_name("Agilent Technologies, Inc. Common Stock") == "Agilent Technologies, Inc."
    assert sl.short_name("Apple Inc. - Common Stock") == "Apple Inc."
    assert sl.short_name("Alphabet Inc. - Class A Common Stock") == "Alphabet Inc. - Class A"
    assert sl.short_name("Ares Acquisition Corporation III Class A Ordinary Shares") == "Ares Acquisition Corporation III Class A"
    # what says the thing is not the plain share stays whole
    for name in ("Alternative Access First Priority CLO Bond ETF", "Armada Acquisition Corp. III - Units",
                 "Arbor Realty Trust 6.375% Series D Cumulative Redeemable Preferred Stock", "Common Stock"):
        assert sl.short_name(name) == name


def test_new_yorks_suffixes_are_read_as_our_archive_spells_them():
    rows = ARCHIVE
    assert sl.ours("A", rows)[0].startswith("Agilent")
    assert sl.ours("AAC U", rows)[0].startswith("Ares Acquisition Corporation III Units")
    assert sl.ours("AAC WS", rows)[0].endswith("warrants")
    assert sl.ours("ABR PRD", rows)[0].startswith("Arbor Realty Trust 6.375% Series D")
    assert sl.ours("AHL PRD", rows)[0].startswith("Aspen")           # our other spelling of a preferred, .PRD
    assert sl.ours("AGM A", rows)[0].startswith("Federal Agricultural")  # a class is .A, never the preferred -A
    assert sl.ours("AIIA RT", rows)[0].endswith("Rights")
    assert sl.spellings("XYZ PRAWI")[1] == "XYZ-A#" and sl.spellings("XYZ WSA")[1] == "XYZ+A"
    assert sl.spellings("XYZ WI")[1] == "XYZ#" and sl.spellings("XYZ CL")[1] == "XYZ*"
    assert sl.ours("AAC+", rows) and sl.ours("ABR-D", rows)          # Nasdaq's feeds spell them our way already
    assert sl.ours("NOSUCH", rows) is None and sl.ours("ATEST A", rows) is None


def test_a_shared_feed_is_named_for_itself_not_for_its_first_publisher():
    opra = [{"venue": v, "description": d} for v, d in (("AMXO", "OPRA - NYSE American Options"), ("XCBO", "OPRA - Cboe Options"))]
    assert dataset_name(opra, "OPRA.PILLAR") == "OPRA"
    basic = [{"venue": "XCHI", "description": "DBEQ Basic - NYSE Texas"}, {"venue": "IEXG", "description": "DBEQ Basic - IEX"},
             {"venue": "DBEQ", "description": "Databento US Equities Basic - Consolidated"}]
    assert dataset_name(basic, "DBEQ.BASIC") == "Databento US Equities Basic"
    trades = [{"venue": "FINY", "description": "FINRA/NYSE TRF"}, {"venue": "XNYS", "description": "NYSE Trades"},
              {"venue": "EQUS", "description": "NYSE Trades - Consolidated"}]
    assert dataset_name(trades, "XNYS.TRADES") == "NYSE Trades"
    ice = [{"venue": "IFEU", "description": "ICE Europe Commodities"}, {"venue": "XOFF", "description": "ICE Europe - Off-Market Trades"}]
    assert dataset_name(ice, "IFEU.IMPACT") == "ICE Europe Commodities"
    assert dataset_name([{"venue": "ARCX", "description": "NYSE Arca Integrated"}], "ARCX.PILLAR") == "NYSE Arca Integrated"
    assert dataset_name([], "NEW.FEED") == "NEW.FEED"
    assert dataset_name([{"venue": "AAAA", "description": "One thing"}, {"venue": "BBBB", "description": "Another"}], "NEW.FEED") == "NEW.FEED"


def test_a_dataset_says_its_exchange_and_its_kind_in_words():
    markets = [
        {"id": "GLBX.MDP3", "name": "CME Globex MDP 3.0", "venues": ["GLBX"]},
        {"id": "ARCX.PILLAR", "name": "NYSE Arca Integrated", "venues": ["ARCX"]},
        {"id": "OPRA.PILLAR", "name": "OPRA", "venues": ["AMXO", "ARCO", "XCBO"]},
        {"id": "XNAS.BASIC", "name": "Nasdaq Basic", "venues": ["EQUS", "FINC", "FINN", "XBOS", "XNAS", "XPSX"]},
        {"id": "EQUS.MINI", "name": "Databento US Equities Mini", "venues": ["EQUS"]},
        {"id": "DBIX.CORE", "name": "CGIF", "venues": ["MAIN", "MSCI"]},
        {"id": "XHKG.OMDC", "name": "HKEX", "venues": ["XHKG"]},
        {"id": "NEW.FEED", "name": "NEW.FEED", "venues": ["NEWX"]},
    ]
    told = sl.describe("databento", markets)
    by = {m["id"]: m for m in told}
    assert [m["kind"] for m in told] == ["US stocks and ETFs"] * 3 + ["US options", "Futures", "Indices", "Other", "Other"]
    # the exchanges most people come for stand first in their group, the rest by name
    assert [m["id"] for m in told][:3] == ["ARCX.PILLAR", "EQUS.MINI", "XNAS.BASIC"]
    lead = sl.describe("databento", [{"id": i, "name": n, "venues": []} for i, n in (
        ("OCEA.MEMOIR", "Blue Ocean ATS MEMOIR"), ("ARCX.PILLAR", "NYSE Arca Integrated"), ("XNYS.PILLAR", "NYSE Integrated"),
        ("XNAS.ITCH", "Nasdaq TotalView-ITCH"), ("BATS.PITCH", "Cboe BZX Depth"))])
    assert [m["id"] for m in lead] == ["XNAS.ITCH", "XNYS.PILLAR", "ARCX.PILLAR", "OCEA.MEMOIR", "BATS.PITCH"]
    assert by["ARCX.PILLAR"]["exchange"] == "NYSE Arca" and by["ARCX.PILLAR"]["venues"] == ["ARCX"]
    assert by["GLBX.MDP3"]["exchange"] == "CME Group (CME, CBOT, NYMEX, COMEX)"
    assert by["OPRA.PILLAR"]["exchange"] == "3 US options exchanges"
    assert by["XNAS.BASIC"]["exchange"] == "Nasdaq Texas, Nasdaq, Nasdaq PSX"   # the reporting codes are not places
    assert by["EQUS.MINI"]["exchange"] == "Databento's combined US feed"
    assert by["DBIX.CORE"]["name"] == "Cboe Global Indices Feed" and by["DBIX.CORE"]["exchange"] == "Cboe's index feed"
    assert by["XHKG.OMDC"]["exchange"] == "Hong Kong Stock Exchange"
    assert by["NEW.FEED"]["exchange"] == "NEWX" and by["NEW.FEED"]["name"] == "NEW.FEED"   # unknown: the vendor's own, unguessed
    # a source that says no venues (Massive, Rithmic) is passed as it came
    plain = [{"id": "stocks", "name": "Stocks"}]
    assert sl.describe("massive", plain) is plain


def test_rows_take_our_name_and_photo_and_keep_what_the_vendor_sent(monkeypatch):
    held(monkeypatch)
    page = {"items": [{"symbol": s, "name": s} for s in ("A", "AAC U", "ABR PRD", "ATEST")], "next": "40", "refreshing": False}
    out = sl.dress("databento", "ARCX.PILLAR", page)
    a, unit, preferred, unknown = out["items"]
    assert a == {"symbol": "A", "name": "Agilent Technologies, Inc.", "title": "Agilent Technologies, Inc. Common Stock", "photo": PHOTO}
    assert unit["symbol"] == "AAC U" and unit["name"].startswith("Ares Acquisition Corporation III Units") and "photo" not in unit
    assert preferred["photo"] == PHOTO
    assert unknown == {"symbol": "ATEST", "name": "ATEST"}
    assert out["next"] == "40" and out["refreshing"] is False
    assert page["items"][0] == {"symbol": "A", "name": "A"}          # the provider's own answer is not written on


def test_a_contract_and_an_option_are_said_in_words(monkeypatch):
    held(monkeypatch)
    today = date(2026, 12, 9)
    assert sl.contract("ESZ6", today) == "E-mini S&P 500 · Dec 2026"
    assert sl.contract("MNQH27", today) == "Micro E-mini Nasdaq-100 · Mar 2027"
    assert sl.contract("CLF7", today) == "WTI Crude Oil · Jan 2027"
    assert sl.contract("GCG4", today) == "Gold · Feb 2034"            # a digit already gone is the next decade's
    assert sl.contract("GCZ4", date(2025, 3, 1)) == "Gold · Dec 2034" and sl.contract("GCZ5", date(2025, 3, 1)) == "Gold · Dec 2025"
    assert sl.contract("ESZ6-ESH7", today) == "E-mini S&P 500 · Dec 2026 / Mar 2027 spread"
    assert sl.contract("ESZ9 C2400", today) == "E-mini S&P 500 · Dec 2029 · 2400 Call"
    assert sl.contract("CLF7 P62.5", today) == "WTI Crude Oil · Jan 2027 · 62.5 Put"
    # what is not known for sure keeps the vendor's spelling alone
    for other in ("QQQZ6", "ES.FUT", "ESZ6-NQZ6", "UD:1V: GN 2561117", "QQQZ6 C100", "ESZ6-ESH7-ESM7", ""):
        assert sl.contract(other, today) == ""
    futures = sl.dress("databento", "GLBX.MDP3", {"items": [{"symbol": "ESZ6", "name": "ESZ6"}, {"symbol": "UD:1V: GN 2561117", "name": "UD:1V: GN 2561117"}]})
    assert futures["items"][0]["name"].startswith("E-mini S&P 500 · Dec 20") and futures["items"][1]["name"] == "UD:1V: GN 2561117"
    words, photo = sl.option("AAPL  261218C00200000", ARCHIVE)
    assert words == "Apple Inc. · 18 Dec 2026 · 200 Call" and photo == PHOTO
    assert sl.option("ZZZZ  270115P00012500", ARCHIVE) == ("ZZZZ · 15 Jan 2027 · 12.5 Put", {})
    assert sl.option("AAPL261218C00200000", ARCHIVE) == ("", {}) and sl.option("AAPL  269918C00200000", ARCHIVE) == ("", {})
    row = sl.dress("databento", "OPRA.PILLAR", {"items": [{"symbol": "AAPL  261218C00200000", "name": "AAPL  261218C00200000"}]})["items"][0]
    assert row["name"] == "Apple Inc. · 18 Dec 2026 · 200 Call" and row["photo"] == PHOTO


def test_a_search_finds_the_company_by_its_name_and_the_ticker_first(monkeypatch):
    held(monkeypatch)
    symbols = sorted(["A", "AAA", "AAC", "AAC U", "AAC WS", "AAPL", "APLE", "MLP", "GOOGL", "APP"])
    found = [row["symbol"] for row in sl.by_name(symbols, "apple", "", 40)["items"]]
    assert found == ["AAPL", "APLE", "MLP"]              # names that start with it, then a word inside one ("Pineapple" is no word start)
    assert [row["symbol"] for row in sl.by_name(symbols, "AA", "", 40)["items"]][:3] == ["AA" if "AA" in symbols else "AAA", "AAC", "AAPL"][:3]
    assert sl.by_name(symbols, "aapl", "", 40)["items"][0]["symbol"] == "AAPL"   # the exact ticker first of all
    # "Apple Hospitality REIT, Inc. Common Shares" is not a hit for "ares": the share's own words are not searched
    assert [row["symbol"] for row in sl.by_name(symbols, "ares", "", 40)["items"]] == ["AAC", "AAC U", "AAC WS"]
    first = sl.by_name(symbols, "a", "", 2)
    assert [row["symbol"] for row in first["items"]] == ["A", "AAA"] and first["next"] == "2"
    assert sl.by_name(symbols, "a", first["next"], 2)["items"][0]["symbol"] == "AAC"
    assert sl.by_name(symbols, "nothing-like-it", "", 40) == {"items": [], "next": ""}
    assert sl.by_name(symbols, "  ", "", 40) is None and sl.by_name([], "apple", "", 40) is None and sl.by_name(symbols, "a", "x", 40) is None


def test_the_archive_is_read_once_kept_a_day_and_never_waited_on_for_long(monkeypatch, tmp_path):
    calls = []
    gate = threading.Event()

    def fetch():
        calls.append(time.time())
        gate.wait(5)
        return dict(ARCHIVE) | {f"ZZ{i}": [f"Filler {i}", {}] for i in range(1000)}

    started = time.time()
    first = sl.listing(0.05, fetch)                      # nothing held: the bundled directory answers, at once
    assert time.time() - started < 2 and "AAPL" in first and first["AAPL"][0] == "Apple Inc."
    assert "ZZ7" not in first                            # the bundle does not hold it; the archive does
    gate.set()
    assert sl._arrived.wait(5)
    second = sl.listing(0, fetch)
    assert second["ZZ7"] == ["Filler 7", {}] and second["AAPL"][0] == "Apple Inc. - Common Stock"
    assert "SPY" in second                               # what only the bundle holds still names
    assert len(calls) == 1 and sl.listing(0, fetch) and len(calls) == 1   # held for the day
    saved = json.loads((tmp_path / sl.CACHE).read_text(encoding="utf-8"))
    assert saved["rows"]["ABR-D"][1] == PHOTO
    # a new run reads the day's file and asks nothing
    monkeypatch.setattr(sl, "_state", {"rows": None, "at": 0.0, "tried": 0.0, "busy": False})
    assert sl.listing(0, fetch)["ABR-D"] and len(calls) == 1
    # a day on, it is read again in the background while the old rows go on answering
    monkeypatch.setattr(sl, "_state", {"rows": {"OLD": ["Old", {}]}, "at": time.time() - sl.FRESH - 1, "tried": 0.0, "busy": False})
    assert "OLD" in sl.listing(0, fetch)
    assert sl._arrived.wait(5) and len(calls) == 2 and "OLD" not in sl._state["rows"]


def test_a_failed_read_leaves_the_bundle_naming_and_is_not_hammered(monkeypatch):
    calls = []

    def broken():
        calls.append(1)
        raise ValueError("Incomplete public listing")

    assert sl.listing(1, broken)["AAPL"][0] == "Apple Inc."
    assert sl._arrived.wait(5)
    assert sl.listing(0, broken) and sl.listing(0, broken) and len(calls) == 1   # not again inside RETRY seconds
    assert not (sl._path()).exists()


def test_the_routes_dress_the_vendors_own_page(monkeypatch, tmp_path):
    held(monkeypatch)

    class Fake(Databento):
        def __init__(self, key, **kwargs):
            self.closed, self.allow_metered_history, self.name = False, False, "databento"
            self.names = ["A", "AAC U", "AAPL", "APLE", "ATEST"]
        def markets(self, refresh=False):
            return [{"id": "GLBX.MDP3", "name": "CME Globex MDP 3.0", "venues": ["GLBX"]},
                    {"id": "ARCX.PILLAR", "name": "NYSE Arca Integrated", "venues": ["ARCX"]}]
        def page(self, market, query, cursor, limit=40, refresh=False):
            if market == "GLBX.MDP3":
                return {"items": [{"symbol": "ESZ6", "name": "ESZ6"}], "next": ""}
            hits = [s for s in self.names if s.startswith(query.upper())]
            return {"items": [{"symbol": s, "name": s} for s in hits], "next": "", "refreshing": False, "message": ""}
        def symbols(self, market):
            return None if market == "GLBX.MDP3" else self.names
        def close(self):
            self.closed = True

    monkeypatch.setitem(personal_feeds.FACTORIES, "databento", Fake)
    app = FastAPI()

    async def reader(request):
        return await request.json()

    personal_feeds.register(app, lambda request, body=True: None, reader, Registry())
    with TestClient(app) as client:
        url = "/api/market-data/databento"
        assert client.post(url, json={"key": "synthetic", "remember": False}).status_code == 200
        markets = client.get(url + "/markets").json()["items"]
        assert [(m["id"], m["kind"], m["exchange"]) for m in markets] == [
            ("ARCX.PILLAR", "US stocks and ETFs", "NYSE Arca"), ("GLBX.MDP3", "Futures", "CME Group (CME, CBOT, NYMEX, COMEX)")]
        page = client.get(url + "/symbols?market=ARCX.PILLAR").json()
        assert page["total"] == 5 and page["items"][0] == {
            "symbol": "A", "name": "Agilent Technologies, Inc.", "title": "Agilent Technologies, Inc. Common Stock", "photo": PHOTO}
        assert page["items"][-1] == {"symbol": "ATEST", "name": "ATEST"}
        by_company = client.get(url + "/symbols?market=ARCX.PILLAR&q=apple").json()
        assert [row["symbol"] for row in by_company["items"]] == ["AAPL", "APLE"] and by_company["items"][0]["photo"] == PHOTO
        exact = client.get(url + "/symbols?market=ARCX.PILLAR&q=AAPL").json()["items"]
        assert exact[0]["symbol"] == "AAPL"                      # what the chat's chart opener looks for
        futures = client.get(url + "/symbols?market=GLBX.MDP3&q=ES").json()
        assert "total" not in futures and futures["items"][0]["name"].startswith("E-mini S&P 500 · Dec 20")


def test_massive_rows_keep_the_vendors_names_and_take_our_photos(monkeypatch):
    held(monkeypatch)
    stocks = sl.dress("massive", "stocks", {"items": [{"symbol": "AAPL", "name": "Apple Inc."}, {"symbol": "NOSUCH", "name": "No such"}], "next": "c"})
    assert stocks["items"][0] == {"symbol": "AAPL", "name": "Apple Inc.", "photo": PHOTO}      # the vendor's own name stays
    assert stocks["items"][1] == {"symbol": "NOSUCH", "name": "No such"} and stocks["next"] == "c"
    fx = sl.dress("massive", "fx", {"items": [{"symbol": "C:EURUSD", "name": "Euro - United States dollar"}, {"symbol": "C:EURGBP", "name": "x"}]})
    assert fx["items"][0]["photo"]["light"].startswith("/assets/markets/symbols/")             # the bundled EUR/USD picture
    crypto = sl.dress("massive", "crypto", {"items": [{"symbol": "X:BTCUSD", "name": "Bitcoin - United States dollar"}]})
    assert crypto["items"][0]["photo"]["dark"].startswith("/assets/markets/symbols/")
    assert sl._massive_key("fx", "C:EURGBP") == "EUR/GBP" and sl._massive_key("indices", "I:SPX") == "SPX.IDX"
    assert sl._massive_key("options", "O:AAPL261218C00150000") == "" and sl._massive_key("stocks", "AAPL") == ""
    options = {"items": [{"symbol": "O:AAPL261218C00150000", "name": "AAPL"}]}
    assert sl.dress("massive", "options", options)["items"] == options["items"]
    assert sl.dress("rithmic", "CME", {"items": [{"symbol": "ESZ6", "name": "ESZ6"}]})["items"] == [{"symbol": "ESZ6", "name": "ESZ6"}]
    assert sl.dress("databento", "ARCX.PILLAR", {"items": [], "next": "", "loading": True}) == {"items": [], "next": "", "loading": True}
