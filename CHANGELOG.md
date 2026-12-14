# Changelog

All notable changes to NEXUS AI are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses semantic versioning.

## [Unreleased]

### Added

- Universal Model Hub (0.4.0): unified provider gateway with honest pricing classification (missing prices stay `unknown`, never free), Smart Router (capability/privacy/budget filters, measured latency + benchmark evidence), billing-honest fallback with circuit breakers (ambiguous paid requests are never blindly duplicated; pre-transmission rejections are labelled `not_transmitted` in the new usage ledger), multi-model council and pipelines, a local benchmark harness whose results feed routing, a unified tool registry with per-model schema conversion, 9 new provider presets (native Anthropic adapter; Mistral, Cerebras, Fireworks, Qwen, GitHub Models, Hugging Face, LocalAI, vLLM, Jan), local-engine probing, tabbed Model Hub UI at `/hub`, and `/route /fallback /compare /ensemble /council /benchmark /usage /cost /budget /quota /integrations /privacy` slash commands. Google integration is identity-status only (no mailbox access) and honestly reports `not_configured` without an OAuth client id. The agent executor's model calls now also go through the gateway (tool-schema passthrough, per-iteration ledger entries `agent:{run_id}:{iteration}`, pre-transmission budget checks; `auto[:profile]` runs re-rank per iteration so fallback works mid-run). Details: `docs/MILESTONE_0.4.0_HUB.md`.

### Fixed

