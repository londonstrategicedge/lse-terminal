import csv
from io import BytesIO

from fastapi.testclient import TestClient
import pandas as pd
from pandas.testing import assert_frame_equal

from lse_terminal.engine.server import create_app
from lse_terminal.providers import userdata


def library(monkeypatch, tmp_path, kind, columns, rows):
    monkeypatch.setattr(userdata.cfg, "config_dir", lambda: tmp_path)
    folder = userdata.data_dir()
    folder.mkdir()
    path = folder / "test.csv"
    userdata._save_manifest({"TEST": {
        "file": path.name, "kind": kind, "timeframe": "1s", "columns": columns, "rows": rows,
    }})
    return path


def test_large_archive_preview_uses_csv_record_cursor_and_leaves_attachment_intact(monkeypatch, tmp_path):
    columns = ["time", "order_id", "note"]
    path = library(monkeypatch, tmp_path, "archive", columns, 500)
    timestamp = "2026-10-01T14:00:00.123456789Z"
    with path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(columns)
        for i in range(500):
            writer.writerow([timestamp, 2**64 - i - 1, f'{i},"line one"\nline two' + "a"*8500])
    assert path.stat().st_size > userdata.PREVIEW_BYTES
    original = pd.read_csv

    def bounded(csv_input, *args, **kwargs):
        assert isinstance(csv_input, BytesIO)
        assert csv_input.getbuffer().nbytes <= userdata.PREVIEW_BYTES
        return original(csv_input, *args, **kwargs)

    monkeypatch.setattr(pd, "read_csv", bounded)
    with TestClient(create_app(), base_url="http://127.0.0.1:7787") as terminal:
        api = "/api/data/TEST/rows"
        first = terminal.get(api, params={"limit":2}).json()
        assert first["offset"] == 0 and first["nrows"] == 500 and first["truncated"]
        assert [row["order_id"] for row in first["rows"]] == [str(2**64-1),str(2**64-2)]
        assert first["rows"][0]["time"] == "2026-10-01T14:00:00.123456789+00:00"
        assert first["rows"][1]["note"].startswith('1,"line one"\nline two')
        second = terminal.get(api, params={"limit":1,"cursor":first["next_cursor"]}).json()
        assert second["offset"] == 2 and second["rows"][0]["order_id"] == str(2**64-3)
        assert terminal.get(api, params={"limit":501}).status_code == 422
        assert terminal.get(api, params={"limit":1,"cursor":"1.2."+"x"*22}).status_code == 400
        default = terminal.get(api).json()
        assert default["nrows"] == 500 and 0 < default["offset"] < 500
        assert default["next_cursor"] is None
        assert default["offset"] + len(default["rows"]) == 500
        assert default["rows"][0]["order_id"] == str(2**64 - 1 - default["offset"])
        assert default["rows"][-1]["order_id"] == str(2**64 - 500)
        assert default["rows"][-1]["note"].startswith('499,"line one"\nline two')
        forward = terminal.get(api, params={"limit":500}).json()
        assert forward["offset"] == 0 and forward["next_cursor"]
        last = terminal.get(api, params={"limit":500,"cursor":forward["next_cursor"]}).json()
        assert last["offset"] == len(forward["rows"]) and last["next_cursor"] is None
        assert len(forward["rows"]) + len(last["rows"]) == 500
        response = terminal.get("/api/data/TEST/download", headers={"Range":"bytes=0-17"})
        assert response.status_code == 206
        assert response.content == b"time,order_id,note"
        with path.open("ab") as out:
            out.write(b"\n")
        assert terminal.get(api, params={"limit":1,"cursor":second["next_cursor"]}).status_code == 400


def test_large_candle_windows_preserve_latest_and_aggregate_boundaries(monkeypatch, tmp_path):
    count = 220_000
    path = library(monkeypatch, tmp_path, "ohlcv", userdata.CANDLE_COLUMNS, count)
    first = 1_790_800_000
    with path.open("w", encoding="utf-8") as out:
        out.write(",".join(userdata.CANDLE_COLUMNS) + "\n")
        for i in range(count):
            out.write(f"{first+i},{i},{i+10},{i-10},{i+1},2\n")
    assert path.stat().st_size > userdata.PREVIEW_BYTES
    provider = userdata.UserDataProvider()
    # Research callers still have access to a whole series on explicit request.
    whole = provider.candles("TEST","1m",limit=0)
    original = pd.read_csv

    def bounded(csv_input, *args, **kwargs):
        assert isinstance(csv_input, BytesIO) or kwargs.get("chunksize")
        return original(csv_input, *args, **kwargs)

    monkeypatch.setattr(pd, "read_csv", bounded)
    assert provider.candles("TEST","1s",limit=2)["ts"].tolist() == [first+count-2, first+count-1]
    latest = provider.candles("TEST","1m",limit=25)
    assert_frame_equal(latest, whole.tail(25).reset_index(drop=True))
    start = whole.iloc[835]["ts"]  # Native rows cross the 50,000-row iterator boundary.
    end = start + 180
    actual = provider.candles("TEST","1m",limit=3,start=pd.Timestamp(start,unit="s",tz="UTC").isoformat(),
                              end=pd.Timestamp(end,unit="s",tz="UTC").isoformat())
    assert_frame_equal(actual, whole[whole["ts"].between(start,end)].head(3).reset_index(drop=True))
    with TestClient(create_app(), base_url="http://127.0.0.1:7787") as terminal:
        response = terminal.get("/api/data/TEST/rows").json()
        assert response["offset"] == count-5000 and response["nrows"] == count
        assert response["rows"][-1]["close"] == count


def test_large_series_tail_keeps_epoch_values_and_total(monkeypatch, tmp_path):
    monkeypatch.setattr(userdata, "PREVIEW_BYTES", 128)
    path = library(monkeypatch, tmp_path, "series", ["time", "value"], 20)
    first = 1_790_800_000_000
    with path.open("w", encoding="utf-8") as out:
        out.write("time,value\n")
        for i in range(20):
            out.write(f"{first+i*1000},{i}.5\n")
    with TestClient(create_app(), base_url="http://127.0.0.1:7787") as terminal:
        api = "/api/data/TEST/rows"
        tail = terminal.get(api).json()
        assert tail["truncated"] and tail["nrows"] == 20 and tail["offset"] > 0
        assert tail["rows"][-1] == {
            "time": pd.Timestamp(first+19_000, unit="ms").strftime("%Y-%m-%d %H:%M:%S"),
            "value": 19.5,
        }
        assert tail["offset"] + len(tail["rows"]) == 20
        head = terminal.get(api, params={"limit":1}).json()
        assert head["offset"] == 0 and head["rows"][0]["value"] == .5
