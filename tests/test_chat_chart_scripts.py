from concurrent.futures import ThreadPoolExecutor
from lse_terminal.engine import user_indicators as lib


def test_chat_archives_concurrent_indicator_updates(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from lse_terminal.engine.server import create_app

    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    path = "/api/ai/chats/indicator-test"
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        def save(i):
            return client.put(path, json={"msgs": [{"kind": "text", "text": str(i)}]}).status_code

        with ThreadPoolExecutor(6) as pool:
            assert list(pool.map(save, range(12))) == [200] * 12
        assert save("verified") == 200
        assert client.get(path).json()["msgs"] == [{"kind": "text", "text": "verified"}]
    assert [p.name for p in (tmp_path / "chats").iterdir()] == ["indicator-test.json"]


def test_chart_file_replay_and_edits(tmp_path, monkeypatch):
    monkeypatch.setattr(lib, 'indicators_dir', lambda: tmp_path)
    store = lib.UserIndicators()
    source = '//@version=6\nindicator("Courbe café")\nplot(close)'
    with ThreadPoolExecutor(4) as pool:
        kept = list(pool.map(lambda _: store.keep_chart_script(source), range(6)))
    assert len({r['file'] for r in kept}) == 1
    first = kept[0]['file']
    assert store.read(first) == source
    revised = source.replace('close', 'high')
    assert store.save(first, revised) is None
    second = store.keep_chart_script(source)['file']
    assert first != second and store.read(first) == revised and store.read(second) == source
    assert len(list(tmp_path.glob('*.pine'))) == 2


def test_multiple_studies_are_saved_and_over_limit_is_rejected(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from lse_terminal.engine.server import create_app

    monkeypatch.setenv('LSE_TERMINAL_CONFIG_DIR', str(tmp_path))
    client = TestClient(create_app(), base_url='http://127.0.0.1')
    scripts = [f'//@version=6\nindicator("RSI {i}", overlay=false)\nplot(ta.rsi(close,{i}))' for i in range(2,19)]
    keep = '/api/ai/chart-indicators'
    assert client.post(keep, json={'scripts': scripts}).status_code == 400
    saved = client.post(keep, json={'scripts': scripts[:10]})
    assert saved.status_code == 200, saved.text
    assert len({row['file'] for row in saved.json()['items']}) == 10
