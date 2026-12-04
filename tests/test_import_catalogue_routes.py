"""The same verified history restrictions apply to every local import entry point."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine import import_catalogue, lse_global_import as archive
from lse_terminal.engine.server import LseBankImportIn, create_app
from lse_terminal.providers import userdata

ROOT = "/api/lse/databank"
FREE = {"plan": "free", "product": "global"}


@pytest.fixture
def terminal(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("BRUE_CONNECT_HOME", str(tmp_path / "broker"))
    monkeypatch.setenv("LSE_API_KEY", "local-qa-fixture")
    monkeypatch.delenv("LSE_TERMINAL_KEY_ISSUER", raising=False)
    return TestClient(create_app(), base_url="http://127.0.0.1")


def test_calendar_year_boundary_and_missing_start():
    cutoff = archive.free_earliest(FREE)
    older = (date.fromisoformat(cutoff) - timedelta(days=1)).isoformat()
    assert archive.free_earliest(FREE, date(2092, 2, 29)) == "2082-02-28"
    assert archive.free_earliest(FREE, date(2108, 2, 29)) == "2098-02-28"
    assert archive.free_earliest(FREE, date(2026, 12, 3)) == "2016-12-03"
    selection = LseBankImportIn(dataset="economics", start=cutoff, end=cutoff)
    assert import_catalogue.legacy_range(selection, FREE).start == cutoff
    assert import_catalogue.legacy_range(selection.model_copy(update={"start": ""}), FREE).start == cutoff
    nine_years_ago = (date.fromisoformat(cutoff) + timedelta(days=365)).isoformat()
    inside_plan = selection.model_copy(update={"start": nine_years_ago, "end": nine_years_ago})
    assert import_catalogue.legacy_range(inside_plan, FREE).start == nine_years_ago
    with pytest.raises(archive.GlobalProblem, match="10 years") as failure:
        import_catalogue.legacy_range(selection.model_copy(update={"start": "", "end": older}), FREE)
    assert failure.value.status == 403
    standard = {"plan": "global:standard", "product": "global"}
    assert import_catalogue.legacy_range(selection.model_copy(update={"start": older}), standard).start == older


@pytest.mark.parametrize("dataset", ["crypto", "economics", "bonds", "economic_calendar"])
def test_legacy_route_enforces_current_verified_plan_before_sdk_reads(terminal, monkeypatch, dataset):
    monkeypatch.setattr(archive.GlobalClient, "usage", lambda self: FREE)
    sdk = terminal.app.state.registry.get("lse")
    monkeypatch.setattr(sdk, "_lse", lambda: pytest.fail("No price or calendar data should be read"))
    response = terminal.post(ROOT + "/import", json={"dataset": dataset, "start": "2013-02-01", "end": "2013-02-02",
                                                     "symbol": "TEST", "plan": "ultimate", "source": "lse"})
    assert response.status_code == 403
    explanation = response.json()["detail"]
    assert all(word in explanation for word in ("Free", "10 years", archive.free_earliest(FREE), "upgrade", archive.PLANS_URL))


def test_catalogue_keeps_each_source_identity_and_filters(terminal, monkeypatch):
    sdk = terminal.app.state.registry.get("lse")
    info = {"reference": ["economic_calendar"], "candle_classes": ["crypto"], "timeframes": ["1h"],
            "access": {"crypto": ["candles"]}}
    monkeypatch.setattr(sdk, "_lse", lambda: SimpleNamespace(vault_meta=lambda: info))
    monkeypatch.setattr(archive, "inventory", lambda client, **kwargs: {
        "markets": [{"dataset": "crypto", "name": "Crypto", "products": [{"id": "tick", "timeframes": ["tick"]}]}],
        "reference": [{"dataset": "economic_calendar", "name": "Economic calendar by series", "category": "Economics"}],
        "usage": FREE, "earliest": archive.free_earliest(FREE)})
    from lse_terminal.engine import macro_import
    monkeypatch.setattr(macro_import, "inventory", lambda client, usage: [
        {"dataset": "macro:observation", "name": "Economic and industry series"}])
    data = terminal.get(ROOT).json()
    assert set(data["meta"]["datasets"]) == {"crypto", "market:crypto", "economic_calendar",
                                             "reference:economic_calendar", "macro:observation"}
    assert data["meta"]["plan_earliest"] == archive.free_earliest(FREE)
    assert data["meta"]["plan_history_years"] == 10
    assert data["meta"]["dataset_info"]["market:crypto"]["products"][0]["id"] == "tick"
    poly = terminal.get(ROOT, params={"source": "polymarket"}).json()
    assert "trades" in poly["products"] and "prices" in poly["products"]
    assert "plan_earliest" not in poly["meta"]


def test_raw_tick_on_a_legacy_identifier_never_returns_candles(terminal, monkeypatch):
    monkeypatch.setattr(archive.GlobalClient, "usage", lambda self: FREE)
    sdk = terminal.app.state.registry.get("lse")
    monkeypatch.setattr(sdk, "_lse", lambda: SimpleNamespace(vault_meta=lambda: {
        "timeframes": ["1h"], "candle_classes": ["crypto"], "access": {"crypto": ["candles"]}}))
    before = userdata.load_manifest()
    reply = terminal.post(ROOT + "/import", json={"dataset": "crypto", "product": "tick", "timeframe": "1h",
                                                  "start": "2026-05-01", "end": "2026-05-02", "symbol": "DOGE/USD"})
    assert reply.status_code == 400
    assert "Tick" in reply.json()["detail"]
    assert userdata.load_manifest() == before


def test_preview_preserves_archive_identifiers_for_whole_files_and_pages(terminal):
    fields = ["time", "market_id", "token_id", "instrument_id", "sequence"]
    ids = ["000123", "100000000000000000001", "18446744073709551614", "9007199254740993"]
    symbol = "QA_IDENTIFIERS"
    userdata._save_manifest({symbol: {"file": "ids.csv", "kind": "archive", "columns": fields, "rows": 1}})
    userdata.dataset_path(symbol).write_text(",".join(fields) + "\n2024-03-18," + ",".join(ids) + "\n")
    for params in ({}, {"limit": 1}):
        result = terminal.get(f"/api/data/{symbol}/rows", params=params)
        assert result.status_code == 200, result.text
        row = result.json()["rows"][0]
        assert [row[field] for field in fields[1:]] == ids
