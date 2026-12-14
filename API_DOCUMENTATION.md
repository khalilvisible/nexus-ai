# NEXUS AI — API Documentation

Base URL: `http://127.0.0.1:8765`. Interactive OpenAPI docs: `/api/docs`.

## Authentication

In development the API accepts requests without a token. In packaged mode Electron generates a random token per launch and stores it in an HttpOnly `nexus_session` cookie; all `/api` requests except `/api/health` must include that cookie or an `Authorization: Bearer <token>` header. WebSocket connections accept the same cookie or a `token` query parameter.

## Error format

Errors use FastAPI's standard shape:

```json
{ "detail": "Human-readable error message" }
```

Common status codes: `400` invalid input or policy rejection, `401` missing session, `404` missing resource/model, `409` conflict or invalid state, `413` payload too large, `415` unsupported file type, `500` unexpected server error.

## System

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Runtime health and data directory |

`/api/health` is unauthenticated and returns `status`, `app`, `version`, and `data_dir`.
The Electron shell uses it to decide when the packaged backend is ready. The desktop
diagnostics tab also reports the backend origin, process id, data directory, and the tail of
`<userData>/logs/backend.log`.
| GET | `/api/system` | CPU, memory, disk, GPU, OS, and installed tool detection |
| GET | `/api/dashboard` | Aggregated dashboard data (projects, runs, models, activity, resources) |
| GET | `/api/settings` | Permissions, appearance, router, data directory, version |
| PUT | `/api/settings` | Merge a settings patch (`permissions`, `appearance`, `router`) |
| GET | `/api/audit?limit=100` | Recent audit events |
| GET | `/api/activity` | Recent activity feed |

## Projects

| Method | Path | Description |
|---|---|---|
| GET | `/api/projects` | List registered projects |
| POST | `/api/projects` | Register a project; requires an absolute path |
| GET | `/api/projects/{id}` | Project details |
| PATCH | `/api/projects/{id}` | Update name, description, or settings |
| DELETE | `/api/projects/{id}` | Remove the project record (files are not deleted) |
| GET | `/api/projects/{id}/files` | Recursive file tree (depth-limited, ignores `.git`, `node_modules`, `.nexus`) |
| GET | `/api/projects/{id}/files/read?path=...` | Read a UTF-8 file (2 MB preview limit) |
| PUT | `/api/projects/{id}/files/write` | Write a file with optional backup |
| POST | `/api/projects/{id}/files/mkdir` | Create a directory |
| DELETE | `/api/projects/{id}/files?confirm=true` | Delete a file or directory |
| POST | `/api/projects/{id}/files/search` | Regex content search |
| GET | `/api/projects/{id}/git` | Local Git status, diff summary, and recent log |

Example write:

```http
PUT /api/projects/{id}/files/write
Content-Type: application/json

{ "path": "src/app.ts", "content": "export const version = 1;", "create_backup": true }
```

## Sessions

| Method | Path | Description |
|---|---|---|
| GET | `/api/sessions?project_id=...&include_messages=false` | List sessions, optionally filtered by project; omit `include_messages` or set it to `true` for full messages |
| POST | `/api/sessions` | Create a session (`project_id`, `title`, `mode`, `model_id`) |
| GET | `/api/sessions/{id}` | Session with ordered messages |
| PATCH | `/api/sessions/{id}` | Update title, status, summary, or model |
| DELETE | `/api/sessions/{id}` | Delete a session and its messages |
| GET | `/api/sessions/{id}/context` | Context usage estimate, token budget, and compaction status |

The context endpoint returns `estimated_tokens`, `budget_tokens` (derived from the model's
`context_length` when known, capped by `NEXUS_CONTEXT_TOKEN_BUDGET`), and `over_budget`.
When `estimated_tokens` exceeds `budget_tokens`, the next agent run summarizes older
messages into `session.summary` before building its prompt. Manual `/compact` uses the same
service and keeps the last four messages.

## Providers and models

