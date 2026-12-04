"""A dataset's extension is shown beside its name in the library, so the one an
upload keeps is letters and digits only: a file's name is the sender's to
choose, and a page of another program on this computer can send one."""
import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine.server import create_app

CSV = b"time,open,high,low,close,volume\n2026-11-02 00:00,1,2,0.5,1.5,10\n2026-11-03 00:00,1.5,2.5,1,2,10\n"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    return TestClient(create_app(), base_url="http://127.0.0.1")


@pytest.mark.parametrize("name,kept", [
    ("probe.<img src=x onerror=top['name']='x'>", ".csv"),
    ('probe.csv"><script>', ".csv"),
    ("probe.TXT", ".txt"),
    ("probe.csv", ".csv"),
    ("probe", ".csv"),
])
def test_an_upload_keeps_a_plain_extension(client, name, kept):
    r = client.post("/api/data/upload", files={"file": (name, CSV, "text/csv")}, data={"folder": ""})
    assert r.status_code == 200, r.text
    assert r.json()["ext"] == kept
    listed = client.get("/api/data/list").text
    assert "<" not in listed and "onerror" not in listed
