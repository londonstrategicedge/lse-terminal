import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine.server import create_app

GOOD = '''
from lse_terminal.contracts import indicator

@indicator("double_close", title="Double Close", params={})
def double_close(df):
    return df["close"] * 2
'''

GOOD_V2 = '''
from lse_terminal.contracts import indicator

@indicator("triple_close", title="Triple Close", params={})
def triple_close(df):
    return df["close"] * 3
'''

BROKEN = "this is not python at all ((("


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    return TestClient(create_app(), base_url="http://127.0.0.1")


def names(client):
    return {s["name"] for s in client.get("/api/indicators").json()}


def test_template_is_valid_source(client):
    template = client.get("/api/user-indicators/template").json()["source"]
    r = client.post("/api/user-indicators/from_template.py",
                    json={"source": template}).json()
    assert r["ok"] is True
    assert r["names"] == ["my_indicator"]
    assert "my_indicator" in names(client)


def test_save_compute_and_reload(client):
    r = client.post("/api/user-indicators/mine.py", json={"source": GOOD}).json()
    assert r["ok"] is True and r["names"] == ["double_close"]

    # End to end: the user indicator computes through the candles endpoint.
    body = client.get("/api/candles", params={
        "provider": "demo", "symbol": "DEMO:BTC", "timeframe": "1h",
        "limit": 20, "indicators": "double_close",
    }).json()
    pts = body["indicators"]["double_close"]["series"]["double_close"]["points"]
    closes = {c[0]: c[4] for c in body["candles"]}
    assert all(abs(v - 2 * closes[t]) < 1e-9 for t, v in pts)

    # Reload with different content: old name must vanish, new must appear.
    r2 = client.post("/api/user-indicators/mine.py", json={"source": GOOD_V2}).json()
    assert r2["names"] == ["triple_close"]
    have = names(client)
    assert "triple_close" in have and "double_close" not in have


def test_broken_file_is_isolated(client):
    r = client.post("/api/user-indicators/broken.py", json={"source": BROKEN}).json()
    assert r["ok"] is False and "SyntaxError" in r["error"]
    listing = client.get("/api/user-indicators").json()
    entry = next(x for x in listing if x["file"] == "broken.py")
    assert entry["error"]
    # The terminal stays alive and built-ins are untouched.
    assert client.get("/api/health").json()["ok"] is True
    assert "sma" in names(client)


def test_delete_unregisters(client):
    client.post("/api/user-indicators/gone.py", json={"source": GOOD})
    assert "double_close" in names(client)
    client.delete("/api/user-indicators/gone.py")
    assert "double_close" not in names(client)
    assert client.get("/api/user-indicators/gone.py").status_code == 404


def test_bad_filenames_rejected(client):
    for bad in ["../evil.py", "no_extension", ".hidden.py", "a/b.py"]:
        r = client.post(f"/api/user-indicators/{bad.replace('/', '%2F')}",
                        json={"source": GOOD})
        # Rejection may be routing-level (404/405 after path normalization)
        # or manager-level (200 with ok=False); anything but a successful
        # write is correct.
        assert r.status_code in (200, 404, 405)
        if r.status_code == 200:
            assert r.json()["ok"] is False


# ---- Pine Script indicator files: kept, listed and handed back; never run by the engine ----

PINE = '''//@version=6
indicator("My Trend", overlay = true)
plot(ta.ema(close, 20), "EMA")
'''

PINE_PANE = '''//@version=6
indicator(title = 'Pane Thing')
plot(ta.rsi(close, 14))
'''


def specs(client):
    return {s["name"]: s for s in client.get("/api/indicators").json()}


def test_pine_template_saves_and_is_listed_with_its_script(client):
    template = client.get("/api/user-indicators/template", params={"lang": "pine"}).json()["source"]
    assert template.lstrip().startswith("//@version=")
    r = client.post("/api/user-indicators/from_template.pine", json={"source": template}).json()
    assert r["ok"] is True and r["names"] == ["pine_from_template"]
    s = specs(client)["pine_from_template"]
    assert s["kind"] == "pine" and s["source"] == template and s["file"] == "from_template.pine"
    assert s["overlay"] is True and s["params"] == {} and s["title"] == "My Pine Script indicator"
    # an engine indicator carries no kind and no script
    assert "kind" not in specs(client)["sma"] and "source" not in specs(client)["sma"]


def test_pine_title_and_place_come_from_its_declaration(client):
    client.post("/api/user-indicators/a.pine", json={"source": PINE})
    client.post("/api/user-indicators/b.pine", json={"source": PINE_PANE})
    s = specs(client)
    assert s["pine_a"]["title"] == "My Trend" and s["pine_a"]["overlay"] is True
    assert s["pine_b"]["title"] == "Pane Thing" and s["pine_b"]["overlay"] is False


