"""Structural checks over EVERY registered indicator plus math spot checks
for the v0.2 pack. The structural loop is what keeps a future contribution
honest: anything registered must compute cleanly on real provider data."""

import numpy as np
import pandas as pd
import pytest

import lse_terminal.indicators  # noqa: F401
from lse_terminal.contracts import all_specs, compute
from lse_terminal.providers import DemoProvider


@pytest.fixture(scope="module")
def df():
    return DemoProvider().candles("DEMO:SPX", "1h", limit=300)


def test_pack_size():
    # The engine's own set: 27 originals + 76 from the reference chart library
    # (see test_indicator_parity.py). The script indicators that come with
    # the terminal are Pine Script files (indicators/pine/*.pine): the page
    # runs them, so they are listed beside these by /api/indicators and are
    # not in this registry (test_the_bundled_script_indicators below).
    assert len(all_specs()) == 103


BUNDLED = ["adaptive_ma_pack", "cci_zones", "ema_ribbon", "hma_wma_cross",
           "klinger_oscillator", "kst_signal", "obv_trend", "order_blocks", "rsi_bands",
           "sma_ribbon", "trend_strength", "tsi_signal", "zscore_pane"]


def test_the_bundled_script_indicators(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from lse_terminal.engine.server import create_app
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    listed = client.get("/api/indicators").json()
    assert len(listed) == len(all_specs()) + len(BUNDLED)
    assert [s["name"] for s in listed] == sorted(s["name"] for s in listed)
    pine = {s["name"]: s for s in listed if s.get("kind") == "pine"}
    assert sorted(pine) == ["pine_" + b for b in BUNDLED]
    overlay = {"adaptive_ma_pack", "ema_ribbon", "hma_wma_cross", "order_blocks", "sma_ribbon"}
    for b in BUNDLED:
        s = pine["pine_" + b]
        assert s["bundled"] is True and "file" not in s
        assert s["source"].startswith("//@version=6\nindicator(")
        assert s["overlay"] is (b in overlay), b
        drawing = "box.new(" if b == "order_blocks" else "plot("
        assert drawing in s["source"]
    assert pine["pine_ema_ribbon"]["title"] == "EMA Ribbon"
    # nothing is left of the old names, in the list or in the registry
    assert not [s["name"] for s in listed if s["name"].startswith("brue_")]
    assert not [s.name for s in all_specs() if s.name.startswith(("brue_", "pine_"))]
    # and the engine does not compute one
    r = client.get("/api/candles", params={"provider": "demo", "symbol": "DEMO:BTC", "timeframe": "1h",
                                           "limit": 20, "indicators": "pine_ema_ribbon,sma"})
    assert r.status_code == 200 and list(r.json()["indicators"]) == ["sma"]


def test_every_indicator_computes_on_provider_data(df):
    for spec in all_specs():
        frame = compute(spec.name, df)
        assert len(frame) == len(df), spec.name
        assert len(frame.columns) >= 1, spec.name
        # Warmup NaNs are fine; an all-NaN column means broken math.
        for col in frame.columns:
            assert frame[col].notna().sum() > 0, f"{spec.name}.{col} is all NaN"
        # Styles must reference real columns.
        for styled in spec.styles:
            assert styled in frame.columns, f"{spec.name} styles {styled!r}"


def test_bollinger_band_order(df):
    bb = compute("bollinger", df).dropna()
    assert (bb["upper"] >= bb["middle"]).all()
    assert (bb["middle"] >= bb["lower"]).all()


def test_macd_is_ema_difference(df):
    out = compute("macd", df)
    fast = df["close"].ewm(span=12, adjust=False).mean()
    slow = df["close"].ewm(span=26, adjust=False).mean()
    assert np.allclose(out["macd"], fast - slow, equal_nan=True)
    assert np.allclose(out["hist"], out["macd"] - out["signal"], equal_nan=True)


def test_atr_positive_on_moving_data(df):
    out = compute("atr", df)["atr"].dropna()
    assert (out > 0).all()


def test_willr_bounds(df):
    out = compute("willr", df)["willr"].dropna()
    assert ((out <= 0) & (out >= -100)).all()


def test_stochastic_bounds_and_columns(df):
    out = compute("stochastic", df)
    assert list(out.columns) == ["k", "d"]
    vals = out.dropna()
    assert ((vals >= 0) & (vals <= 100)).all().all()


def test_obv_known_case():
    small = pd.DataFrame({
        "ts": range(4), "open": [1] * 4, "high": [1] * 4, "low": [1] * 4,
        "close": [10.0, 11.0, 10.5, 10.5], "volume": [100.0, 200.0, 300.0, 400.0],
    })
    out = compute("obv", small)["obv"]
    # Seeded at bar 0's volume (chart convention), then up 200, down 300, flat.
    assert list(out) == [100.0, 300.0, 0.0, 0.0]


def test_supertrend_flips_between_bands(df):
    st = compute("supertrend", df)["supertrend"].dropna()
    close = df["close"].iloc[-len(st):]
    # SuperTrend hugs price from one side at a time; it must not equal price.
    assert (st != close.values).all()
