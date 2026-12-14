"""0.4.0 Phase E: authorized GitHub writes, checks, local branches."""

from __future__ import annotations

import os

import pytest

from app.services import github as gh


class _FakeResponse:
    def __init__(self, status_code=200, json_data=None, headers=None):
        self.status_code = status_code
        self._json = json_data if json_data is not None else {}
        self.headers = headers or {}
        self.content = b"{}"

    def json(self):
        return self._json


class _FakeClient:
    """Minimal httpx.AsyncClient stand-in recording requests."""

    calls: list = []
    responses: dict = {}

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def request(self, method, path, params=None, json=None):
        type(self).calls.append((method, path, json))
        key = (method, path)
        responder = type(self).responses.get(key) or type(self).responses.get(path)
        if callable(responder):
            return responder(method, path, json)
        if isinstance(responder, _FakeResponse):
            return responder
        return _FakeResponse(200, {"ok": True})

    async def get(self, path, params=None):
        return await self.request("GET", path, params=params)


@pytest.fixture
def fake_github(tmp_path, monkeypatch):
    _FakeClient.calls = []
    _FakeClient.responses = {
        "/user": _FakeResponse(200, {"login": "octo"}, {"x-oauth-scopes": "repo"}),
        "/repos/octo/demo/issues": _FakeResponse(201, {"number": 7, "title": "Bug", "html_url": "https://github.com/octo/demo/issues/7", "state": "open"}),
        "/repos/octo/demo/pulls": _FakeResponse(201, {"number": 9, "title": "Feat", "html_url": "https://github.com/octo/demo/pulls/9", "state": "open"}),
    }
    monkeypatch.setattr(gh.httpx, "AsyncClient", _FakeClient)
    monkeypatch.setenv("NEXUS_GITHUB_TOKEN", "test-token-not-real")
    # Provide a git repo with a GitHub origin via the real CLI.
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)
    (tmp_path / "README.md").write_text("demo\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=tmp_path, check=True)
    subprocess.run(["git", "remote", "add", "origin", "https://github.com/octo/demo.git"], cwd=tmp_path, check=True)
    gh._pending_operations.clear()
    return tmp_path


@pytest.mark.asyncio
async def test_prepare_execute_create_issue(fake_github):
    prepared = gh.prepare_operation("create_issue", {"title": "Bug", "labels": ["bug"]}, fake_github)
    assert prepared["operation_id"] and "Bug" in prepared["preview"]
    result = await gh.execute_operation(prepared["operation_id"], expected_root=fake_github)
    assert result["number"] == 7 and result["url"].endswith("/issues/7")
    # single-use: replay is rejected
    with pytest.raises(gh.GitHubError, match="Unknown or already-executed"):
        await gh.execute_operation(prepared["operation_id"])


@pytest.mark.asyncio
async def test_wrong_project_rejected(fake_github, tmp_path):
    prepared = gh.prepare_operation("create_issue", {"title": "Bug"}, fake_github)
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(gh.GitHubError, match="different project"):
        await gh.execute_operation(prepared["operation_id"], expected_root=other)


@pytest.mark.asyncio
async def test_scope_check_blocks_read_only_token(fake_github, monkeypatch):
    _FakeClient.responses["/user"] = _FakeResponse(200, {"login": "octo"}, {"x-oauth-scopes": "read:user"})
    prepared = gh.prepare_operation("create_pull_request", {"title": "F", "head": "feat", "base": "main"}, fake_github)
    with pytest.raises(gh.GitHubError, match="cannot write"):
        await gh.execute_operation(prepared["operation_id"])


@pytest.mark.asyncio
async def test_no_token_no_write(fake_github, monkeypatch):
    monkeypatch.delenv("NEXUS_GITHUB_TOKEN")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    prepared = gh.prepare_operation("create_issue", {"title": "Bug"}, fake_github)
    with pytest.raises(gh.GitHubError, match="require a token"):
        await gh.execute_operation(prepared["operation_id"])


def test_prepare_validation(fake_github):
    with pytest.raises(gh.GitHubError, match="requires a title"):
        gh.prepare_operation("create_issue", {}, fake_github)
    with pytest.raises(gh.GitHubError, match="issue_number"):
        gh.prepare_operation("add_comment", {"body": "hi"}, fake_github)
    with pytest.raises(gh.GitHubError, match="Unsupported"):
        gh.prepare_operation("delete_repo", {"title": "x"}, fake_github)


@pytest.mark.asyncio
async def test_local_branch_create(fake_github):
    result = await gh.create_local_branch(fake_github, "feature/x")
    assert result["branch"] == "feature/x"
    with pytest.raises(gh.GitHubError):
        await gh.create_local_branch(fake_github, "feature/x")  # already exists


@pytest.mark.skipif(os.environ.get("NEXUS_LIVE_GITHUB") != "1", reason="live GitHub disabled (NEXUS_LIVE_GITHUB=1 with a real token)")
@pytest.mark.asyncio
async def test_live_token_scopes(fake_github):
    scopes = await gh.token_scopes()
    assert scopes["token_configured"] is True
