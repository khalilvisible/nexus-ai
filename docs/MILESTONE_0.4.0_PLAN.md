# NEXUS AI 0.4.0 — Persistent Intelligence & Computer Use: audit and plan

Baseline: 0.3.0 at commit `0f5c7ba`. **Status: Phases A–H implemented and verified locally
(2026-12-14); see TEST_REPORT.md “Milestone 0.4.0”.** The 0.2.0 external release gates (real GitHub Actions run,
clean-Windows-VM install) remain separately documented and open — nothing in this milestone claims
them. Cloud live validation also remains blocked without credentials.

## Audit findings (2026-12-14, before any modification)

| Area | Current state | Gap for 0.4.0 |
|---|---|---|
| Multi-agent runs | `MultiAgentOrchestrator` keeps run state in an in-memory dict (`self.runs`); tasks are plain dicts | Lost on restart; no pause/resume/retry/checkpoints (Phase A) |
| Agent runs | `AgentRun` rows are persisted; `AgentManager` resumes approval waits | Runs stuck in `running` after a crash are never reconciled |
| Workflows | `WorkflowRun.node_states`/`context` are persisted after every node; approval resume via `_resume_node` exists | Resume always walks from the start node (completed nodes would re-run); no loop node; `running` runs are orphaned after restart (Phase F) |
| Agent definitions | 13 agents (orchestrator + 12 specialists) with tools/skills/permissions in DB; `seed_agents` merges new tools on boot | No capability model: nothing checks whether an agent/model/tool/skill combination can actually satisfy a task (Phase B) |
| Browser | `browser.py` + `browser_runner.mjs`; `playwright-core` resolved from the desktop workspace in dev | Packaged app has no `playwright-core` and no Chromium provisioning; capability endpoint cannot distinguish packaged layouts (Phase D) |
| Computer use | `allow_computer_use` permission exists (default off); screenshots service exists (Windows PowerShell capture) | No window/UIA/keyboard/mouse/launch actions, no allowlist, no emergency stop (Phase C) |
| GitHub | Read-only: overview, worktrees, issues/PRs, deterministic review | No writes, no checks inspection, no operation authorization or token-scope validation (Phase E) |
| Monitoring | Intelligence page polls one multi-agent run at a time | No aggregate mission view across multi-agent + workflow + agent runs (Phase G) |
| Migrations | Alembic, single revision `43fe787b9769`; `init_db` upgrades legacy DBs in place, idempotent test exists | New tables need a new revision; `Base.metadata` must match |

## Phase A — Persistent multi-agent engine (implemented first)

- New tables `multi_agent_runs` / `multi_agent_tasks` (Alembic revision chained on `43fe787b9769`):
  graph, dependencies, assignments, per-task status/result/error, attempts/max_attempts,
  idempotency key (`<run_id>:<task_id>`), checkpoint JSON (incl. `agent_run_id`), blackboard,
  synthesis, levels, timestamps.
- The orchestrator becomes DB-backed (in-memory asyncio tasks remain the execution vehicle; SQLite
  is the source of truth). Every transition commits immediately.
- Completed tasks are never re-run on resume (idempotency). Interrupted agent tasks resume by
  harvesting their **existing** `AgentRun` via the checkpoint instead of starting a new one.
  Command/agent tasks that were interrupted mid-side-effect are marked `interrupted` and require an
  explicit retry (bounded by `max_attempts`, `force` override audited server-side by attempt limits).
- Lifecycle: create → run → pause (stops scheduling; in-flight agent run continues and is harvested
  on resume) → resume from last valid state → cancel; startup `recover_interrupted()` reconciles
  orphaned `running` runs to `interrupted` without auto-repeating side effects.
- API: existing endpoints keep their response shape; added `POST /runs/{id}/pause|resume`,
  `POST /runs/{id}/tasks/{task_id}/retry`, `GET /runs`.

## Phase B — Agent capability registry

- `services/capabilities.py`: explicit capability catalogue (id, description, owning agents
  computed from agent tools/skills, compatible model traits such as `tools`/`vision`, required
  tools/skills/MCP servers, required permissions, version, limitations). Availability is computed
  live from the DB (available models, `TOOL_SCHEMAS`, skill scan, MCP manager, permissions), so
  model/tool/skill/MCP changes are reflected immediately with machine-readable missing-reasons.
- Multi-agent start validates declared `requires_capabilities` per task: assignment to an agent
  that lacks a required capability (or whose capability is currently unavailable) is rejected
  before execution. API: `GET /api/capabilities`, `GET /api/capabilities/agents/{id}`, `POST /api/capabilities/assign-check`.

