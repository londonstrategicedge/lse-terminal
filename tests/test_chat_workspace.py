"""Actual Desktop Workspace API persistence, including independently edited files."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from lse_terminal.engine.server import create_app


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setenv("LSE_TERMINAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("BRUE_CONNECT_HOME", str(tmp_path / "brue-connect"))
    monkeypatch.delenv("LSE_API_KEY", raising=False)
    return TestClient(create_app(), base_url="http://127.0.0.1")


def commit(client, content, **values):
    return client.post("/api/ws-files/assistant", json={
        "chat_id": "new123", "path": "gold.py", "content": content, **values})


def test_saved_chat_file_reopens_in_workspace_and_preserves_user_edits(desktop, tmp_path):
    first = commit(desktop, "before\r\n").json()
    assert first["path"] == "strategies/chat-new123/gold.py"
    assert commit(desktop, "before\n").json() == first
    second = commit(desktop, "after\n", previous_digest=first["digest"]).json()
    assert second["path"] == first["path"]
    assert first["digest"] != second["digest"]
    assert desktop.get("/api/ws-files/read", params={"path": first["path"]}).json()["content"] == "after\n"
    assert any(f["path"] == first["path"] for f in desktop.get("/api/ws-files").json()["files"])
    assert desktop.post("/api/ws-files/write", json={"path":first["path"], "content":"mine\n"}).is_success
    assert commit(desktop, "another\n", previous_digest=second["digest"]).status_code == 409
    copy = commit(desktop, "another\n", save_copy=True).json()
    assert copy["path"] != first["path"]
    assert commit(desktop, "another\n", save_copy=True).json() == copy
    assert (tmp_path / "workspace" / first["path"]).read_text() == "mine\n"
    assert (tmp_path / "workspace" / copy["path"]).read_text() == "another\n"


def test_concurrent_revisions_keep_one_complete_winner(desktop):
    original = commit(desktop, "initial").json()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda c: commit(desktop, c, previous_digest=original["digest"]), ["one", "two"]))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert desktop.get("/api/ws-files/read", params={"path": original["path"]}).json()["content"] in ("one", "two")


@pytest.mark.parametrize("path", ["", "/notes.md", "report.exe", "a/../notes.md", "CON.txt", "other\\notes.py"])
def test_only_workspace_document_paths_allowed(desktop, path):
    assert commit(desktop, "a", path=path).status_code == 400


def test_removed_file_is_not_resurrected_by_a_late_response(desktop):
    original = commit(desktop, "a").json()
    assert desktop.post("/api/ws-files/delete", json={"path":original["path"]}).is_success
    assert commit(desktop, "b", previous_digest=original["digest"]).status_code == 409
    assert desktop.get("/api/ws-files/read", params={"path":original["path"]}).status_code == 404


def test_editor_handles_punctuated_and_unicode_document_names(desktop):
    path = "Gold & FX/Breakout & Retest – notes.md"
    response = commit(desktop, "Gold & FX\n", path=path)
    assert response.status_code == 200, response.text
    local = response.json()["path"]
    assert local.endswith("/" + path)
    assert desktop.get("/api/ws-files/read", params={"path": local}).json()["content"] == "Gold & FX\n"
