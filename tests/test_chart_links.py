from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine import chart_links
from lse_terminal.engine.server import create_app


def test_immutable_pine_layout(tmp_path):
    pine = '//@version=6\nindicator("Range")\nplot(close)'
    specs = [{"name": "range", "kind": "pine", "source": pine}, {"name": "sma"}]
    layout = {"symbol": "EUR/USD", "timeframe": "15m", "shell": {"provider": "lse", "chart_type": "candles",
              "indicators": [{"name": "range"}, {"name": "sma", "params": {"length": 17}}]}}
    with ThreadPoolExecutor(4) as pool:
        keys = set(pool.map(lambda _: chart_links.save(tmp_path, layout, specs), range(6)))
    assert len(keys) == 1
    key = keys.pop()
    specs[0]["source"] = pine.replace("close", "open")
    assert chart_links.read(tmp_path, key)["studies"] == [
        {"name": "range", "params": {}, "source": pine}, {"name": "sma", "params": {"length": 17}}]
    revived = []
    def keep(source):
        revived.append(source)
        return {"name": "original_range"}
    restored = chart_links.restore(tmp_path, key, specs, keep)
    assert revived == [pine]
    assert restored["studies"] == [{"name": "original_range", "params": {}}, {"name": "sma", "params": {"length": 17}}]
    assert chart_links.save(tmp_path, layout, specs) != key
    with pytest.raises(ValueError, match="no longer installed"):
        chart_links.save(tmp_path, layout, [])
    with pytest.raises(FileNotFoundError):
        chart_links.read(tmp_path, "unavailable")


def test_local_chart_link_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    sample = {"symbol": "EUR/USD", "timeframe": "15m", "shell": {"provider": "lse", "chart_type": "candles",
              "indicators": [{"name": "sma", "params": {"length": 23}}]}}
    response = client.post("/api/ai/chart-links", json=sample)
    assert response.status_code == 200, response.text
    assert client.get("/api/ai/chart-links/" + response.json()["id"]).json()["studies"] == sample["shell"]["indicators"]
    assert client.post("/api/ai/chart-links/" + response.json()["id"] + "/restore").json()["studies"] == sample["shell"]["indicators"]
    assert client.get("/api/ai/chart-links/" + "b" * 64).status_code == 404
