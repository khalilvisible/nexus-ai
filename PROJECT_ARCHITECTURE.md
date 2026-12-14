# NEXUS AI — Project Architecture

## 1. Overview

NEXUS AI is a split-process desktop application:

1. **Electron main process** (`apps/desktop/electron/main.cjs`) owns window lifecycle, spawns the local API, sets the session cookie, and exposes a minimal IPC surface.
2. **React renderer** (`apps/desktop/src`) is a sandboxed TypeScript application. It talks to the API over HTTP/WebSocket on loopback and never receives Node.js or filesystem access.
3. **FastAPI runtime** (`services/api/app`) owns all state, provider connections, tool execution, agent orchestration, workflow execution, and persistence.
4. **SQLite database** under the user data directory stores projects, sessions, messages, providers, model records, agents, runs, events, approvals, workflows, memory, settings, and audit events.

The renderer and runtime are independently replaceable: the API is a normal FastAPI service and can be used by other clients on the same machine.

## 2. Process and trust boundaries

```
Renderer (sandboxed, no Node)
   │  fetch / WebSocket to 127.0.0.1:8765
   ▼
FastAPI (loopback, optional token)
   │  direct function calls
   ▼
Services (providers, agent, tools, workflows, skills, MCP)
   │  filesystem / subprocess / network
   ▼
Project directory + NEXUS-AI-DATA
```

- Electron `webPreferences`: `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, `webSecurity: true`.
- Preload exposes only `windowControls`, `selectDirectory`, `openExternal`, and `appInfo`.
- IPC handlers verify `event.sender` is the main window.
- Navigation and new windows are blocked except for `http(s)` external links.
- CSP is injected in packaged mode: `default-src 'self'`, restricted `connect-src`, no `object-src`, no `base-uri`.
- The API binds to `127.0.0.1`. In packaged mode a random per-launch token is stored in an HttpOnly cookie; the middleware rejects `/api` requests without it (health check exempt).

## 3. Backend modules

### 3.1 `config.py` and `database.py`

- `Settings` uses `pydantic-settings` with `NEXUS_` environment prefix.
- Data directory resolution: `NEXUS_DATA_DIR` → `%LOCALAPPDATA%\NEXUS-AI-DATA` → `~/.local/share/NEXUS-AI-DATA`.
- SQLite uses WAL and foreign keys. `SessionLocal` is created once at import.
- `init_db()` creates tables on startup; `seed_agents()` and `ensure_provider_presets()` populate defaults.

### 3.2 Provider layer (`services/providers/`)

`ProviderAdapter` defines `list_models`, `chat`, `stream_chat`, `test_connection`, and capability helpers. Implementations:

| Adapter | Use |
|---|---|
| `OllamaAdapter` | `/api/tags`, `/api/chat`, streaming, model metadata |
| `OpenAICompatibleAdapter` | LM Studio, llama.cpp, LocalAI, OpenRouter, Groq, Together, DeepSeek, Qwen |
| `GeminiAdapter` | Google Generative Language API |

Credentials are encrypted with `Fernet` (`services/credentials.py`) and stored in the provider row; plaintext keys are never serialized.

### 3.3 Discovery and routing (`services/discovery.py`)

- `discover_models()` queries each enabled provider, upserts `ModelRecord` rows, marks unavailable models, and returns per-provider diagnostics.
- `resolve_model()` requires an available model joined to an enabled provider.
- `route_model()` scores available models on task signals, tool/vision/reasoning capability, context length, locality, and cost metadata. It never selects an unavailable model.

### 3.4 Agent loop (`services/agent_executor.py`)

`AgentManager.start(run_id)` creates an asyncio task. `_run_loop`:

1. Loads the agent definition, model, project path, permissions, and tool schemas.
2. Builds a system prompt with operating rules, workspace summary, and project memory.
3. Calls the provider with tools.
4. Executes returned tool calls through `ToolExecutor`.
5. Persists assistant/tool messages and emits run events.
6. Stops when the model returns no tool calls, or when limits are reached.
7. If a command needs approval, the run enters `waiting_approval` and stores the pending call. Approval restarts the loop and executes the stored call.

Limits: `max_agent_iterations`, `max_agent_seconds`, `max_command_seconds`, `max_concurrent_agents`. Runs are persisted and can be inspected via REST.

### 3.5 Tools and permissions

`ToolExecutor` supports `list_directory`, `read_file`, `search_files`, `write_file`, and `run_command`.

- `PathGuard` resolves every path against the project root and rejects escapes, protected names (`.git`, `.nexus`, `.env*`, key/credential files), and root overwrites.
- Writes create timestamped backups under `.nexus/backups/`.
- `classify_command()` blocks destructive commands outright, requires approval for shell operators outside `full` mode, and uses a safe-list for read-only/build/test commands.
- Secrets such as `.env` cannot be read by agent tools.

### 3.5.1 Sub-agent orchestration

The orchestrator can call `delegate_task` to start a specialist `AgentRun` and wait for its
result. Child runs store `parent_run_id` and `depth` in `AgentRun.context`, share the parent's
session and project, and run through the normal agent loop with their own limits. Delegation is
bounded by `max_agent_depth` and `max_sub_agents`, refuses self-delegation, and surfaces
`subagent_started`, `subagent_waiting`, and `subagent_completed` events. The parent integrates
the child's final assistant message as the tool result.

### 3.5.2 Programmatic Tool Calling (PTC)

`run_batch` executes one TypeScript script instead of many model round trips. The script runs in
Node with `--permission` and only the generated script path readable, so direct `fs` and
`child_process` access is denied. It calls a global `nexus` object (`readFile`, `writeFile`,
`listDirectory`, `searchFiles`, `runCommand`, `log`) that is bridged over stdio to Python. Every
call goes through `PathGuard` and `classify_command`; commands that need approval are rejected
inside batch scripts and must be run with `run_command`.
The Node permission model is defense in depth, not a replacement for OS-level sandboxing; PTC
requires Node 22+ for the `--permission` flag.

### 3.6 Sessions, memory, commands

- Sessions store ordered messages, summary, mode, status, and selected model.
- Slash commands are registered in `routers/commands.py`; custom commands are stored as an `AppSetting` and rendered with `$ARGUMENTS` / positional substitution.
- Project memory lives in `memory_entries` and is exposed through `/api/memory` with scoped listing and search; global preferences live in `app_settings`.
- `/compact` summarizes older messages with the selected model; `/checkpoint` records a durable note; `/init` writes `.nexus/NEXUS.md` with a backup on `--force`.

### 3.7 Workflows

`WorkflowManager` executes a persisted graph. Node types: `start`, `end`, `agent`, `command`, `filesystem`, `condition`, `parallel`, `approval`. State and context are stored on `WorkflowRun`; approval pauses execution and resumes from the stored node. Node and time limits prevent runaway graphs.

### 3.8 Events and terminal

- `services/events.py` implements an in-process publish/subscribe bus.
- `/ws/events` streams run and workflow events to the renderer.
- `/ws/terminal` spawns a shell in the project directory using `ptyprocess` on POSIX and a subprocess bridge on Windows, streaming output and exit codes.

### 3.9 Skills and MCP

- Skills are discovered from the repository `skills/` directory, the user skills directory, and `<project>/.nexus/skills`.
- `SKILL.md` supports YAML frontmatter (`name`, `description`, `category`, `version`, `permissions`).
- MCP servers are stored as configuration; `MCPManager` connects to local stdio servers, lists tools/resources/prompts, and reports errors. Remote MCP transport is not implemented.

### 3.10 Packaged runtime and startup

Development mode spawns the system Python with `uvicorn`. Packaged mode starts
`resources/backend/nexus-api.exe`, a PyInstaller onedir build produced from
`services/api/nexus-api.spec`. The spec includes the `app` package, Uvicorn modules, MCP data
files, and `batch_runtime.mjs`; the backend entry point runs Uvicorn directly and starts a
watchdog thread that exits when the Electron parent PID disappears.

`apps/desktop/electron/main.cjs` allocates a free loopback port, retries startup three times,
health-checks `/api/health`, captures stdout/stderr into `<userData>/logs/backend.log`, and
kills the backend on quit. The renderer is served by FastAPI from
`resources/renderer` in packaged mode. Electron Builder copies the PyInstaller output into
`resources/backend` and the Vite build into `resources/renderer`; NSIS installs per-user with
desktop and Start Menu shortcuts and does not delete user data on uninstall.

## 4. Data model

Core tables: `projects`, `sessions`, `messages`, `providers`, `models`, `agents`, `agent_runs`, `run_events`, `approvals`, `memory_entries`, `workflows`, `workflow_runs`, `audit_events`, `app_settings`.

All tables use string IDs, UTC timestamps, and JSON columns for flexible metadata. Foreign keys cascade where child records have no meaning without their parent (sessions → messages/runs; providers → models; projects → sessions).

## 5. Frontend structure

```
src/
  main.tsx                 Router + AppProvider bootstrap
  App.tsx                  Route table inside AppShell
  context/AppContext.tsx   Projects, models, agents, settings, events, toasts
  components/              Shell, sidebar, command palette, markdown, status
  pages/                   Dashboard, Chat, Projects, Files, Agents,
                           Workflows, Skills, Terminal, Settings
  lib/                     Typed API client, types, utilities
