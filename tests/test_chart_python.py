import math

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine.chart_python import read_study, verification_frame
from lse_terminal.engine.server import create_app


SOURCE = '''from lse_terminal import indicator

@indicator("typical_mean", title="Typical price average", overlay=True)
def typical_mean(df):
    typical = (df["high"] + df["low"] + df["close"]) / 3
    return typical.rolling(3).mean()'''
TWO_LINES = '''from lse_terminal import indicator
import pandas as pd

@indicator("spread", title="Spread and movement", overlay=False)
def spread(df):
    spread = df.high - df.low
    move = df.close.diff().abs().ewm(span=3, adjust=False).mean()
    return pd.DataFrame({"Spread": spread, "Movement": move})'''
ROUTE = "/api/ai/chart-python"
BARS = [[i, n, n + 2, n - 2, n, 50] for i, n in enumerate([10, 12, 15, 14, 20])]


def test_series_math_agrees_with_known_results_and_keeps_warmup_gaps():
    sample = verification_frame(BARS)
    result = read_study(SOURCE).run(sample)
    assert result.iloc[:2, 0].isna().all()
    assert result.iloc[2:, 0].tolist() == pytest.approx([37 / 3, 41 / 3, 49 / 3])
    multi = read_study(TWO_LINES).run(sample)
    assert multi["Spread"].tolist() == [4, 4, 4, 4, 4]
    assert math.isnan(multi["Movement"][0])
    assert multi["Movement"][1:].tolist() == pytest.approx([2, 2.5, 1.75, 3.875])


def test_requested_chart_python_preview_apply_restart_and_restore(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    query = {"provider": "demo", "symbol": "DEMO:BTC", "timeframe": "1h", "limit": 60}
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        rows = client.get("/api/candles", params=query).json()["candles"]
        body = {"scripts": [SOURCE, TWO_LINES], "bars": rows}
        response = client.post(ROUTE, json=body)
        assert response.status_code == 200, response.text
        preview = response.json()["items"]
        assert preview[0]["points"] == {"Typical price average": 58}
        drawn = client.post(ROUTE, json={**body, "preview": True}).json()
        assert drawn["candles"] == rows
        editor_points = drawn["indicators"][preview[0]["name"]]["series"]["Typical price average"]["points"]
        assert editor_points[-1] == pytest.approx([rows[-1][0], sum(row[2] + row[3] + row[4] for row in rows[-3:]) / 9])
        assert not (tmp_path / "chart-python").exists()
        body["save"] = True
        assert client.post(ROUTE, json=body).json()["items"] == preview
        assert client.post(ROUTE, json=body).json()["items"] == preview
        ids = [doc["name"] for doc in preview]
        live = client.post(ROUTE, json={"names": ids, "bars": [rows[-1]]}).json()["indicators"]
        assert live[ids[0]]["series"]["Typical price average"]["points"] == []
        assert live[ids[1]]["series"]["Spread"]["points"] == [[rows[-1][0], rows[-1][2] - rows[-1][3]]]
        assert client.post(ROUTE, json={"names": ["uninstalled"], "bars": rows}).status_code == 400
        revision = client.post(ROUTE, json={**body, "scripts": [SOURCE.replace("rolling(3)", "rolling(4)")]}).json()["items"][0]
        assert revision["name"] not in ids
        installed = {s["name"]: s for s in client.get("/api/indicators").json()}
        assert [installed[name]["source"] for name in ids] == [SOURCE, TWO_LINES]
        chart = client.get("/api/candles", params={**query, "indicators": ",".join(ids)}).json()
        series = chart["indicators"][ids[0]]["series"]["Typical price average"]["points"]
        assert [t for t, v in series] == [row[0] for row in chart["candles"][2:]]
        expected = [sum(row[2] + row[3] + row[4] for row in chart["candles"][i - 2:i + 1]) / 9
                    for i in range(2, len(chart["candles"]))]
        assert [v for t, v in series] == pytest.approx(expected)
        assert chart["indicators"][ids[1]]["overlay"] is False
        layout = {"symbol": query["symbol"], "timeframe": "1h", "shell": {"provider": "demo", "chart_type": "candles",
                  "indicators": [{"name": name, "params": {}} for name in ids]}}
        link = client.post("/api/ai/chart-links", json=layout).json()["id"]
    with TestClient(create_app(), base_url="http://127.0.0.1") as reopened:
        assert ids[0] in {s["name"] for s in reopened.get("/api/indicators").json()}
        (tmp_path / "chart-python" / (ids[0] + ".py")).unlink()
        restored = reopened.post(f"/api/ai/chart-links/{link}/restore").json()
        assert restored["studies"] == layout["shell"]["indicators"]
        chart = reopened.get("/api/candles", params={**query, "indicators": ids[0]}).json()
        assert len(chart["indicators"][ids[0]]["series"]["Typical price average"]["points"]) == 58
    assert not list((tmp_path / "indicators").glob("*.py"))


@pytest.mark.parametrize("replacement", [
    "return df.close.rolling(200).mean()", "return df.close.shift(-2)",
    "return df.close / 0", "return df.close.unknown()", "return pd.Series([1])",
    "import pathlib\n    return df.close", "while True:\n        x = 1\n    return df.close",
    "return df.close * 'three'", "return 5", "return df.close.ewm(2).mean()",
])
def test_unsupported_studies_have_actionable_diagnostics(tmp_path, replacement):
    from lse_terminal.engine.chart_python import ChartPython
    from lse_terminal.engine.server import _write_whole

    store = ChartPython(tmp_path / "studies", _write_whole)
    invalid = SOURCE.replace("return typical.rolling(3).mean()", replacement)
    with pytest.raises(ValueError) as error:
        store.verify([SOURCE, invalid], BARS, save=True)
    assert str(error.value)
    assert not store.folder.exists()


def test_python_verifier_respects_desktop_boundary(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    body = {"scripts": [SOURCE], "bars": BARS, "save": True}
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        assert client.post(ROUTE, json=body, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert client.post(ROUTE, json={**body, "bars": [[1, 2]]}).status_code == 400
        assert client.post(ROUTE, json={**body, "save": "yes"}).status_code == 400
        assert not (tmp_path / "chart-python").exists()
    monkeypatch.setenv("LSE_TERMINAL_HOSTED", "1")
    with TestClient(create_app(), base_url="http://127.0.0.1") as hosted:
        assert hosted.post(ROUTE, json=body).status_code == 403
