# NEXUS AI 0.3.0 — Milestone Plan (three pillars)

Started after the 0.2.0 release gate was evaluated (`docs/RELEASE_VALIDATION_0.2.0.md`): 0.2.0 is a
**validated release candidate**; the formal RELEASE READY declaration still awaits a green
GitHub Actions run of `windows-build.yml` and one clean-Windows-VM install. Those external gate
items remain open and are **not** claimed as done by this milestone.

Version strings were bumped to `0.3.0` (backend `settings.version`, TitleBar, AppContext, and the
three `package.json` files).

## Pillar A — GitHub Intelligence

Implemented (`services/api/app/services/github.py`, `routers/github.py`, agent tools `git_overview` / `github_pr_review`):

- Repository overview: current branch, dirty/clean state, changed files, branch list, recent
  commits, remotes, detected GitHub `owner/repo` (https and ssh remote URLs).
- Worktrees: list, create (validated name, optional new/existing branch), remove (main worktree
  and unregistered paths refused). Creates/removes write an audit event.
- Issues and pull requests: read via the GitHub REST API (`api.github.com`), token from
  `NEXUS_GITHUB_TOKEN`/`GITHUB_TOKEN` env only, never exposed by the API.
- Code review: deterministic analysis of a PR's file list/patch — hardcoded-secret patterns,
  added TODO/FIXME, oversized changes, lockfile churn, code changed without test files.
  Findings carry severities (high/medium/low) and counts. No model is involved, so findings are
  reproducible and testable offline.

Not yet: write operations (create issue/PR, comments, reviews submission), pagination beyond the
first page, checks/status rollups per PR.

## Pillar B — Browser Automation

Implemented (`services/api/app/services/browser.py`, `browser_runner.mjs`, `routers/browser.py`,
agent tools `browser_fetch` / `browser_run`):

- Page inspection without JavaScript: guarded fetch (SSRF policy — private/link-local/reserved
  blocked, loopback only with explicit `allow_local`, redirects re-validated, 2 MB cap),
  title/meta/text/link extraction.
- Real headless-Chromium automation via Playwright (`playwright-core`): `goto`, `snapshot`,
  `click`, `fill`, `press`, `wait`, `wait_selector`, `assert_text`, `assert_selector`,
  `screenshot`. Steps run server-side; screenshots land in `<data_dir>/browser-shots/<run_id>/`.
- Honest capability reporting: `/api/browser/capabilities` and a dedicated unavailable error when
  Node or `playwright-core` is missing (packaged builds do not bundle `playwright-core` yet, so
  `browser_run` reports unavailable there instead of faking a run; `browser_fetch` works everywhere).
- Agent tool `browser_run` is gated by the existing `allow_browser` permission (default off);
  the Node subprocess never receives `NEXUS_API_TOKEN`.

Verified live: `NEXUS_LIVE_BROWSER=1` test drove real Chromium against a local server
(goto → assert_text → snapshot → screenshot file written).

Not yet: bundling `playwright-core` + a Chromium build into the packaged app (size/signing
decision), persistent browser sessions/profiles, network capture, PDF export.

## Pillar C — Advanced Multi-Agent System

Implemented (`services/api/app/services/multi_agent.py`, `routers/multi_agent.py`):

- Task graphs over the existing 12 specialist agents + orchestrator (and plain command tasks):
  validation (unique ids, known dependencies, cycle detection with the cycle path reported),
  topological levels, and a dry-run `/plan` endpoint that executes nothing.
- Parallel execution: independent tasks in the same level run concurrently (bounded, default 3),
  proven by a concurrency-tracking fake runner in tests.
- Communication via blackboard: each result is stored and injected into dependent tasks
  (rendered prerequisite sections plus `{{task_id}}` substitution in prompt/command).
- Integration: optional synthesizer agent runs last over the full blackboard and produces one
  integrated output on the run record.
- Failure policies: `fail_fast` (downstream skipped) and `continue` (dependents run with the
  failure visible in context; the run still reports `failed`).
- The default runner reuses `AgentManager` (real agent runs, approvals, metrics) for agent tasks
  and permission-classified shell commands for command tasks. Runs are in-memory (like workflow
  tasks) and publish `multi_agent.*` events on the existing event bus.

Not yet: persisting multi-agent runs in SQLite, per-task approval surfacing in the UI, dynamic
re-planning mid-run, cost/token budgeting per graph.

## UI

One additive page, **Intelligence** (`/intelligence`, sidebar entry), with three sections:
GitHub overview/worktrees/PR review, browser fetch/Chromium run, and multi-agent plan/run with
live status polling. No existing page was rewritten.

## Verification (this milestone, on the 0.2.0 validation machine)

- Backend: **120 tests — 113 passed, 7 skipped, 0 failed** (Python 3.11.18, locked deps);
  ruff clean. New: `test_github.py` (7), `test_browser.py` (8, incl. 1 live-gated), `test_multi_agent.py` (7).
- Live browser test with `NEXUS_LIVE_BROWSER=1`: **passed** against real Chromium.
- Frontend: typecheck passed, vitest 6/6, production build passed, Playwright e2e **9/9**.
  Note: the first e2e run after these changes failed 2 tests because the dev API was still
  applying the first-boot migration/agent-tool merge on the real data dir while the suite hit it
  (health check raced startup); the immediate rerun passed 9/9. Recorded here so the flake is not hidden.
- GitHub live API calls were **not** exercised (no token in this environment); REST shapes are
  covered by fake-transport unit tests, and local git/worktree behaviour by real temp repositories.

## Outstanding gate items carried over from 0.2.0

1. Actual GitHub Actions run of `windows-build.yml` (blocked: no remote/`gh` here).
2. Clean-Windows-VM install test (blocked: no VM).
3. Cloud provider live validation (blocked: no credentials).
4. New-installer rebuild + revalidation for 0.3.0 once the feature set freezes.
