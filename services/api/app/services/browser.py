"""Browser Automation (Milestone 0.3.0, pillar B).

Two layers:

* ``fetch_page`` — dependency-free page inspection (httpx + stdlib HTML
  parsing) with SSRF guards: private/loopback/link-local targets are
  blocked unless the caller explicitly allows loopback (local dev apps).
* Playwright runner — a Node script (``browser_runner.mjs``) driven over
  stdin/stdout that performs real headless-Chromium navigation, interaction
  and assertions for autonomous web tests. It requires ``playwright-core``
  (available in the desktop workspace in development) and a Chromium build;
  when unavailable the service reports that honestly instead of faking a run.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import socket
import sys
import uuid
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from ..config import settings
from .node_runtime import resolve_node
from .processes import communicate_with_timeout

MAX_PAGE_BYTES = 2_000_000
MAX_TEXT_CHARS = 12_000
MAX_STEPS = 50
_ALLOWED_ACTIONS = {
    "goto",
    "snapshot",
    "click",
    "fill",
    "press",
    "wait",
    "wait_selector",
    "assert_text",
    "assert_selector",
    "screenshot",
}


class BrowserError(RuntimeError):
    pass


class BrowserUnavailable(BrowserError):
    pass


def _ip_block_reason(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_local: bool) -> str | None:
    if ip.is_loopback:
        return None if allow_local else "loopback addresses are blocked (pass allow_local for local dev targets)"
    if ip.is_private or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
        return "private/reserved addresses are blocked"
    return None


def validate_url(url: str, *, allow_local: bool = False) -> str:
    """Validate scheme/host and resolved IPs against the SSRF policy."""
    parsed = urlsplit(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise BrowserError(f"Only http/https URLs are allowed: {url!r}")
    if not parsed.hostname:
        raise BrowserError(f"URL has no host: {url!r}")
    if parsed.username or parsed.password:
        raise BrowserError("URLs with embedded credentials are not allowed")
    host = parsed.hostname
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise BrowserError(f"Cannot resolve host {host!r}: {exc}") from exc
    for info in infos:
        sockaddr = info[4]
        try:
            ip = ipaddress.ip_address(sockaddr[0])
        except ValueError:
            continue
        reason = _ip_block_reason(ip, allow_local)
        if reason:
            raise BrowserError(f"Blocked URL {url!r}: {host} resolves to {ip} — {reason}")
    return url.strip()


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.in_title = False
        self.meta_description: str | None = None
        self.links: list[dict[str, str]] = []
        self._current_href: str | None = None
        self._current_text: list[str] = []
        self.text_parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        if tag == "title":
            self.in_title = True
        elif tag in {"script", "style", "noscript"}:
            self._skip_depth += 1
        elif tag == "meta" and (attr.get("name") or "").lower() == "description":
            self.meta_description = attr.get("content")
        elif tag == "a" and attr.get("href"):
            self._current_href = attr["href"]
            self._current_text = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        elif tag in {"script", "style", "noscript"} and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "a" and self._current_href is not None:
            text = " ".join("".join(self._current_text).split())[:200]
            if len(self.links) < 200:
                self.links.append({"href": self._current_href, "text": text})
            self._current_href = None
            self._current_text = []

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self._skip_depth == 0:
            chunk = data.strip()
            if chunk:
                self.text_parts.append(chunk)
        if self._current_href is not None:
            self._current_text.append(data)


def parse_html(html: str, base_url: str) -> dict[str, Any]:
    parser = _PageParser()
    try:
        parser.feed(html)
    except Exception:
        pass
    title = " ".join("".join(parser.title_parts).split())
    text = " ".join(parser.text_parts)
    text = " ".join(text.split())[:MAX_TEXT_CHARS]
    links = [
        {"href": urljoin(base_url, link["href"]), "text": link["text"]}
        for link in parser.links
    ]
    return {
        "title": title or None,
        "meta_description": parser.meta_description,
        "text": text,
        "links": links,
    }


async def fetch_page(url: str, *, allow_local: bool = False, timeout: float = 30.0) -> dict[str, Any]:
    current = validate_url(url, allow_local=allow_local)
    headers = {"User-Agent": "NEXUS-AI Browser/0.4.0"}
    async with httpx.AsyncClient(headers=headers, timeout=timeout, follow_redirects=False) as client:
        for redirect_count in range(6):
            try:
                async with client.stream("GET", current) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise BrowserError(f"Redirect without Location from {current}")
                        current = validate_url(urljoin(current, location), allow_local=allow_local)
                        if redirect_count == 5:
                            raise BrowserError("Too many redirects")
                        continue
                    content_type = response.headers.get("content-type", "")
                    if "html" not in content_type and "text/plain" not in content_type and content_type:
                        raise BrowserError(f"Unsupported content type {content_type!r} at {current}")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_PAGE_BYTES:
                            raise BrowserError(f"Page exceeds the {MAX_PAGE_BYTES} byte limit")
                    status = response.status_code
            except httpx.HTTPError as exc:
                raise BrowserError(f"Fetch failed for {current}: {exc}") from exc
            html = body.decode("utf-8", errors="replace")
            parsed = parse_html(html, current)
            return {"url": current, "status": status, **parsed}
    raise BrowserError("Too many redirects")


def validate_steps(steps: Any, *, allow_local: bool = False) -> list[dict[str, Any]]:
    if not isinstance(steps, list) or not steps:
        raise BrowserError("steps must be a non-empty array")
    if len(steps) > MAX_STEPS:
        raise BrowserError(f"At most {MAX_STEPS} steps per run")
    normalized: list[dict[str, Any]] = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            raise BrowserError(f"Step {index} must be an object")
        action = step.get("action")
        if action not in _ALLOWED_ACTIONS:
            raise BrowserError(f"Step {index}: unsupported action {action!r}; allowed: {sorted(_ALLOWED_ACTIONS)}")
        entry = dict(step)
        if action == "goto":
            if not entry.get("url"):
                raise BrowserError(f"Step {index}: goto requires a url")
            entry["url"] = validate_url(str(entry["url"]), allow_local=allow_local)
        if action in {"click", "fill", "wait_selector", "assert_selector"} and not entry.get("selector"):
            raise BrowserError(f"Step {index}: {action} requires a selector")
        if action == "fill" and "value" not in entry:
            raise BrowserError(f"Step {index}: fill requires a value")
        if action == "assert_text" and not entry.get("text"):
            raise BrowserError(f"Step {index}: assert_text requires text")
        if action == "press" and not entry.get("key"):
            raise BrowserError(f"Step {index}: press requires a key")
        normalized.append(entry)
    return normalized


def browser_runner_path() -> Path:
    return Path(__file__).resolve().parent / "browser_runner.mjs"


def playwright_available() -> bool:
    script = browser_runner_path()
    return script.is_file()


_CHROMIUM_NAMES = ("chrome.exe", "chrome", "chrome-headless-shell.exe", "chrome-headless-shell", "headless_shell")


def _runtime_search_dirs() -> list[tuple[Path, str]]:
    """Candidate browser-runtime roots, most specific (packaged) first."""
    dirs: list[tuple[Path, str]] = []
    exe_dir = Path(sys.executable).resolve().parent
    dirs.append((exe_dir / "browser", "packaged exe sibling"))
    dirs.append((exe_dir.parent / "browser", "packaged resources"))
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append((Path(meipass) / "browser", "PyInstaller bundle"))
    dirs.append((settings.data_dir / "browser-runtime", "provisioned data dir"))
    repo_root = Path(__file__).resolve().parents[4]
    dirs.append((repo_root / "services" / "api" / "browser-runtime", "staged runtime"))
    return dirs


def _find_playwright_core() -> dict[str, Any]:
    override = os.environ.get("NEXUS_PLAYWRIGHT_CORE")
    if override and Path(override).exists():
        return {"available": True, "path": str(Path(override)), "source": "NEXUS_PLAYWRIGHT_CORE"}
    candidates: list[tuple[Path, str]] = []
    for base, source in _runtime_search_dirs():
        candidates.append((base / "node_modules" / "playwright-core", source))
    repo_root = Path(__file__).resolve().parents[4]
    candidates.append((repo_root / "apps" / "desktop" / "node_modules" / "playwright-core", "desktop workspace"))
    candidates.append((repo_root / "node_modules" / "playwright-core", "repo root"))
    for candidate, source in candidates:
        if candidate.is_dir():
            return {"available": True, "path": str(candidate), "source": source}
    return {"available": False, "path": None, "source": None}


def _find_chromium() -> dict[str, Any]:
    override = os.environ.get("NEXUS_CHROMIUM_PATH")
    if override and Path(override).is_file():
        return {"available": True, "path": str(Path(override)), "source": "NEXUS_CHROMIUM_PATH"}
    for base, source in _runtime_search_dirs():
        for sub in ("chromium", "chromium-headless-shell"):
            folder = base / sub
            if not folder.is_dir():
                continue
            for name in _CHROMIUM_NAMES:
                direct = folder / name
                if direct.is_file():
                    return {"available": True, "path": str(direct), "source": source}
            found = sorted(folder.rglob("chrome.exe")) + sorted(folder.rglob("chrome-headless-shell.exe"))
            if found:
                return {"available": True, "path": str(found[0]), "source": source}
    local_app_data = os.environ.get("LOCALAPPDATA")
    cache = Path(local_app_data) / "ms-playwright" if local_app_data else None
    if cache and cache.is_dir():
        candidates = sorted(cache.glob("chromium-*"), reverse=True) + sorted(cache.glob("chromium_headless_shell-*"), reverse=True)
        for folder in candidates:
            for name in _CHROMIUM_NAMES:
                matches = sorted(folder.rglob(name))
                if matches:
                    return {"available": True, "path": str(matches[0]), "source": "ms-playwright cache"}
    return {"available": False, "path": None, "source": None}


def detect_browser_runtime() -> dict[str, Any]:
    """Production browser-runtime detection (Milestone 0.4.0 Phase D).

    Checks, in order: environment overrides, the packaged resources layout
    (``resources/browser`` next to the backend executable), the PyInstaller
    bundle, the provisioned runtime in the data directory
    (``scripts/provision-browser-runtime.ps1``), the staged runtime, the
    desktop workspace (development), and the Playwright browser cache.
    """
    node = resolve_node()
    playwright_core = _find_playwright_core()
    chromium = _find_chromium()
    runner = browser_runner_path()
    hints: list[str] = []
    if not playwright_core["available"]:
        hints.append("playwright-core not found — packaged installs include it under resources/browser")
    if not chromium["available"]:
        hints.append(
            "Chromium not found — run scripts/provision-browser-runtime.ps1, set NEXUS_CHROMIUM_PATH, "
            "or install Playwright browsers (ms-playwright cache)"
        )
    if not node:
        hints.append("Node.js runtime not found (bundled node-runtime expected in packaged installs)")
    return {
        "node": {"available": node is not None, "path": node},
        "playwright_core": playwright_core,
        "chromium": chromium,
        "runner": {"available": runner.is_file(), "path": str(runner)},
        "available": bool(node and playwright_core["available"] and chromium["available"] and runner.is_file()),
        "hints": hints,
    }


async def run_browser_steps(
    steps: Any,
    *,
    allow_local: bool = False,
    timeout_seconds: float = 180.0,
    stop_on_error: bool = True,
) -> dict[str, Any]:
    normalized = validate_steps(steps, allow_local=allow_local)
    node = resolve_node()
    if not node:
        raise BrowserUnavailable("Node.js runtime not found; browser automation needs the bundled Node runtime")
    script = browser_runner_path()
    if not script.is_file():
        raise BrowserUnavailable(f"Browser runner script missing: {script}")
    run_id = uuid.uuid4().hex[:12]
    shots_dir = settings.data_dir / "browser-shots" / run_id
    shots_dir.mkdir(parents=True, exist_ok=True)
    runtime = detect_browser_runtime()
    payload = {
        "steps": normalized,
        "allowLocal": allow_local,
        "stopOnError": stop_on_error,
        "shotsDir": str(shots_dir),
        "chromiumPath": runtime["chromium"]["path"],
        "playwrightCore": runtime["playwright_core"]["path"],
    }
    env = os.environ.copy()
    env.pop("NEXUS_API_TOKEN", None)
    try:
        process = await asyncio.create_subprocess_exec(
            node,
            str(script),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        stdout, stderr = await communicate_with_timeout(
            process,
            max(10.0, min(timeout_seconds, 900.0)),
            input_data=json.dumps(payload).encode("utf-8"),
        )
    except TimeoutError:
        raise BrowserError(f"Browser run timed out after {timeout_seconds:.0f}s") from None
    except OSError as exc:
        raise BrowserUnavailable(f"Failed to launch Node browser runner: {exc}") from exc
    output = stdout.decode("utf-8", errors="replace").strip()
    last_line = output.splitlines()[-1] if output else ""
    try:
        result = json.loads(last_line) if last_line else {}
    except json.JSONDecodeError:
        result = {}
    if not isinstance(result, dict) or "ok" not in result:
        detail = stderr.decode("utf-8", errors="replace").strip()[-2000:]
        raise BrowserUnavailable(f"Browser runner produced no result (exit {process.returncode}): {detail or output[-500:]}")
    if result.get("code") == "PLAYWRIGHT_UNAVAILABLE":
        raise BrowserUnavailable(str(result.get("error") or "playwright-core is not available"))
    result.setdefault("run_id", run_id)
    result.setdefault("shots_dir", str(shots_dir))
    return result
