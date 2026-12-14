# NEXUS AI

**Open source autonomous AI development environment for Windows.**

NEXUS AI is a desktop application that combines a local FastAPI runtime, an Electron + React interface, multi-provider model discovery, a guarded coding agent, slash commands, skills, MCP server management, and a persistent workflow engine. It is designed to work on real projects: inspect files, edit code, run commands with permission checks, record results, and keep an auditable history.

> **Windows target:** Windows 10 (1809+) and Windows 11, x64. The NSIS installer and a packaged-app smoke path are implemented, but a clean-machine Windows installation has not been executed in this environment.

> **Status:** active development, milestone `0.2.0`. The foundation, provider layer, agent loop, project tools, workflows, sub-agent orchestration, PTC batch execution, Game Studio 3D project generation, opt-in screenshot verification, diagnostics, and a bundled backend runtime are implemented. Browser automation, Windows Computer Use, GitHub API integration, marketplace discovery, and image understanding are **not implemented yet**. Windows installer execution and cloud-provider validation remain unverified in this environment; real Ollama discovery, streaming, and agent tool calls are verified. See [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) for the evidence-based matrix.

## Highlights

- **Local-first runtime** — FastAPI + SQLAlchemy + SQLite, data stored outside the installation directory.
- **Secure Electron shell** — context isolation, sandboxed renderer, no Node integration, restricted preload bridge, CSP, navigation blocking.
- **Code-split renderer** — routes and heavy Markdown/terminal dependencies load on demand; SQLite hot paths use composite indexes.
- **Real provider adapters** — Ollama, OpenAI-compatible servers (LM Studio, llama.cpp, LocalAI, OpenRouter, Groq, Together, DeepSeek, Qwen), and Google Gemini.
- **Live model discovery** — only models returned by a reachable endpoint are marked installed; no catalog-only claims.
- **Smart model router** — scores available models by task, capabilities, context, locality, and cost hints.
- **Guarded autonomous agent** — persisted runs, tool calls, command approvals, cancellation, iteration/time limits, and resumable approvals.
- **Architect and sub-agents** — the orchestrator reasons, designs, and debugs, then delegates self-contained work to specialist sub-agents with depth and count limits.
- **Programmatic Tool Calling** — one TypeScript script performs many guarded file and command actions in a single pass, avoiding slow token round trips.
- **Automatic context compaction** — summarizes older conversation when a session exceeds the model's context budget, keeps recent tool groups intact, and falls back to budget-aware trimming.
- **Project tools** — file tree, preview, edit with backups, regex search, Git status/diff/log, terminal WebSocket.
- **Slash commands** — 40+ built-in commands plus user-defined templates with `$ARGUMENTS` substitution.
- **Skills** — bundled `SKILL.md` skills plus local and project-scoped import.
- **MCP manager** — local stdio server configuration, connection testing, tool/resource/prompt discovery, agent tool execution, and game-engine presets.
- **Game Studio** — generates complete 3D projects for Godot, Unity, and Blender: a runnable Godot scene, a Unity Editor scene builder, and a Blender scene/asset exporter.
- **Screenshot verification** — opt-in desktop capture plus vision-model analysis, so the agent can check whether a task succeeded or an error is visible and then correct it.
- **Workflow engine** — persisted node graphs with agent, command, filesystem, condition, parallel, and approval nodes.
- **GitHub Intelligence (0.3.0)** — repository overview (branch, status, remotes, commits), worktree create/list/remove, issues and pull-request listing via the GitHub REST API, and deterministic PR code-review findings (secret patterns, large changes, missing tests).
- **Browser Automation (0.3.0)** — SSRF-guarded page fetch/inspection plus headless-Chromium runs (goto, click, fill, snapshot, assertions, screenshots) for autonomous web tests; Playwright is used when available and reported honestly when not.
- **Advanced Multi-Agent System (0.3.0)** — dependency-graph task execution across the 12 specialist agents plus the orchestrator: parallel independent tasks, blackboard result sharing between dependent tasks, failure policies, and an optional synthesizer agent that integrates all results.
- **Persistent Intelligence (0.4.0)** — multi-agent runs survive restarts (SQLite-backed tasks, checkpoints, pause/resume, bounded retries); resume skips completed work; workflows gain a capped loop node and interrupted-run recovery.
- **Agent Capability Registry (0.4.0)** — 13 declared capabilities computed live from agents, tools, skills, MCP servers, models and permissions; assignments that a model/agent cannot fulfill are rejected up front and availability updates immediately when the environment changes.
- **Windows Computer Use (0.4.0)** — permission-gated desktop automation: window listing, UI Automation element inspection, activation, app launch (allowlisted + confirmed), mouse/keyboard/text input, screenshots with verification, a persisted emergency stop, and full audit. Disabled by default.
- **Production browser runtime (0.4.0)** — playwright-core + Chromium packaged into `resources/browser` or provisioned per-machine with honest availability detection; each run uses an isolated browser context.
- **GitHub complete workflows (0.4.0)** — PR check-runs, local branch creation, and authorized writes (create issue/PR, comment) through single-use prepare/execute approvals with token-scope checks; write permission off by default.
- **Integrated Mission Monitor (0.4.0)** — one live view over multi-agent, workflow and agent missions: progress, current task, owner agent/model, retries, errors, checkpoints and recorded token usage, with pause/resume/cancel for multi-agent missions.
- **Real-time events** — WebSocket event bus for run status, tool activity, approvals, and workflow progress.

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│ Electron main process                                        │
│  • spawns FastAPI on 127.0.0.1:8765                         │
│  • restricted preload bridge, no renderer Node access       │
└───────────────┬─────────────────────────────┬───────────────┘
                │ HTTP/WS (loopback)           │ IPC (validated)