```

- React Router v7 routes: `/`, `/chat`, `/projects`, `/files`, `/agents`, `/workflows`, `/skills`, `/terminal`, `/settings`.
- Tailwind CSS with CSS variables for dark/light themes and accent colors.
- Streaming chat uses `fetch` + `ReadableStream`; agent runs poll every 1.5 s; workflows poll every 3 s.
- The command palette and slash autocomplete share the command registry.

## 6. Extension points

- **Provider adapter:** implement `ProviderAdapter` and register the kind in `services/providers/__init__.py`.
- **Tool:** add a JSON schema to `TOOL_SCHEMAS` and a branch in `ToolExecutor.execute`.
- **Workflow node:** add a branch in `WorkflowManager._run_graph` and expose it in the editor.
- **Skill:** add a directory with `SKILL.md`; it is discovered automatically.
- **Slash command:** add a `CommandOut` entry and handler, or create a custom command through the API.

## 7. Known architectural limitations

- No Windows Credential Manager integration yet; Fernet-encrypted keys live in SQLite.
- No bundled Python runtime in the installer.
- Browser automation and Windows UI Automation are not implemented.
- GitHub integration is limited to local Git inspection; the GitHub REST API is not connected.
- Marketplace discovery is not connected; local skill import works.
- Image understanding is not wired into chat uploads, even though vision capability is detected.
- Multi-agent work is roster-based delegation; a dependency-aware task graph with worktree isolation is not implemented.
- Scheduled/event-triggered workflows are not implemented.
