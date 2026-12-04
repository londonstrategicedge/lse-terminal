import hashlib
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from lse_terminal.engine import research_pdfs


PAPER = "https://www.nber.org/papers/w12345?edition=2"
PDF = b"%PDF-1.4\nexample paper\n%%EOF\n"


@pytest.fixture
def library(monkeypatch):
    def install(respond):
        calls = []

        def handler(request):
            calls.append(request)
            return respond(request)

        @contextmanager
        def stream(method, url, *, timeout, follow_redirects, **kwargs):
            with httpx.Client(transport=httpx.MockTransport(handler), timeout=timeout,
                              follow_redirects=follow_redirects) as client:
                with client.stream(method, url, **kwargs) as response:
                    yield response

        monkeypatch.setattr(research_pdfs.httpx, "stream", stream)
        return calls

    monkeypatch.delenv("LSE_TERMINAL_RESEARCH_DEMO", raising=False)
    return install


@pytest.mark.parametrize("demo, host", [
    (False, "api.londonstrategicedge.com"),
    (True, "api.lsedemo.com"),
])
def test_reads_only_from_the_lse_library_and_reopens_offline(library, tmp_path, monkeypatch, demo, host):
    if demo:
        monkeypatch.setenv("LSE_TERMINAL_RESEARCH_DEMO", "1")
    calls = library(lambda _: httpx.Response(200, headers={"content-type": "application/pdf"}, content=PDF))
    cache = tmp_path / "research_cache"

    assert research_pdfs.read_paper(PAPER, cache) == PDF
    assert len(calls) == 1
    request = calls[0]
    assert request.method == "GET"
    assert request.url.scheme == "https"
    assert request.url.host == host
    assert request.url.path == "/research/v1/terminal/pdf"
    assert dict(request.url.params) == {"link": PAPER}
    assert "X-API-Key" not in request.headers and "Authorization" not in request.headers
    legacy_path = cache / (hashlib.sha1(PAPER.encode()).hexdigest() + ".pdf")
    assert legacy_path.read_bytes() == PDF

    def offline(_):
        pytest.fail("Reopening a cached paper made a network request")

    library(offline)
    assert research_pdfs.read_paper(PAPER, cache) == PDF


def test_replaces_a_truncated_legacy_cache_file(library, tmp_path):
    cached = tmp_path / (hashlib.sha1(PAPER.encode()).hexdigest() + ".pdf")
    cached.write_bytes(b"%PDF-1.4\ninterrupted previous download")
    calls = library(lambda _: httpx.Response(200, headers={"content-type": "application/pdf"}, content=PDF))

    assert research_pdfs.read_paper(PAPER, tmp_path) == PDF
    assert cached.read_bytes() == PDF
    assert len(calls) == 1
    assert list(tmp_path.iterdir()) == [cached]


@pytest.mark.parametrize("alternate", [None, "http://example.org/insecure.pdf", "https://example.org/open.pdf"])
def test_intentionally_unavailable_paper_offers_only_a_valid_https_alternate(library, alternate):
    def respond(_):
        return httpx.Response(404, json={"code": "terminal-pdf-unavailable", "alternate_url": alternate})

    calls = library(respond)
    with pytest.raises(HTTPException) as failure:
        research_pdfs.read_paper(PAPER, None)

    assert failure.value.status_code == 404
    if alternate and alternate.startswith("https:"):
        assert failure.value.detail["alternate_url"] == alternate
    else:
        assert failure.value.detail == "No PDF is available in the terminal. Use Open in browser."
    assert len(calls) == 1


@pytest.mark.parametrize("status, headers, body, expected", [
    (404, {"content-type": "text/html"}, b"<h1>Not Found</h1>", 503),
    (404, {"content-type": "application/json"}, b'{"detail":"Not Found"}', 503),
    (302, {"location": "https://www.nber.org/papers/w12345.pdf"}, b"", 503),
    (200, {"content-type": "text/html"}, b"<h1>Publisher sign-in</h1>", 502),
    (200, {"content-type": "application/pdf"}, b"%PDF-1.4\ntruncated", 502),
])
def test_library_errors_are_not_cached_or_reported_as_missing(library, tmp_path, status, headers, body, expected):
    calls = library(lambda _: httpx.Response(status, headers=headers, content=body))
    cache = tmp_path / "research_cache"
    with pytest.raises(HTTPException) as failure:
        research_pdfs.read_paper(PAPER, cache)

    assert failure.value.status_code == expected
    assert not cache.exists()
    assert len(calls) == 1


def test_timeout_is_a_temporary_failure(library, tmp_path):
    def unresponsive(request):
        assert request.extensions["timeout"]["read"] == 6
        raise httpx.ReadTimeout("library did not answer", request=request)

    library(unresponsive)
    with pytest.raises(HTTPException) as failure:
        research_pdfs.read_paper(PAPER, tmp_path)

    assert failure.value.status_code == 503
    assert list(tmp_path.iterdir()) == []


def test_total_download_deadline_is_a_temporary_failure(library, tmp_path, monkeypatch):
    ticks = iter([0, 16])
    monkeypatch.setattr(research_pdfs, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    library(lambda _: httpx.Response(200, headers={"content-type": "application/pdf"}, content=PDF))
    with pytest.raises(HTTPException) as failure:
        research_pdfs.read_paper(PAPER, tmp_path)

    assert failure.value.status_code == 503
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("link", ["http://example.org/paper", "https://user@example.org/paper", "https://[bad"])
def test_rejects_bad_links_before_contacting_library(library, tmp_path, link):
    calls = library(lambda _: pytest.fail("Invalid citation made a network request"))
    with pytest.raises(HTTPException) as failure:
        research_pdfs.read_paper(link, tmp_path)

    assert failure.value.status_code == 400
    assert calls == []
    assert list(tmp_path.iterdir()) == []


def test_packaged_demo_uses_the_public_feed_library_by_default(library, monkeypatch):
    monkeypatch.delenv("LSE_TERMINAL_RESEARCH_DEMO", raising=False)
    monkeypatch.setenv("LSE_TERMINAL_CHANNEL", "demo")
    calls = library(lambda _: httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=PDF))
    assert research_pdfs.read_paper(PAPER, None) == PDF
    assert calls[0].url.host == "api.londonstrategicedge.com"