┌───────────────▼───────────────┐ ┌───────────▼───────────────┐
│ React + TypeScript renderer   │ │ FastAPI runtime           │
│ Dashboard · Chat · Files ·    │ │ Providers · Discovery ·   │
│ Agents · Workflows · Skills · │ │ Agent loop · Tools ·      │
│ Terminal · Settings           │ │ Commands · Workflows ·    │
│                               │ │ MCP · SQLite · Audit      │
└───────────────────────────────┘ └───────────┬───────────────┘
                                            │
                              ┌──────────────▼──────────────┐
                              │ NEXUS-AI-DATA               │
                              │ database · projects ·       │
                              │ sessions · memory · logs ·  │
                              │ skills · backups · exports  │
                              └─────────────────────────────┘
```

Full details: [PROJECT_ARCHITECTURE.md](PROJECT_ARCHITECTURE.md).

## Requirements

- Windows 10/11 for the packaged desktop app (development also works on Linux/macOS).
- Node.js `>= 20.19` (repo pins `22` in `.nvmrc`); PTC batch mode needs Node `22+` for its permission sandbox. In the packaged app a portable Node 22 runtime is bundled (`scripts/fetch-node-runtime.ps1` → `resources/node/`), so no system Node is required; in dev, set `NEXUS_NODE_PATH` to override.
- Python `3.11+` for development only; the Windows installer bundles its own backend runtime.
- Git.
- Optional: [Ollama](https://ollama.com) or an OpenAI-compatible local server for local models.

## Quickstart (development)

```bash
# 1. Install the API in editable mode with dev tools
python -m pip install -e "services/api[dev]"

# 2. Install JavaScript dependencies
npm install

# 3. Run API + Vite renderer (web mode)
npm run dev:web
# open http://127.0.0.1:5173

# Or run the Electron shell against the Vite dev server
npm run dev
```

The API defaults to `http://127.0.0.1:8765`. The renderer proxies `/api` and `/ws` to it during development.

### Data directory

Default: `%LOCALAPPDATA%\NEXUS-AI-DATA` on Windows, `~/.local/share/NEXUS-AI-DATA` on Linux. Override with `NEXUS_DATA_DIR`. Application data is never written to the installation directory.

### Local models

1. Start Ollama (`ollama serve`) or LM Studio's local server.
2. Open **Settings → Providers** and add/enable the provider.
3. Click **Discover models**.
4. Select a model in **AI Workspace** and send a prompt.

Only endpoints that respond are treated as installed. A model appearing in a public catalog is not considered available.

### 3D game generation

1. Select or create a project, then open **Game Studio**.
2. Choose **Godot 4**, **Unity**, or **Blender** and a template.
3. Click **Generate 3D project**. The generator writes a complete engine-native project into the active project folder.
4. Open the generated project in the engine and follow the listed next steps.
5. Add the matching engine MCP preset from the same page, install the engine-side plugin, then connect the server in **Settings → MCP** to let the agent inspect and modify the live editor.

Generated Godot and Blender output has been validated with real engine binaries; Unity output is generated but has not been compiled in this environment.

### Screenshot verification

