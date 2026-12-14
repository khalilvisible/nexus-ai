# NEXUS AI — Project Memory

## Purpose

This file preserves the architectural decisions and working context needed to resume development in a new session. Update it when a decision changes.

## Current milestone

`0.2.0` — foundation, provider layer, agent loop, project tools, workflows, sub-agent orchestration, PTC batch execution, diagnostics, and a bundled backend runtime are implemented. Real Ollama validation passed (discovery, routing, streaming, agent tool call). Game Studio generates Godot, Unity, and Blender projects; the Godot and Blender generators were validated with real engine binaries. Screenshot verification is implemented but untested on a graphical desktop and no vision model is installed. Windows installer execution, cloud-provider validation, and live engine MCP connections remain unverified.

## Key decisions

1. **Electron + React + FastAPI + SQLite.** Chosen for Windows desktop delivery, typed IPC boundaries, and a fully local runtime. The API is a separate process so it can be tested and reused without Electron.
2. **Loopback-only API with per-launch token.** Packaged mode sets a random HttpOnly cookie; development mode allows unauthenticated loopback requests for usability.
3. **Renderer is untrusted.** Context isolation, sandbox, no Node integration, restricted preload, CSP, and sender validation are non-negotiable.
4. **Provider abstraction, not provider-specific UI.** `ProviderAdapter` exposes models, chat, streaming, and capabilities. New providers register in `services/providers/__init__.py`.
5. **Only live, authenticated endpoints mark models available.** Discovery never treats a public catalog entry as installed; remote providers without an API key are reported unavailable with an explicit reason.
6. **Agent tools are guarded by default.** `PathGuard` confines paths; `classify_command` blocks destructive commands and gates others behind approval.
7. **Persistence before presentation.** Agent runs, events, approvals, workflows, and audit records are stored in SQLite; the UI reads actual state.
8. **Honest status reporting.** Mocked, partial, blocked, and unimplemented features are labeled explicitly in `IMPLEMENTATION_STATUS.md` and `TEST_REPORT.md`.
9. **Bundled skills are data, not code.** `SKILL.md` files provide instructions and permission declarations; they are never executed automatically.
10. **Workflows are persisted graphs.** `WorkflowRun` stores context and node states so approval pauses can resume.
11. **Sub-agents are child runs, not separate services.** `delegate_task` creates an `AgentRun` with `parent_run_id`/`depth` context and waits for its final message; depth and count are capped in `config.py`.
12. **PTC scripts run in a Node permission sandbox.** `run_batch` executes TypeScript with `--permission`; direct `fs` and `child_process` are denied, and all actions go through the guarded `nexus` stdio bridge.
13. **The packaged backend is a PyInstaller onedir bundle.** `nexus-api.spec` builds `nexus-api(.exe)`; Electron starts it from `resources/backend` on a dynamically allocated loopback port.
14. **User data never lives in the install directory.** Packaged data goes to `<userData>/data`, logs to `<userData>/logs`; NSIS uninstall keeps both.
15. **Game Studio scaffolds engine-native projects.** `game_studio.py` generates deterministic Godot/Unity/Blender output guarded by `PathGuard`; it does not claim engine compilation unless a real binary ran the output.
16. **Screenshot verification is opt-in.** `allow_screenshots` defaults to false; captures are confined to `<data_dir>/screenshots`, and `analyze_screenshot` only accepts files in that directory so screen images cannot be used to exfiltrate arbitrary files.
17. **MCP tools are namespaced.** Agent-visible MCP tools are `mcp:<server_id>:<tool>` and are executed through `mcp_manager.call_tool`, so they cannot collide with built-in tools.
18. **List endpoints trim optional payloads.** Session lists and run lists accept `include_messages=false` / `include_events=false`; the UI fetches full details only for the selected item. Routes are lazy-loaded and heavy Markdown/terminal code is split into on-demand chunks. Hot-path SQLite indexes are declared in the models and created idempotently by `init_db()` for existing databases.

## Important implementation details

- Data directory: `NEXUS_DATA_DIR` override → `%LOCALAPPDATA%\NEXUS-AI-DATA` on Windows → `~/.local/share/NEXUS-AI-DATA` on Linux.
- Database: SQLite WAL, foreign keys on, `SessionLocal` with `expire_on_commit=False`.
- Provider secrets: Fernet-encrypted in the provider row; only `has_api_key` is exposed.
- Agent loop: `services/api/app/services/agent_executor.py`; limits in `config.py`.
- Sub-agents: `delegate_task` interception in `agent_executor.py`; child runs share the session and report through tool results.
- PTC: `services/api/app/services/batch.py` plus `batch_runtime.mjs`; scripts use `globalThis.nexus` and cannot touch the filesystem directly.
- Packaging: `services/api/nexus-api.spec`, `services/api/backend_entry.py`, `scripts/build-backend.*`, and `scripts/build-windows.ps1`.
- Electron runtime: `apps/desktop/electron/main.cjs` owns port allocation, health checks, retries, logs, and shutdown.
- Context compaction: `services/api/app/services/compaction.py`; budget/keep/reserve in `config.py`; summaries are stored in `session.summary` and injected into the agent system prompt.
- Tools: `services/api/app/services/tools.py`; schemas in `TOOL_SCHEMAS`.
- Slash commands: `services/api/app/routers/commands.py`; custom commands stored in `app_settings`.
- Workflows: `services/api/app/services/workflow_engine.py`; node types `start`, `end`, `agent`, `command`, `filesystem`, `condition`, `parallel`, `approval`.
- Game Studio: `services/api/app/services/game_studio.py` plus `routers/games.py`; engine presets live in `mcp_presets.py`; the page is `/games`.
- Screenshots: `services/api/app/services/screenshots.py` captures PNGs; `services/api/app/services/vision.py` selects a vision model and builds provider-specific multimodal messages. Tools live in `tools.py` as `screenshot` and `analyze_screenshot`.
- MCP sessions: `services/api/app/services/mcp_manager.py` keeps persistent stdio sessions and exposes tools to the agent executor.
- Frontend routes: `/`, `/chat`, `/projects`, `/files`, `/agents`, `/workflows`, `/skills`, `/terminal`, `/settings`, `/games`.
- Skills source resolution: repository `skills/`, user data `skills/`, and `<project>/.nexus/skills`.

