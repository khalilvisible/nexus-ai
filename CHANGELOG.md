# Changelog

All notable changes to NEXUS AI are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses semantic versioning.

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