1. Enable **Settings → Permissions → Screenshot verification**. It is off by default because screen contents are sensitive.
2. The agent can call `screenshot` to capture the desktop into the NEXUS data directory.
3. It then calls `analyze_screenshot` with a precise question; the image is sent to an available vision-capable model (local first when possible).
4. The agent uses the answer to decide whether the task succeeded or an error is visible, applies a fix, and captures again to confirm.

Capture uses PowerShell on Windows, `screencapture` on macOS, and `grim`/`gnome-screenshot`/`scrot`/ImageMagick on Linux. A graphical session is required. Analysis is only possible when a vision model is installed and discovered.

## Testing

```bash
npm run test:api      # backend tests (live-gated ones skip without endpoints; batch tests skip without Node 22+)
npm run test:ui       # 6 frontend tests
npm run test:e2e      # 9 Playwright tests (requires Chromium system libraries)
npm run typecheck
npm run build
```

Latest verified results and known gaps: [TEST_REPORT.md](TEST_REPORT.md).

## Windows packaging

The installer bundles the Electron shell, the built renderer, and a frozen PyInstaller
backend (`nexus-api.exe`). The target machine does **not** need Python installed.

```powershell
# from the repository root, on Windows
powershell -ExecutionPolicy Bypass -File scripts/build-windows.ps1
```

Supported targets: **Windows 10 (1809 or newer) and Windows 11, x64**. The installer is
unsigned by default, so Windows SmartScreen may show an "Unknown publisher" warning; configure
`CSC_LINK` and `CSC_KEY_PASSWORD` and remove `CSC_IDENTITY_AUTO_DISCOVERY` to enable code signing.

The NSIS installer is written to `apps/desktop/release/NEXUS-AI-Setup-0.2.0.exe`.
The build script installs backend dependencies into `services/api/.venv-build`, runs
PyInstaller against `services/api/nexus-api.spec`, then runs electron-builder.

GitHub Actions can produce the same artifact on a `windows-latest` runner:
`.github/workflows/windows-build.yml`. It runs Ruff, backend tests, frontend checks,
packages the backend, smoke-tests `nexus-api.exe`, builds the installer, and uploads it.

Runtime behavior in packaged mode:

- Electron allocates a free loopback port and starts `resources/backend/nexus-api.exe`.
- Startup waits for `/api/health`, retries three times, and records failures in
  `%APPDATA%\NEXUS AI\logs\backend.log` (rotated at 5 MB). The backend also writes
  to this file directly, so startup errors survive the windowed PyInstaller mode.
- A backend watchdog exits if the Electron parent process disappears, preventing orphans.
- User data lives in `%APPDATA%\NEXUS AI\data` and survives upgrades and uninstall.

**Not yet verified:** the NSIS installer has not been executed on a clean Windows machine in
this environment. The PyInstaller bundle was built and smoke-tested on Linux only. Follow
[docs/WINDOWS_VALIDATION.md](docs/WINDOWS_VALIDATION.md) to validate the installer on a VM.

## Security

- Renderer is sandboxed with context isolation; the preload exposes only window controls, directory selection, and external-URL opening.
- API binds to loopback. In packaged mode Electron sets a random HttpOnly `nexus_session` cookie and the API rejects unauthenticated `/api` requests.
- Provider API keys are encrypted with Fernet before storage and are never returned by the API.
- API responses send `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer`.
- File writes are constrained to the project root and blocked for `.git`, `.nexus`, `.env*`, key files, and credential files.
- Commands outside the safe list pause for explicit approval; destructive commands are always blocked.
- Browser automation and Computer Use are not wired into this build and therefore cannot access the desktop.

See [SECURITY.md](SECURITY.md).

## Project layout

```
apps/desktop/          Electron shell, React renderer, Tailwind UI
services/api/          FastAPI application, SQLAlchemy models, services, tests
skills/                Bundled SKILL.md skills
docs/                  Additional documentation
```

## Documentation

- [PROJECT_ARCHITECTURE.md](PROJECT_ARCHITECTURE.md)
- [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md)
- [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)
- [TASKS.md](TASKS.md)
- [API_DOCUMENTATION.md](API_DOCUMENTATION.md)
- [TEST_REPORT.md](TEST_REPORT.md)
- [SECURITY.md](SECURITY.md)
- [CONTRIBUTING.md](CONTRIBUTING.md)
- [CHANGELOG.md](CHANGELOG.md)
- [PROJECT_MEMORY.md](PROJECT_MEMORY.md)

## License

Apache-2.0. See [LICENSE](LICENSE).