## Bugs found and fixed in this milestone

- SQLAlchemy JSON columns did not persist when the same dict object was reassigned after mutation. Agent metrics and workflow node states now assign copies (`dict(metrics)`, `dict(states)`).
- Safe-mode command classification allowed a safe prefix followed by shell operators (for example `git status && ...`). Operators now require approval in every mode except `full`.
- File path-guard violations surfaced as HTTP 500. They now return HTTP 400.
- Search results omitted the `column` field required by `SearchResult`.
- SQLAlchemy `Base.metadata` shadowed `ModelRecord.metadata` and `Message.metadata` when validating API models; provider and session routers now build output schemas explicitly from `metadata_`.
- ChatPage referenced `runActive` before declaration under `noUnusedLocals`/strict checks; declaration moved above `submit`. Pending user messages now persist until a run reaches a terminal state.
- Manual `/compact` stored a summary that the agent loop never read. Automatic compaction now runs before each agent run, and the stored summary is included in the system prompt.
- Remote providers without an API key (for example OpenRouter's public model catalog) were marked available and could win routing, then fail with 401. Discovery now raises an explicit missing-key error, marks stale models unavailable, and the router only sees authenticated live endpoints.
- The first Playwright navigation timed out while Vite compiled the renderer. `navigationTimeout` is now 120 seconds.
- Closing a terminal WebSocket could freeze the API: `PtyProcess.close()` calls a blocking `waitpid()` after EOF. `_close_pty()` now sends SIGKILL, reaps with `WNOHANG`, and closes the descriptor without `isalive()`.
- `streamChat` used a `continue` inside the NDJSON parse catch, which skipped recomputing the newline index and could loop forever on a malformed or blank line. Parsing is now separated from callback execution, and callback errors propagate.
- Timed-out `run_command` calls killed only the shell. Commands now start in a new session and the whole process group receives SIGKILL.
- Static SPA serving used a string-prefix check; `Path.is_relative_to` now prevents sibling-directory escapes.
- Electron reused any healthy backend even when it required an unknown session token; it now checks a protected endpoint and allocates a fresh port when reuse is unsafe. Origin checks use exact `URL.origin` comparisons.

## Working notes for future sessions

- `apply_patch` is available from `/home/user/workspace` but was unreliable from `services/api`; run it from the workspace root.
- FastAPI 0.168 uses lazy `_IncludedRouter` entries, so `app.routes` may look sparse even though endpoints work. Verify with `TestClient`.
- Tests must set `NEXUS_DATA_DIR` before importing `app.main`; `tests/conftest.py` does this at import time.
- `/init` intentionally bypasses `PathGuard.validate(write=True)` for `.nexus/NEXUS.md` because `.nexus` is otherwise protected from agent writes. It still uses `guard.resolve()` to prevent symlink/path escapes.
- Ollama 0.40.22 runs locally on `127.0.0.1:11434` with `qwen2.5:0.5b`; set `NEXUS_LIVE_OLLAMA_URL` to run the live tests. Cloud providers have no credentials here, so those live tests stay skipped.
- `npm install` and the first Vite build are slow; use `npm run typecheck` for fast feedback.
- The Electron app supports `NEXUS_SMOKE_TEST=1` (or `--smoke`): it starts the bundled backend, writes `{ok, origin, dataDir}` to `NEXUS_SMOKE_RESULT`, and exits without creating a window. The Windows CI job installs the NSIS artifact silently and runs this check.
- On Debian/Ubuntu, PyInstaller needs `libpython3.11.so`; the system Python lacks it and there is no root. Build with the `uv`-installed Python in `services/api/.venv-build-uv` (`.venv-build-uv/bin/python -m PyInstaller ...`). Windows runners from `actions/setup-python` include the DLL.
- The container has no display server: real screenshot capture fails with `unable to open X server`, which is the expected honest result. Only `qwen2.5:0.5b` is installed, so no real vision analysis has run.
- Godot 4.3 and Blender 4.3.2 were downloaded to `/tmp` for generator validation; the generated Godot project ran headless and the Blender script exported a GLB. Unity remains static-only.
- Playwright Chromium can launch here after extracting `libatk-1.0-0`, `libatk-bridge2.0-0`, `libatspi2.0-0`, `libxcomposite1`, and `libxdamage1` with `apt-get download` + `dpkg-deb -x` and setting `LD_LIBRARY_PATH`. All 6 E2E tests pass.

## Next recommended steps

1. Run `.github/workflows/windows-build.yml` and test the NSIS installer on a clean Windows machine.
2. Execute the Playwright journey on a Windows runner or a machine with Chromium system libraries.
3. Run a cloud-provider live test with secure credentials and record the result in `TEST_REPORT.md`.
4. Test screenshot capture on a graphical desktop (Windows/macOS/Linux) and run `analyze_screenshot` with a real vision model such as `llava`.
5. Connect real Unity, Blender, and Godot MCP servers and record tool discovery/call evidence.
6. Implement GitHub API integration and worktree isolation.
7. Begin browser automation with explicit permission scopes.