- Engineering pass (2026-12-14, end-to-end re-verification): creating an **Anthropic** provider via the API/UI returned 422 even though the native Anthropic adapter and preset existed — `ProviderCreate.kind` Literal, the frontend `Provider.kind` type, and the provider-form select now include `anthropic`; `/discover <provider-id>` now actually filters to that provider and returns an honest 404 for unknown ids (previously the argument was ignored and all providers were discovered); `/context`, `/history`, and `/compact` accept a session id as their argument when no session is selected (`/context <id>`), instead of silently demanding a payload session. Regression tests in `tests/test_qa_regressions.py` (+3): backend 221 passed / 8 skipped, frontend 13 Vitest + 5 node:test, e2e 9 passed twice. Re-verified clean this pass: providers CRUD (duplicate 409, unknown kind 422, unknown id 404, no key material in any response, FK cascade), session delete leaves no orphan messages, malformed GitHub-token setting degrades to `token_configured: false`, `/screenshot` captures for real, all Hub slash commands (`/compare /council /ensemble /usage /cost /quota /integrations /route /fallback /router /benchmark`) respond honestly on an empty registry, and skills/computer-use frontend calls match backend routes.
- QA pass (2026-12-14, senior QA/dev): safe-mode permission bypass via git write flags (`git branch -D`/creation, `git diff|log|show --output/--ext-diff/--textconv/--no-index`) now correctly requires approval; Windows trailing dot/space and NTFS ADS protected-path bypasses (`.env.`, `.env `) blocked in PathGuard; Gemini adapter now serializes assistant functionCall/functionResponse parts (previously dropped, with empty-parts contents) and merges consecutive same-role turns; auth accepts either valid credential (stale cookie no longer masks a valid Bearer token) and case-insensitive Bearer scheme; custom slash commands: `$10` positional substitution, case-insensitive duplicate/delete, `/budget` preserves the unspecified budget, `/init` uses the latest goal, malformed stored custom/MCP settings no longer 500 (`/api/commands`, `/api/mcp`, MCP manager); missing `usage_ledger` indexes added by migration `e6f7a8b9c0d1` (models declared `index=True`; `alembic check` failed before) with `_schema_is_complete` now verifying named indexes; `GET /api` returns JSON 404 instead of SPA HTML; Playwright e2e no longer races backend startup (globalSetup waits for `/api/health`). Optimizations: project file tree/read offloaded off the event loop (`asyncio.to_thread`), credential Fernet cached with key-rotation invalidation. Regression coverage: `tests/test_qa_regressions.py` (+33 tests), migration index test; backend 218 passed / 8 skipped, coverage 73.8%.
- Windows Python resolution: npm/generated commands and docs used `python3`, which the Windows installer does not create (root/service `test` scripts failed outright on Windows) — now `python` everywhere. Dev-mode Electron backend spawning probes `py`/`python`/`python3` and uses the first that answers `--version` (bare `python` is often the Microsoft Store stub); the system-info endpoint uses the same probing for its Python version. Also fixed npm detection in system info (the `.cmd` shim cannot be spawned directly; now runs npm's CLI through Node / `cmd /c`, reporting the real version instead of "installed"), and aligned `services/api/package.json` version with 0.4.1.
- Release validation (0.4.0): rebuilt the packaged backend and NSIS installer (`NEXUS-AI-Setup-0.4.0.exe`) and smoke-tested them locally — packaged backend applies the Model Hub migration on a fresh data dir and the installed app launches cleanly with no orphan backend. Fixed two smoke-harness bugs found thereby: the installed-app smoke script/CI no longer pass `--disable-gpu` (rejected by current Electron) and now clear a leaked `ELECTRON_RUN_AS_NODE` that made the app exit silently as plain Node. Evidence: `docs/RELEASE_VALIDATION_0.4.0.md`.
- Workflow `command` nodes now fail the node (and the run) when the command exits non-zero, instead of reporting the workflow as `completed` (multi-agent command nodes already behaved this way). Workflow commands also no longer inherit `NEXUS_API_TOKEN` from the environment.
- Database startup no longer falls back silently when an Alembic migration fails: additive repair is attempted, the live schema is verified against the models (tables + columns), and startup aborts loudly if the schema is incomplete. Pre-Alembic databases are stamped at head only once their schema is verified complete.
- Subprocess timeouts in workflows, multi-agent commands, git, Computer Use, and the browser runner now kill the whole process tree (shared `services/processes.py`) instead of leaving orphaned grandchildren running after a timeout.
- Negative/zero `limit` parameters on list endpoints are now rejected (422) instead of reaching SQLite as `LIMIT -1` (unlimited); session/run-event/audit/activity lists and the dashboard active-runs query are bounded.
- `GET /api/agents/runs/{id}/tree` now walks descendants level-by-level instead of loading every agent run, and survives corrupt parent cycles.
- `usePolling` no longer multiplies polling loops on visibility changes, and `useApi` ignores stale responses after the path changes.
- Agent intelligence loop: identical tool calls that fail twice are blocked with an explanation instead of burning iterations (event `repeated_call_blocked`); a run that edited files cannot finish until a verification step ran since the last edit (bounded reminders, event `verification_reminder`); failed tool results carry an in-payload hint to diagnose rather than repeat.
- Agent prompt/context: explicit plan→inspect→act→verify→report operating rules; project stack and git branch detected into the prompt; project memories ranked by relevance to the goal instead of recency alone; history loading bounded to the most recent 400 messages (orphan tool results at the slice boundary dropped).

### Documentation

- Reconciled stale 0.2.0-era status text (`README.md` banner, `IMPLEMENTATION_STATUS.md`, `SECURITY.md` known-gaps, backend package version) with the implemented 0.3.0/0.4.0 feature set.

## [0.4.1] — 2026-12-14

### Added

- Real Ollama Phase-3 validation executed after installing Ollama locally (qwen2.5:1.5b): discovery, gateway chat, streaming (gated live test), real tool calling, two completed agent runs through the gateway with files verified on disk, per-iteration auto-routing, cancellation and disconnection handling — evidence in `MILESTONE_0.4.1_REPORT.md`. Repeatable via `scripts/live_gateway_validation.py`.

### Fixed

- `scripts/build-backend.ps1` now prefers the `py` launcher over bare `python` (often the Microsoft Store stub) when creating `.venv-build`.

- Gateway cancellation: `asyncio.CancelledError` is now explicitly re-raised after ledgering the attempt as `failed_billing_unknown` (on runtimes where it is an `Exception` subclass it was previously swallowed into a generic gateway error). Phase-4 reliability tests added: 429 fallback without billing ambiguity, timeout-after-transmission non-duplication across candidates, auth abort, invalid-model rejection, cancellation propagation.
- Gmail integration status now derives honest states (`not_configured`, `oauth_pending`, `connected`, `permission_revoked`, `connection_error`) from configuration/token presence; identity scopes only, mail access always off.

### Packaging

- Version bumped to 0.4.1; `NEXUS-AI-Setup-0.4.1.exe` rebuilt, silently installed and smoke-tested locally (packaged app 0.4.1, hub migration applied, no orphan backend). Full evidence and blockers: `MILESTONE_0.4.1_REPORT.md`.

## [0.4.0] — 2026-12-14

### Added

- Persistent multi-agent engine: SQLite-backed runs/tasks, restart recovery, pause/resume, bounded retries with idempotency keys, checkpoints.
- Agent Capability Registry: 13 live-computed capabilities; unfulfillable multi-agent assignments are rejected up front.
- Windows Computer Use: permission-gated (`allow_computer_use`, default off) UIA window inspection, allowlisted+confirmed app launch, input, screenshots, persisted emergency stop, full audit.
- Production browser runtime (playwright-core + Chromium) provisioning and honest availability detection.
- GitHub writes (create issue/PR, comment) via single-use prepare/execute approvals; PR check-runs; local branch creation.
- Workflow loop node (capped), resume that skips completed nodes, interrupted-run recovery.
- Integrated Mission Monitor over multi-agent, workflow, and agent missions.

## [0.3.0] — 2026-12-14

### Added

- GitHub Intelligence: repository overview, worktrees, issues/PRs via REST, deterministic PR review findings.
- Browser Automation: SSRF-guarded fetch/inspection and headless-Chromium runs (goto/click/fill/snapshot/assert/screenshot).
- Advanced multi-agent: dependency-graph execution with parallel levels, blackboard sharing, failure policies, optional synthesizer.

## [0.2.0] — 2026-12-13

### Added

- Packaged backend runtime: `nexus-api.spec` builds a PyInstaller onedir bundle with the FastAPI app, Uvicorn, MCP data files, and the PTC runtime.
- Electron startup hardening: free loopback port allocation, three startup attempts, 30-second health timeout, backend log capture and 5 MB rotation, and clean backend shutdown.
- Parent-process watchdog in the backend so a crashed Electron shell does not leave an orphaned API server.
- Electron Builder/NSIS packaging: bundled `nexus-api.exe` under `resources/backend`, renderer under `resources/renderer`, application icon, per-user install, shortcuts, and user-data preservation on uninstall.
- Windows CI workflow that lints, tests, packages the backend, smoke-tests the executable, builds the NSIS installer, and uploads the artifact.
- Diagnostics tab with backend health, runtime mode, model/provider counts, data and log paths, and the captured backend log.
- Playwright E2E harness for the dashboard, diagnostics, project creation, chat empty state, workflows, and skills, plus a CI job that installs Chromium with system dependencies.
- Backend file logging for packaged mode so startup errors survive the windowed PyInstaller build on Windows.
- Gated live-provider and live-application tests for real Ollama discovery, routing, streaming, and agent tool calls.
- Renderer performance pass: lazy-loaded routes, split vendor chunks, memoized Markdown rendering, and polling paused while the window is hidden.
- Renderer reliability: a top-level error boundary shows a recoverable error panel instead of a blank window.
- Backend performance pass: composite SQLite indexes with idempotent creation, eager loading for serialized relationships, optional message/event list payloads, and removal of dead dashboard queries.
- API responses now send `Cache-Control: no-store` for `/api` plus `X-Content-Type-Options` and `Referrer-Policy` headers, and SQLite sets a 5-second busy timeout.
- Backend user-journey integration test covering file creation, command execution, checkpoints, and session/project/memory restoration.
- Game Studio page and API that generate complete 3D projects for Godot (runnable scene), Unity (C# scripts plus an Editor scene builder), and Blender (bpy scene plus GLB export), with overwrite protection and engine-specific next steps.
- Unity, Blender, and Godot MCP presets, including headless Godot configuration, plus persistent MCP stdio sessions, agent tool namespacing (`mcp:<server>:<tool>`), and tool execution from agent runs.
- Playwright coverage for the Game Studio flow, including real file generation through the UI.
- Real-engine generator validation: Godot 4.3 launched the generated project headless and Blender 4.3.2 exported the generated scene to GLB.
- Windows packaging validation: Electron smoke mode (`NEXUS_SMOKE_TEST=1` or `--smoke`) reports backend health and data-directory initialization, a Windows CI step silently installs the NSIS artifact and launches the packaged app, and `scripts/smoke-installed-app.ps1` repeats the check on a real Windows machine.
- Reliability: terminal PTY shutdown no longer blocks the API event loop, timed-out commands kill their process group, malformed NDJSON no longer causes an infinite loop, stream callback errors reach the UI, static-file serving rejects sibling-directory escapes, unhandled API errors are logged without leaking details, Electron validates backend reuse and exact origins, and provider discovery can target a single provider.
- Opt-in screenshot verification: `screenshot` captures the desktop to a confined data directory, `analyze_screenshot` sends it to a vision-capable model, and the agent uses the result to detect errors and verify task completion. Includes a `/screenshot` slash command, a Settings permission toggle, provider-specific multimodal messages for Ollama, OpenAI-compatible, and Gemini, and 13 backend tests plus an E2E toggle test.

### Changed

- Milestone and package versions bumped to `0.2.0`.
- Remote providers without an API key are reported unavailable with an explicit reason instead of contributing unusable models to routing.
- Renderer is served from `resources/renderer` in packaged mode instead of relying on asar unpacking.

### Known limitations

- The Windows installer and `nexus-api.exe` have not been executed on a clean Windows machine in this environment.
- Cloud provider calls remain unverified because no credentials were available; real Ollama calls are verified.
- The Playwright journey passes locally with extracted Chromium system libraries; the CI workflow has not been run from this environment.

## [0.1.0] — 2026-12-13

### Added

- Electron desktop shell with context isolation, sandboxing, restricted preload API, CSP, and navigation blocking.
- React + TypeScript + Tailwind interface with dashboard, AI workspace, project explorer, agent monitor, workflows, skills, terminal, and settings.
- FastAPI runtime with SQLite persistence, CORS restriction, loopback binding, optional session token, and audit logging.
- Provider adapters for Ollama, OpenAI-compatible endpoints, and Google Gemini.
- Live model discovery, model registry, capability detection, and smart model routing.
- Streaming chat endpoint and provider connection diagnostics.
- Autonomous agent loop with tool calls, persisted events, iteration/time limits, cancellation, and resumable command approvals.
- Guarded filesystem tools with path confinement, protected paths, backups, and read limits.
- Command permission classifier with safe-list, approval, and destructive-command blocking.
- Terminal WebSocket with project working directory.
- Slash command registry (40+ commands), custom command templates, `/init` project instructions, `/compact`, `/checkpoint`, and `/memory`.
- Skills loader for bundled, user, and project `SKILL.md` files.
- MCP stdio server manager with connection testing and tool/resource/prompt discovery.
- Workflow CRUD and execution engine with agent, command, filesystem, condition, parallel, and approval nodes.
- Automatic context compaction that summarizes older messages when a session exceeds the model's context budget, keeps recent tool groups intact, injects the summary into the agent prompt, and falls back to budget-aware trimming.
- Architect and orchestrator agents that reason about design and debugging, decompose work, and delegate self-contained tasks to specialist sub-agents with depth and count limits.
- Programmatic Tool Calling (`run_batch`): one TypeScript script performs many file and command actions in a single pass through a guarded stdio bridge, with direct filesystem and process access denied by the Node permission model.
- Node-based workflow editor with save, run, run history, and node-state inspection.
- Backend test suite and frontend unit tests.
- Project documentation set.

### Fixed

- JSON metric/state updates now persist correctly (SQLAlchemy same-object reassignment).
- Shell operators now require approval in safe mode, preventing safe-list prefix chaining.
- File API path-guard violations return HTTP 400 instead of HTTP 500.
- Search results include the match column required by the API schema.
- Model registry and route responses no longer read SQLAlchemy's `Base.metadata` instead of the model metadata column.
- Session responses now serialize message metadata explicitly, avoiding the same `Base.metadata` shadowing bug.

### Known limitations

- Browser automation, Computer Use, GitHub API, marketplace discovery, image understanding, scheduled workflows, and bundled Python runtime are not implemented.
- Windows installer requires Python and API dependencies on the target machine.
