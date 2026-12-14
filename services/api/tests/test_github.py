from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from app.services.github import (
    GitHubError,
    analyze_pr_diff,
    create_worktree,
    list_issues,
    list_worktrees,
    parse_github_remote,
    remove_worktree,
    repo_overview,
    review_pull_request,
)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git CLI not available")


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@nexus.local"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "NEXUS Test"], cwd=path, check=True, capture_output=True)
    (path / "README.md").write_text("# test repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=path, check=True, capture_output=True)
    return path


def test_parse_github_remote():
    assert parse_github_remote("https://github.com/owner/repo.git") == ("owner", "repo")
    assert parse_github_remote("https://github.com/owner/repo") == ("owner", "repo")
    assert parse_github_remote("git@github.com:owner/repo.git") == ("owner", "repo")
    assert parse_github_remote("ssh://git@github.com/owner/repo.git") == ("owner", "repo")
    assert parse_github_remote("https://gitlab.com/owner/repo.git") is None
    assert parse_github_remote("/local/path/repo") is None


def test_analyze_pr_diff_flags_secrets_and_missing_tests():
    files = [
        {
            "filename": "app/config.py",
            "additions": 20,
            "deletions": 2,
            "status": "modified",
            "patch": "+api_key = \"sk-1234567890abcdef\"\n+# TODO: rotate this\n def ok(): pass",
        },
        {"filename": "src/big.py", "additions": 900, "deletions": 300, "status": "modified"},
    ]
    result = analyze_pr_diff(files)
    assert result["files_changed"] == 2
    assert result["additions"] == 920
    assert result["has_code_change"] is True
    assert result["has_test_change"] is False
    severities = [finding["severity"] for finding in result["findings"]]
    assert severities[0] == "high"
    assert result["finding_counts"]["high"] == 1
    assert any("no test files" in finding["message"] for finding in result["findings"])
    assert any("Very large change" in finding["message"] for finding in result["findings"])


def test_analyze_pr_diff_clean_with_tests():
    files = [
        {"filename": "app/main.py", "additions": 5, "deletions": 1, "status": "modified", "patch": "+print('hi')"},
        {"filename": "tests/test_main.py", "additions": 10, "deletions": 0, "status": "modified"},
    ]
    result = analyze_pr_diff(files)
    assert result["has_test_change"] is True
    assert result["finding_counts"]["high"] == 0


@pytest.mark.asyncio
async def test_repo_overview_and_worktree_roundtrip(tmp_path: Path):
    repo = _init_repo(tmp_path / "repo")
    (repo / "README.md").write_text("# changed\n", encoding="utf-8")

    overview = await repo_overview(repo)
    assert overview["branch"] == "main"
    assert overview["clean"] is False
    assert overview["recent_commits"][0]["subject"] == "initial"
    assert "main" in overview["branches"]

    created = await create_worktree(repo, "feat1")
    created_path = Path(created["path"])
    assert created_path.is_dir()
    assert created["branch"] == "feature/feat1"

    worktrees = await list_worktrees(repo)
    assert len(worktrees) == 2

    with pytest.raises(GitHubError):
        await remove_worktree(repo, str(repo))  # main worktree is protected

    removed = await remove_worktree(repo, str(created_path))
    assert removed["removed"] is True
    assert not created_path.exists()
    assert len(await list_worktrees(repo)) == 1


@pytest.mark.asyncio
async def test_create_worktree_rejects_bad_names(tmp_path: Path):
    repo = _init_repo(tmp_path / "repo")
    with pytest.raises(GitHubError):
        await create_worktree(repo, "../evil")
    with pytest.raises(GitHubError):
        await create_worktree(repo, "")


@pytest.mark.asyncio
async def test_list_issues_and_review_with_fake_api(tmp_path: Path, monkeypatch):
    repo = _init_repo(tmp_path / "repo")
    subprocess.run(
        ["git", "remote", "add", "origin", "https://github.com/example/demo.git"],
        cwd=repo, check=True, capture_output=True,
    )
    called: list[str] = []

    async def fake_get(path, params=None):
        called.append(path)
        if path.endswith("/issues"):
            return [{
                "number": 7, "title": "Bug", "state": "open",
                "user": {"login": "octocat"}, "labels": [{"name": "bug"}],
                "created_at": "2026-01-01", "updated_at": "2026-01-02",
                "html_url": "https://github.com/example/demo/issues/7", "comments": 2,
            }]
        if path.endswith("/files"):
            return [{"filename": "app.py", "additions": 3, "deletions": 1, "status": "modified",
                     "patch": "+password = \"hunter2hunter2\""}]
        return {
            "title": "Demo PR", "state": "open", "draft": False,
            "user": {"login": "octocat"}, "head": {"ref": "feature/x"}, "base": {"ref": "main"},
            "html_url": "https://github.com/example/demo/pull/3", "mergeable": True,
        }

    monkeypatch.setattr("app.services.github._github_get", fake_get)

    issues = await list_issues(repo)
    assert issues["owner"] == "example" and issues["repo"] == "demo"
    assert issues["issues"][0]["number"] == 7
    assert issues["issues"][0]["author"] == "octocat"

    review = await review_pull_request(repo, 3)
    assert review["title"] == "Demo PR"
    assert review["review"]["finding_counts"]["high"] == 1
    assert any(path.endswith("/pulls/3") for path in called)


def test_github_api_routes(client, tmp_path: Path):
    repo = _init_repo(tmp_path / "repo")
    created = client.post(
        "/api/projects",
        json={"name": "GH Test", "path": str(repo), "description": ""},
    )
    assert created.status_code == 201
    project_id = created.json()["id"]

    status = client.get("/api/github/status")
    assert status.status_code == 200
    assert status.json()["git_available"] is True

    overview = client.get(f"/api/github/projects/{project_id}/overview")
    assert overview.status_code == 200
    assert overview.json()["branch"] == "main"

    worktrees = client.get(f"/api/github/projects/{project_id}/worktrees")
    assert worktrees.status_code == 200
    assert len(worktrees.json()["worktrees"]) == 1

    missing = client.get("/api/github/projects/nope/overview")
    assert missing.status_code == 404
