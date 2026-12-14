# NEXUS AI — Tasks

## Completed

- [x] Audit workspace and preserve existing data
- [x] Initialize Git repository and project structure
- [x] FastAPI application, SQLite database, settings, audit logging
- [x] Secure Electron main/preload with restricted IPC and CSP
- [x] React renderer: dashboard, chat, projects, files, agents, workflows, skills, terminal, settings
- [x] Provider adapter interface plus Ollama, OpenAI-compatible, and Gemini adapters
- [x] Live model discovery, model registry, and smart router
- [x] Streaming chat endpoint
- [x] Agent execution loop with tools, limits, events, cancellation, and approvals
- [x] Path-guarded filesystem tools and command permission classifier
- [x] Terminal WebSocket
- [x] Slash command system and custom commands
- [x] `/init` project instruction generation with backup-on-force
- [x] Bundled `SKILL.md` skills and import/toggle APIs
- [x] MCP stdio configuration, discovery, agent tool execution, and Unity/Blender/Godot presets
- [x] Game Studio: Godot, Unity, and Blender 3D project generation with real Godot/Blender validation
- [x] Screenshot verification: opt-in capture, `/screenshot`, vision-model analysis, permission gating, and provider message formats
- [x] Reliability pass: terminal PTY shutdown, command process-group cleanup, streaming errors, static path confinement, generic 500 responses, and provider-scoped discovery
- [x] Windows packaged-app smoke mode (`NEXUS_SMOKE_TEST`), CI install/launch check, and `scripts/smoke-installed-app.ps1`
- [x] Workflow CRUD, execution engine, approvals, editor UI, run history
- [x] Automatic context compaction with persisted summaries and budget-aware trimming
- [x] Sub-agent delegation (`delegate_task`) with depth/count limits and result integration
- [x] Architect and orchestrator agents for reasoning, design, debugging, and decomposition
- [x] Programmatic Tool Calling (`run_batch`) with a guarded TypeScript runtime
- [x] PyInstaller backend runtime (`nexus-api(.exe)`) with parent-process watchdog and persistent file logging
- [x] Electron startup hardening: free port, health checks, retries, log rotation, clean shutdown
- [x] Diagnostics panel with backend status, runtime paths, and log tail
- [x] Windows CI workflow (Ruff, tests, PyInstaller, backend smoke test, NSIS artifact, silent install, packaged-app smoke test)
- [x] Playwright E2E CI job with Chromium system dependencies
- [x] Remote-provider discovery guard: providers without API keys are unavailable
- [x] Real Ollama validation (discovery, routing, streaming chat, agent `write_file` tool call)
- [x] Playwright E2E harness (9 tests, including Game Studio, the screenshot toggle, and a console-error audit) and backend user-journey integration test
- [x] Backend test suite (88 offline, 90 with live Ollama, 3 live-gated)
- [x] Frontend typecheck, build, and unit tests (4 tests)
- [x] Required project documentation

## Active

- [ ] Validate the full Electron launch flow on Windows
- [x] Add end-to-end UI tests for the dashboard, diagnostics, projects, chat empty state, workflows, and skills
- [ ] Improve workflow editor with drag positioning and edge editing

## Blocked

- [ ] Live cloud-provider verification — no credentials available in the build environment
- [ ] Windows installer execution — needs a clean Windows machine or GitHub Actions Windows runner
- [ ] Playwright CI execution — the workflow is ready but this environment has no Git remote or GitHub credentials
- [ ] Windows Credential Manager integration — requires Windows-specific implementation and testing

## Pending

### Developer environment
- [ ] GitHub REST integration (clone, push/pull, issues, PRs, releases, CI status)
- [ ] Worktree isolation, conflict detection, and rollback

### Extensions
- [ ] Marketplace discovery from GitHub repositories
- [ ] Remote MCP transport
- [ ] Plugin permission declarations and install review

### Computer and browser
- [ ] Playwright browser automation with isolated profiles
- [ ] Windows UI Automation and screen observation
- [ ] Computer Use allowlists, confirmation, and emergency stop
- [ ] Screenshot analysis with a vision-capable model
- [ ] Image attachments in chat

### Multi-agent
- [ ] Dependency-aware task graph
- [ ] Parallel execution with scoped worktrees
- [ ] Agent messaging and loop limits

### Intelligence
- [ ] Project Brain semantic index
- [ ] Self-improvement recommendations
- [ ] Automatic documentation generation
- [ ] Scheduled and event-triggered workflows

### Assistant and timeline
- [ ] Task tree with dependency-aware background progress reports
- [ ] Document and spreadsheet previews
- [ ] Telegram bridge for mobile control

### Release
- [ ] Verify the bundled Python runtime and NSIS installer on a clean Windows machine
- [ ] Performance profiling on the target i5-13500 / RTX 2060 machine
- [ ] Security review and public release preparation