## Phase C — Windows Computer Use

- New `services/computer_use.py`, disabled unless `allow_computer_use` permission is on.
- Emergency stop: persisted `computer_use_emergency_stop` setting checked before every action;
  engaging it also cancels via the API endpoint. App allowlist persisted in settings gates launches.
- Actions (Windows-native, subprocess PowerShell / UI Automation / user32 via ctypes):
  window listing, UIA element inspection (name/control-type/automation-id/rect — not coordinate
  guessing), window activation, app launch (allowlisted), keyboard (SendKeys), mouse click/move,
  hotkeys, screen capture (reuse `screenshots.capture_screen`), post-action verification capture.
- Every action is audited (`computer_use.*`), time-boxed, and returns structured results.
  OCR is limited to UIA text (element names); a dedicated OCR engine is out of scope and noted as a limitation.
- Agent tool `computer_use` (orchestrator/frontend/testing agents), same gates.

## Phase D — Production browser runtime

- Capability detection resolves, in order: env overrides, dev workspace, packaged
  `resources/browser/` (playwright-core), and provisioned data-dir runtime; Chromium executable
  via env, Playwright registry cache scan, or provisioned dir. `/api/browser/capabilities` reports
  `node`, `playwright_core` (with resolved path), `chromium` (path or null), and honest `available`.
- Packaging: `scripts/build-backend.ps1` stages `playwright-core` from the workspace into
  `services/api/browser-runtime/` (gitignored); electron-builder copies it to `resources/browser/`.
  `scripts/provision-browser-runtime.ps1` downloads the matching Chromium headless build into the
  data dir. The runner receives resolved paths from Python (same payload mechanism as today).
- Isolation: one incognito context per run (cookies never persist across runs); screenshots stay
  under `<data_dir>/browser-shots/<run_id>/`; each run writes a `browser.run` audit event.
- Tests simulate packaged layouts with temp dirs; a full packaged-build browser run remains part of
  the 0.4.0 release-gate revalidation (honestly noted if not executed).

## Phase E — GitHub complete workflows

- Writes (create issue, create PR, comment) use a two-step authorization: `prepare` returns a
  single-use, expiring operation token with a preview; `execute` verifies the token, validates
  token scopes (`X-OAuth-Scopes` from `GET /user`; `repo`/`public_repo` required for writes), then
  performs the call. Tokens never leave the backend process.
- Read extensions: PR check-runs summary (`GET …/pulls/{n}/checks`), local branch create/list.
- Agent tool `github_write` is gated by a new `allow_github_writes` permission (default off) and
  still goes through prepare/execute semantics server-side (prepare-only from the agent, execute
  requires the direct API authorization step) — documented in SECURITY.md.
- Live GitHub tests remain gated on `NEXUS_LIVE_GITHUB=1` + a real token (blocked here without one);
  transports are fake-tested offline.

## Phase F — Intelligent workflow engine (persistence completion)

- True resume: traversal skips nodes already `completed` in `node_states` (following stored
  condition branches and parallel edges) and re-executes only the interruption point onward.
- Startup recovery `recover_interrupted()` marks orphaned `running` workflow runs `interrupted`;
  `POST /workflows/runs/{id}/resume` continues them. Existing approval resume is unchanged.
- New `loop` node type: repeats its single outgoing branch up to `config.times` (cap 20) with a
  fresh visited set per iteration; results collected under the loop node id. Body nodes are the
  existing branch-capable types (agent/command/filesystem).

## Phase G — Integrated monitoring

- `GET /api/monitor/missions`: aggregate of multi-agent runs (DB), workflow runs, and agent runs
  with real progress (completed/total tasks), current task, owning agent, model id, token usage
  from `AgentRun.metrics` (cost shown only when recorded — never fabricated), retries/attempts,
  errors, and checkpoint presence.
- Intelligence page gains a Mission Monitor section polling that endpoint, with pause/resume/cancel
  wired to the real multi-agent endpoints.

## Verification strategy (Phase H)

Per phase: targeted unit/integration tests, then the full backend suite + ruff; frontend
typecheck/unit/build/e2e at the end. Restart-recovery is tested by constructing a second
orchestrator instance over the same DB (simulated restart) — no process kill theatre. Live gated
tests: `NEXUS_LIVE_BROWSER`, `NEXUS_LIVE_COMPUTER_USE`, `NEXUS_LIVE_GITHUB` — marked blocked/skipped
when their prerequisites are unavailable, executed for real when they are (this machine is Windows
with a desktop session and Chromium available; GitHub token is not).