def test_pine_is_never_computed_by_the_engine(client):
    client.post("/api/user-indicators/a.pine", json={"source": PINE})
    # asked for beside an engine indicator: the engine answers the engine's alone, with no error
    r = client.get("/api/candles", params={
        "provider": "demo", "symbol": "DEMO:BTC", "timeframe": "1h",
        "limit": 20, "indicators": "pine_a,sma",
    })
    assert r.status_code == 200
    assert list(r.json()["indicators"]) == ["sma"]
    # and the engine's preview says so in words, in-band
    p = client.post("/api/user-indicators/preview", json={
        "source": PINE, "filename": "a.pine", "provider": "demo",
        "symbol": "DEMO:BTC", "timeframe": "1h", "limit": 50,
    }).json()
    assert "previewed in the page" in (p["error"] or "") and p["indicators"] == {}


def test_pine_without_a_declaration_is_listed_as_broken(client):
    r = client.post("/api/user-indicators/bad.pine", json={"source": "plot(close)\n"}).json()
    assert r["ok"] is False and "declares itself" in r["error"]
    assert "pine_bad" not in specs(client)
    row = next(x for x in client.get("/api/user-indicators").json() if x["file"] == "bad.pine")
    assert row["names"] == [] and "declares itself" in row["error"]
    # mended, it is listed
    assert client.post("/api/user-indicators/bad.pine", json={"source": PINE}).json()["ok"] is True
    assert "pine_bad" in specs(client)


def test_pine_read_overwrite_and_delete(client):
    client.post("/api/user-indicators/a.pine", json={"source": PINE})
    assert client.get("/api/user-indicators/a.pine").json()["source"] == PINE
    client.post("/api/user-indicators/a.pine", json={"source": PINE_PANE})
    assert specs(client)["pine_a"]["source"] == PINE_PANE
    assert [x["names"] for x in client.get("/api/user-indicators").json() if x["file"] == "a.pine"] == [["pine_a"]]
    assert client.delete("/api/user-indicators/a.pine").json()["ok"] is True
    assert "pine_a" not in specs(client)
    assert client.get("/api/user-indicators/a.pine").status_code == 404


def test_pine_files_are_loaded_at_start(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    (tmp_path / "indicators").mkdir()
    (tmp_path / "indicators" / "kept.pine").write_text(PINE)
    c = TestClient(create_app(), base_url="http://127.0.0.1")
    assert specs(c)["pine_kept"]["source"] == PINE


# ---- Brue indicator files: no longer run; a user's file is kept, listed and can be opened and deleted ----

BRUE = "# title: Mine\n# panel: below\nplot(rsi(close, 14), title=\"rsi\")\n"


def test_a_brue_file_is_listed_as_no_longer_run_and_never_executed(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    (tmp_path / "indicators").mkdir()
    (tmp_path / "indicators" / "mine.brue").write_text(BRUE)
    c = TestClient(create_app(), base_url="http://127.0.0.1")
    row = next(x for x in c.get("/api/user-indicators").json() if x["file"] == "mine.brue")
    assert row["names"] == [] and "no longer run" in row["error"] and "Pine Script" in row["error"]
    assert not [n for n in specs(c) if "mine" in n]
    # it can still be opened, so that it can be rewritten, and deleted
    assert c.get("/api/user-indicators/mine.brue").json()["source"] == BRUE
    assert c.delete("/api/user-indicators/mine.brue").json()["ok"] is True
    assert not (tmp_path / "indicators" / "mine.brue").exists()


def test_a_brue_file_cannot_be_saved_or_previewed(client, tmp_path):
    r = client.post("/api/user-indicators/new.brue", json={"source": BRUE}).json()
    assert r["ok"] is False and "no longer run" in r["error"]
    assert not (tmp_path / "indicators" / "new.brue").exists()
    p = client.post("/api/user-indicators/preview", json={
        "source": BRUE, "filename": "new.brue", "provider": "demo",
        "symbol": "DEMO:BTC", "timeframe": "1h", "limit": 50}).json()
    assert "no longer run" in (p["error"] or "") and p["indicators"] == {}
    # the template the old button asked for is the Python one now
    assert "from lse_terminal import indicator" in client.get(
        "/api/user-indicators/template", params={"lang": "brue"}).json()["source"]


def test_a_users_file_takes_the_place_of_a_bundled_one_of_the_same_name(client):
    assert specs(client)["pine_ema_ribbon"].get("bundled") is True
    client.post("/api/user-indicators/ema_ribbon.pine", json={"source": PINE})
    mine = specs(client)["pine_ema_ribbon"]
    assert mine["source"] == PINE and mine["file"] == "ema_ribbon.pine" and "bundled" not in mine
    assert [s for s in client.get("/api/indicators").json() if s["name"] == "pine_ema_ribbon"] == [mine]
    client.delete("/api/user-indicators/ema_ribbon.pine")
    assert specs(client)["pine_ema_ribbon"].get("bundled") is True
