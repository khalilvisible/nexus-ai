"""GitHub Intelligence (Milestone 0.3.0, pillar A).

Local git operations (branches, status, worktrees) run through the ``git``
CLI with argv lists (no shell). Remote GitHub data (issues, pull requests,
PR file lists) is read through the GitHub REST API with an optional token
from the environment (``NEXUS_GITHUB_TOKEN`` or ``GITHUB_TOKEN``); the token
is never returned by any endpoint. Code review analysis is deterministic:
it inspects the PR file list/patch for risk signals without calling a model.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
from pathlib import Path
from typing import Any

import httpx

GITHUB_API_BASE = "https://api.github.com"
_WORKTREE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_REMOTE_RE = re.compile(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?\s*$")
_SECRET_PATTERNS = [
    (re.compile(r"(?i)(api[_-]?key|secret|password|passwd)\s*[:=]\s*['\"][^'\"]{8,}['\"]"), "possible hardcoded credential"),
    (re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"), "private key material"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "GitHub token"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key id"),
]
_TODO_RE = re.compile(r"(?i)\b(TODO|FIXME|HACK|XXX)\b")


class GitHubError(RuntimeError):
    """Raised for git CLI, remote parsing, or GitHub API failures."""


def github_token() -> str | None:
    return os.environ.get("NEXUS_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or None


def _git_executable() -> str:
    exe = shutil.which("git")
    if not exe:
        raise GitHubError("git CLI not found on PATH; install Git to use GitHub Intelligence")
    return exe


async def _run_git(root: Path, *args: str, timeout: float = 60.0) -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            _git_executable(),
            *args,
            cwd=str(root),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except TimeoutError:
        raise GitHubError(f"git {' '.join(args[:2])} timed out after {timeout:.0f}s") from None
    except OSError as exc:
        raise GitHubError(f"failed to run git: {exc}") from exc
    if process.returncode != 0:
        message = stderr.decode("utf-8", errors="replace").strip()
        raise GitHubError(message or f"git {' '.join(args[:2])} failed with exit code {process.returncode}")
    return stdout.decode("utf-8", errors="replace")


def validate_repo_root(root: Path) -> Path:
    resolved = root.expanduser().resolve()
    if not resolved.is_dir():
        raise GitHubError(f"Project path does not exist: {resolved}")
    return resolved


def parse_github_remote(url: str) -> tuple[str, str] | None:
    match = _REMOTE_RE.search(url.strip())
    if not match:
        return None
    owner, repo = match.group(1), match.group(2)
    if owner in {".", ".."} or repo in {".", "..", ""}:
        return None
    return owner, repo


async def _remote_owner_repo(root: Path) -> tuple[str, str]:
    try:
        url = await _run_git(root, "remote", "get-url", "origin", timeout=15.0)
    except GitHubError as exc:
        raise GitHubError(f"No 'origin' remote configured: {exc}") from exc
    parsed = parse_github_remote(url)
    if not parsed:
        raise GitHubError(f"Remote 'origin' is not a GitHub repository: {url.strip()}")
    return parsed


async def repo_overview(root: Path) -> dict[str, Any]:
    root = validate_repo_root(root)
    try:
        await _run_git(root, "rev-parse", "--git-dir", timeout=15.0)
    except GitHubError:
        raise GitHubError(f"{root} is not a git repository") from None
    branch = (await _run_git(root, "branch", "--show-current", timeout=15.0)).strip()
    status_raw = await _run_git(root, "status", "--porcelain", timeout=30.0)
    changed = [line for line in status_raw.splitlines() if line.strip()]
    branches_raw = await _run_git(root, "branch", "--format=%(refname:short)", timeout=15.0)
    branches = [line.strip() for line in branches_raw.splitlines() if line.strip()]
    log_raw = await _run_git(root, "log", "--oneline", "-10", timeout=15.0)
    commits = [
        {"hash": line.split(" ", 1)[0], "subject": line.split(" ", 1)[1] if " " in line else ""}
        for line in log_raw.splitlines()
        if line.strip()
    ]
    remotes_raw = await _run_git(root, "remote", "-v", timeout=15.0)
    remotes = {}
    for line in remotes_raw.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] not in remotes:
            remotes[parts[0]] = parts[1]
    github_remote = None
    for url in remotes.values():
        parsed = parse_github_remote(url)
        if parsed:
            github_remote = {"owner": parsed[0], "repo": parsed[1], "url": url}
            break
    return {
        "path": str(root),
        "branch": branch or None,
        "clean": not changed,
        "changed_files": changed[:200],
        "changed_count": len(changed),
        "branches": branches[:200],
        "recent_commits": commits,
        "remotes": remotes,
        "github": github_remote,
    }


def _parse_worktree_list(raw: str) -> list[dict[str, Any]]:
    worktrees: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in raw.splitlines():
        key, _, value = line.partition(" ")
        if key == "worktree":
            current = {"path": value.strip(), "branch": None, "head": None, "bare": False}
            worktrees.append(current)
        elif current is not None:
            if key == "HEAD":
                current["head"] = value.strip()
            elif key == "branch":
                current["branch"] = value.strip().removeprefix("refs/heads/")
            elif key == "bare":
                current["bare"] = True
    return worktrees


async def list_worktrees(root: Path) -> list[dict[str, Any]]:
    root = validate_repo_root(root)
    raw = await _run_git(root, "worktree", "list", "--porcelain", timeout=30.0)
    return _parse_worktree_list(raw)


async def create_worktree(
    root: Path,
    name: str,
    *,
    branch: str | None = None,
    create_branch: bool = False,
) -> dict[str, Any]:
    root = validate_repo_root(root)
    if not _WORKTREE_NAME_RE.match(name or ""):
        raise GitHubError("Worktree name must start alphanumeric and contain only letters, digits, '.', '_' or '-' (max 64 chars)")
    target = (root.parent / f"{root.name}-{name}").resolve()
    if target.exists():
        raise GitHubError(f"Worktree path already exists: {target}")
    args = ["worktree", "add"]
    branch_name = branch or f"feature/{name}"
    if create_branch:
        args += ["-b", branch_name, str(target)]
    elif branch:
        args += [str(target), branch]
    else:
        args += ["-b", branch_name, str(target)]
    await _run_git(root, *args, timeout=120.0)
    return {"path": str(target), "name": name, "branch": branch_name}


async def remove_worktree(root: Path, path: str, *, force: bool = False) -> dict[str, Any]:
    root = validate_repo_root(root)
    target = Path(path).expanduser().resolve()
    worktrees = await list_worktrees(root)
    known = {Path(item["path"]).resolve() for item in worktrees}
    if target not in known:
        raise GitHubError(f"Not a registered worktree of this repository: {target}")
    main = Path(worktrees[0]["path"]).resolve() if worktrees else None
    if target == main:
        raise GitHubError("Refusing to remove the main worktree")
    args = ["worktree", "remove"]
    if force:
        args.append("--force")
    args.append(str(target))
    await _run_git(root, *args, timeout=120.0)
    return {"path": str(target), "removed": True, "forced": force}


async def _github_get(path: str, params: dict[str, Any] | None = None) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "NEXUS-AI/0.3.0",
    }
    token = github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        async with httpx.AsyncClient(base_url=GITHUB_API_BASE, headers=headers, timeout=30.0) as client:
            response = await client.get(path, params=params or {})
    except httpx.HTTPError as exc:
        raise GitHubError(f"GitHub API request failed: {exc}") from exc
    if response.status_code == 401:
        raise GitHubError("GitHub API returned 401 — set NEXUS_GITHUB_TOKEN/GITHUB_TOKEN to a valid token")
    if response.status_code == 404:
        raise GitHubError(f"GitHub API returned 404 for {path} (repo missing or token lacks access)")
    if response.status_code >= 400:
        raise GitHubError(f"GitHub API returned {response.status_code} for {path}")
    data = response.json()
    return data


def _normalize_issue(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "number": item.get("number"),
        "title": item.get("title"),
        "state": item.get("state"),
        "author": (item.get("user") or {}).get("login"),
        "labels": [label.get("name") for label in item.get("labels", []) if isinstance(label, dict)],
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "url": item.get("html_url"),
        "is_pull_request": "pull_request" in item,
        "comments": item.get("comments"),
    }


async def list_issues(root: Path, state: str = "open") -> dict[str, Any]:
    owner, repo = await _remote_owner_repo(validate_repo_root(root))
    data = await _github_get(
        f"/repos/{owner}/{repo}/issues",
        {"state": state, "per_page": 50, "sort": "updated", "direction": "desc"},
    )
    return {"owner": owner, "repo": repo, "state": state, "issues": [_normalize_issue(i) for i in data]}


async def list_pull_requests(root: Path, state: str = "open") -> dict[str, Any]:
    owner, repo = await _remote_owner_repo(validate_repo_root(root))
    data = await _github_get(
        f"/repos/{owner}/{repo}/pulls",
        {"state": state, "per_page": 50, "sort": "updated", "direction": "desc"},
    )
    pulls = []
    for item in data:
        normalized = _normalize_issue(item)
        normalized.update(
            {
                "draft": item.get("draft"),
                "head_ref": (item.get("head") or {}).get("ref"),
                "base_ref": (item.get("base") or {}).get("ref"),
                "additions": item.get("additions"),
                "deletions": item.get("deletions"),
                "changed_files": item.get("changed_files"),
            }
        )
        pulls.append(normalized)
    return {"owner": owner, "repo": repo, "state": state, "pull_requests": pulls}


def analyze_pr_diff(files: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministic code-review heuristics over a GitHub PR file list."""
    findings: list[dict[str, Any]] = []
    total_additions = 0
    total_deletions = 0
    has_code_change = False
    has_test_change = False
    lockfile_names = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "requirements.lock", "poetry.lock", "Cargo.lock", "go.sum"}
    for entry in files:
        filename = entry.get("filename", "")
        additions = int(entry.get("additions") or 0)
        deletions = int(entry.get("deletions") or 0)
        total_additions += additions
        total_deletions += deletions
        if entry.get("status") == "removed":
            if additions + deletions > 200:
                findings.append({"severity": "medium", "file": filename, "message": f"Large deletion ({deletions} lines removed); confirm the removal is intentional"})
            continue
        lowered = filename.lower()
        is_test = any(part in lowered for part in ("test", "spec", "__tests__")) or lowered.startswith("tests/")
        is_lockfile = Path(filename).name in lockfile_names
        if not is_lockfile and not is_test:
            has_code_change = True
        if is_test:
            has_test_change = True
        if additions + deletions > 1000:
            findings.append({"severity": "medium", "file": filename, "message": f"Very large change ({additions}+/-{deletions}); consider splitting the PR"})
        if is_lockfile and additions + deletions > 500:
            findings.append({"severity": "low", "file": filename, "message": "Large lockfile churn; verify the dependency change is expected"})
        patch = entry.get("patch") or ""
        for line in patch.splitlines():
            if not line.startswith("+") or line.startswith("+++"):
                continue
            for pattern, message in _SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append({"severity": "high", "file": filename, "message": f"{message} in added lines"})
                    break
            if _TODO_RE.search(line):
                findings.append({"severity": "low", "file": filename, "message": "Added TODO/FIXME marker"})
                break
    if has_code_change and not has_test_change:
        findings.append({"severity": "medium", "file": None, "message": "Code changed but no test files were modified in this PR"})
    severity_rank = {"high": 0, "medium": 1, "low": 2, "info": 3}
    findings.sort(key=lambda item: severity_rank.get(item["severity"], 9))
    return {
        "files_changed": len(files),
        "additions": total_additions,
        "deletions": total_deletions,
        "has_code_change": has_code_change,
        "has_test_change": has_test_change,
        "findings": findings[:100],
        "finding_counts": {
            severity: sum(1 for item in findings if item["severity"] == severity)
            for severity in ("high", "medium", "low", "info")
        },
    }


async def review_pull_request(root: Path, number: int) -> dict[str, Any]:
    owner, repo = await _remote_owner_repo(validate_repo_root(root))
    pr = await _github_get(f"/repos/{owner}/{repo}/pulls/{number}")
    files = await _github_get(
        f"/repos/{owner}/{repo}/pulls/{number}/files",
        {"per_page": 100, "page": 1},
    )
    summary = analyze_pr_diff(files if isinstance(files, list) else [])
    return {
        "owner": owner,
        "repo": repo,
        "number": number,
        "title": pr.get("title"),
        "state": pr.get("state"),
        "draft": pr.get("draft"),
        "author": (pr.get("user") or {}).get("login"),
        "head_ref": (pr.get("head") or {}).get("ref"),
        "base_ref": (pr.get("base") or {}).get("ref"),
        "url": pr.get("html_url"),
        "mergeable": pr.get("mergeable"),
        "files_truncated": isinstance(files, list) and len(files) >= 100,
        "review": summary,
    }