| Method | Path | Description |
|---|---|---|
| GET | `/api/providers/presets` | Built-in provider presets |
| GET | `/api/providers` | Configured providers (keys never returned) |
| POST | `/api/providers` | Add a provider (`kind`: `ollama`, `openai_compatible`, `gemini`) |
| PATCH | `/api/providers/{id}` | Update provider configuration |
| DELETE | `/api/providers/{id}` | Remove a provider and its models |
| POST | `/api/providers/{id}/test` | Test connectivity |
| POST | `/api/providers/discover` | Discover models from all enabled providers |
| POST | `/api/providers/{id}/discover` | Discover models from one provider |
| GET | `/api/providers/models/registry` | Model registry with availability and capabilities |
| POST | `/api/providers/route` | Score models for a task and return a recommendation |
| POST | `/api/providers/{id}/pull` | Pull an Ollama model |

Provider creation example:

Discovery only marks models available when the provider responds successfully. A remote provider without an API key returns `ok: false` with an `error` such as `Missing API key: ...`; its models stay unavailable and cannot be selected by `/api/providers/route`.

```json
{
  "name": "Local Ollama",
  "kind": "ollama",
  "base_url": "http://127.0.0.1:11434",
  "is_local": true,
  "enabled": true
}
```

## Chat streaming

`POST /api/chat/stream` returns `application/x-ndjson`.

```json
{
  "session_id": "optional-existing-session",
  "project_id": "optional-project-id",
  "model_id": "optional-model-id",
  "temperature": 0.2,
  "max_tokens": 2048,
  "messages": [{ "role": "user", "content": "Explain this project" }]
}
```

Events:

```json
{"type":"delta","content":"partial text"}
{"type":"done","session_id":"...","content":"full text","usage":{}}
{"type":"error","message":"Provider request failed"}
```

If `session_id` is omitted, a session is created from the last user message. The assistant response is persisted when the stream completes.

## Agents and runs

| Method | Path | Description |
|---|---|---|
| GET | `/api/agents` | Agent roster (seeds built-ins on first call) |
| PATCH | `/api/agents/{id}` | Update agent configuration |
| POST | `/api/agents/runs` | Start an agent run (202) |
| GET | `/api/agents/runs?limit=50&include_events=false` | Recent runs; omit `include_events` or set it to `true` for full events |
| GET | `/api/agents/runs/{id}` | Run detail with events |
| GET | `/api/agents/runs/{id}/events` | Structured run events |
| GET | `/api/agents/runs/{id}/tree` | Run tree with nested sub-agent runs |
| POST | `/api/agents/runs/{id}/cancel` | Request cancellation |
| GET | `/api/agents/approvals` | Pending command approvals |
| POST | `/api/agents/approvals/{id}/decision` | Approve or deny and resume |

Built-in agent tools include `list_directory`, `read_file`, `search_files`, `write_file`,
`run_command`, `delegate_task`, `run_batch`, `screenshot`, and `analyze_screenshot`.
Screenshot tools require `permissions.allow_screenshots`; captured images stay in
`<data_dir>/screenshots` and only files in that directory can be analyzed. `delegate_task` starts a specialist child run
and returns its final message; `run_batch` executes one TypeScript script through a guarded
`nexus` bridge. Both are bounded by `NEXUS_MAX_AGENT_DEPTH`, `NEXUS_MAX_SUB_AGENTS`, and
`NEXUS_SUB_AGENT_TIMEOUT`.

Run creation:

```json
{
  "project_id": "project-id",
  "agent_id": "coding",
  "goal": "Add a health endpoint and test it",
  "model_id": "optional-model-id"
}
```

Run statuses: `queued`, `running`, `waiting_approval`, `completed`, `failed`, `cancelled`.

## Slash commands

| Method | Path | Description |
|---|---|---|
| GET | `/api/commands` | Built-in and custom command metadata |
| POST | `/api/commands/execute` | Execute a command |
| POST | `/api/commands/custom` | Create a custom command template |
| DELETE | `/api/commands/custom/{name}` | Delete a custom command |

Execution request:

```json
{ "command": "/init", "args": "", "project_id": "project-id", "session_id": null }
```

Response:

```json
{ "message": "Created `.nexus/NEXUS.md`", "open": "files" }
```

Agent-mode commands return `agent_prompt` and `agent_mode`; the client starts an agent run with the prompt.

## Skills

| Method | Path | Description |
|---|---|---|
| GET | `/api/skills?project_id=...` | List bundled, global, and project skills |
| POST | `/api/skills/{id}/enable?enabled=true` | Enable or disable a skill |
| POST | `/api/skills/import` | Import a local skill directory or `SKILL.md` |

## Memory

| Method | Path | Description |
|---|---|---|
| GET | `/api/memory?project_id=...&scope=...&query=...` | List memory entries with optional filters |
| POST | `/api/memory` | Create a memory entry |
| PATCH | `/api/memory/{id}` | Update key, content, or metadata |
| DELETE | `/api/memory/{id}` | Delete a memory entry |

Create example:

```json
{
  "project_id": "project-id",
  "scope": "project",
  "key": "architecture-decision",
  "content": "Use SQLite for local persistence",
  "metadata": { "source": "user" }
}
```

## MCP

| Method | Path | Description |
|---|---|---|
| GET | `/api/mcp` | Configured servers and last status |
| POST | `/api/mcp` | Add a local stdio server |
| DELETE | `/api/mcp/{id}` | Remove a server |
| POST | `/api/mcp/{id}/connect` | Connect and discover tools/resources/prompts |
| GET | `/api/mcp/presets` | Built-in MCP server presets (Unity, Blender, Godot) |

Server configuration:

```json
{
  "name": "filesystem",
  "command": "npx",
  "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:\\projects"],
  "env": {},
  "enabled": true,
  "permissions": ["filesystem.read"]
}
```

Only `env` key names are returned; values are never serialized.

Connected MCP tools are exposed to the agent as `mcp:<server_id>:<tool>` and are executed
through the same MCP session.

## Game Studio

| Method | Path | Description |
|---|---|---|
| GET | `/api/games/engines` | Engines, templates, requirements, and matching MCP presets |
| POST | `/api/games/scaffold` | Generate a complete Godot, Unity, or Blender project into an existing project |

Scaffold request:

```json
{
  "project_id": "<project-id>",
  "engine": "godot",
  "template": "orb_runner_3d",
  "name": "My Game",
  "overwrite": false
}
```

The response lists the written files, a run command, validation checks, and next steps.
Existing generated files are not overwritten unless `overwrite` is `true`; conflicts return
HTTP 409.

## Workflows

| Method | Path | Description |
|---|---|---|
| GET | `/api/workflows/templates` | Starter workflow definitions |
| GET | `/api/workflows` | List saved workflows |
| POST | `/api/workflows` | Create a workflow |
| PATCH | `/api/workflows/{id}` | Update name, description, definition, or enabled state |
| DELETE | `/api/workflows/{id}` | Delete a workflow |
| POST | `/api/workflows/{id}/run` | Start a run (202) |
| GET | `/api/workflows/runs` | Recent runs |
| GET | `/api/workflows/runs/{id}` | Run detail with node states |
| POST | `/api/workflows/runs/{id}/cancel` | Cancel a run |
| POST | `/api/workflows/runs/{id}/approve` | Approve a paused human-approval node |

Workflow definition:

```json
{
  "name": "Inspect and test",
  "description": "Inspect the project then run tests",
  "definition": {
    "nodes": [
      { "id": "start", "type": "start" },
      { "id": "inspect", "type": "agent", "config": { "agent_id": "coding", "prompt": "Inspect this project." } },
      { "id": "test", "type": "command", "config": { "command": "npm test" } },
      { "id": "end", "type": "end" }
    ],
    "edges": [
      { "from": "start", "to": "inspect" },
      { "from": "inspect", "to": "test" },
      { "from": "test", "to": "end" }
    ]
  }
}
```

## WebSockets

- `/ws/events` — JSON run/workflow events. Sends `{"type":"ping"}` when idle.
- `/ws/terminal` — terminal input/output frames for a project shell.

Both require the same session token as the REST API in packaged mode.
