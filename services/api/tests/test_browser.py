from __future__ import annotations

import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.services.browser import (
    BrowserError,
    BrowserUnavailable,
    fetch_page,
    parse_html,
    run_browser_steps,
    validate_steps,
    validate_url,
)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        body = b"<html><head><title>Local Test Page</title></head><body><h1>Hello</h1><p>nexus browser</p><a href=\"/next\">Next</a></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence test server
        pass


@pytest.fixture()
def local_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()


def test_validate_url_blocks_bad_targets():
    with pytest.raises(BrowserError):
        validate_url("ftp://example.com/file")
    with pytest.raises(BrowserError):
        validate_url("https://user:pass@example.com/")
    with pytest.raises(BrowserError, match="loopback"):
        validate_url("http://127.0.0.1:8765/admin")
    with pytest.raises(BrowserError):
        validate_url("http://169.254.169.254/latest/meta-data/", allow_local=True)
    # loopback is allowed only with the explicit flag (local dev targets)
    assert validate_url("http://127.0.0.1:8765/health", allow_local=True)


def test_validate_url_blocks_private_without_local():
    with pytest.raises(BrowserError):
        validate_url("http://192.168.1.10/dashboard")


def test_parse_html_extracts_title_text_links():
    parsed = parse_html(
        "<html><head><title> My Page </title><meta name=\"description\" content=\"desc\"></head>"
        "<body><p>Hello   world</p><script>ignored()</script><a href=\"/x\">Go</a></body></html>",
        "http://localhost:8000/base/",
    )
    assert parsed["title"] == "My Page"
    assert parsed["meta_description"] == "desc"
    assert "Hello world" in parsed["text"]
    assert "ignored" not in parsed["text"]
    assert parsed["links"] == [{"href": "http://localhost:8000/x", "text": "Go"}]


def test_validate_steps_rejects_invalid():
    with pytest.raises(BrowserError, match="unsupported action"):
        validate_steps([{"action": "teleport"}])
    with pytest.raises(BrowserError, match="requires a url"):
        validate_steps([{"action": "goto"}])
    with pytest.raises(BrowserError, match="requires a selector"):
        validate_steps([{"action": "click"}])
    with pytest.raises(BrowserError, match="non-empty"):
        validate_steps([])
    with pytest.raises(BrowserError, match="At most"):
        validate_steps([{"action": "wait", "ms": 1}] * 51)


@pytest.mark.asyncio
async def test_fetch_page_local_server(local_server):
    page = await fetch_page(local_server, allow_local=True)
    assert page["status"] == 200
    assert page["title"] == "Local Test Page"
    assert "nexus browser" in page["text"]
    assert page["links"][0]["text"] == "Next"


@pytest.mark.asyncio
async def test_fetch_page_blocks_loopback_by_default(local_server):
    with pytest.raises(BrowserError, match="loopback"):
        await fetch_page(local_server)


@pytest.mark.asyncio
async def test_run_browser_steps_unavailable_without_node(monkeypatch):
    monkeypatch.setattr("app.services.browser.resolve_node", lambda: None)
    with pytest.raises(BrowserUnavailable, match="Node"):
        await run_browser_steps([{"action": "goto", "url": "http://127.0.0.1:9/"}], allow_local=True)


@pytest.mark.skipif(
    os.environ.get("NEXUS_LIVE_BROWSER") != "1",
    reason="live browser test requires NEXUS_LIVE_BROWSER=1 (Node + playwright-core + Chromium)",
)
@pytest.mark.asyncio
async def test_live_browser_run(local_server):
    result = await run_browser_steps(
        [
            {"action": "goto", "url": local_server},
            {"action": "assert_text", "text": "nexus browser"},
            {"action": "snapshot"},
            {"action": "screenshot"},
        ],
        allow_local=True,
    )
    assert result["ok"] is True
    assert result["results"][1]["ok"] is True
    assert result["results"][2]["title"] == "Local Test Page"
    assert result["results"][3]["screenshot"].endswith(".png")
