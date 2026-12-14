# NEXUS AI — Test Report

## Engineering pass addendum — 2026-12-14 (end-to-end re-verification)

Method: baseline re-measured (218 passed / 73.8% coverage), coverage-guided
live probes on fresh DBs (every slash command on an empty registry,
providers CRUD incl. key-leak and cascade checks, skills/computer-use route
matching, malformed GitHub-token setting, session-delete orphan check,
real `/screenshot` capture). Three real bugs reproduced, fixed, and covered
by +3 regression tests: Anthropic provider kind rejected by schema/UI
(422 on create despite native adapter + preset), `/discover <id>` ignoring
its argument (silent full discovery), `/context|/history|/compact <id>`
ignoring the session-id argument.

| Check | Result |
|---|---|
| Backend `pytest` | ✅ **221 passed, 8 skipped** (live gates), 0 failed (229 collected) |
| Backend `ruff check app tests` | ✅ clean |
| Frontend `tsc --noEmit` | ✅ |
| Frontend unit tests | ✅ **13 Vitest + 5 node:test passed** |
| Frontend production build | ✅ |
| Playwright e2e | ✅ **9 passed, run twice** |
| Coverage (low spots unchanged, no regressions) | `events` router 37.5%, `mcp_manager` 40.2%, `gemini` 42.7%, `computer_use` 46.7%, `auth` 50.0% |

Probes confirmed (no change needed): providers CRUD honest 409/422/404 and
no credential material in responses; session delete cascades messages
(0 orphans); malformed `github_token` setting → `token_configured: false`;
Hub slash commands answer honestly with no providers/models; skills toggle
and computer-use frontend calls match backend routes (earlier probe 405s
here were wrong probe methods, verified against both codebases).

## Senior QA pass addendum — 2026-12-14

Method: full inventory, coverage-guided probing (72.7% baseline), live
TestClient probes on fresh DBs (auth matrix, traversal/limits fuzzing,
malformed stored settings, permission classifier, PathGuard, Gemini
payload capture), `alembic check` drift detection, Playwright e2e.
Every bug below was reproduced before fixing; fixes ship with regression
tests in `tests/test_qa_regressions.py` (+33) and `test_migrations.py`.

| Check | Result |
|---|---|
| Backend `pytest` | ✅ **218 passed, 8 skipped** (live-provider gates), 0 failed |
| Backend coverage (`pytest --cov=app`) | ✅ **73.8%** of 7,622 statements |
| Backend `ruff check app tests migrations` | ✅ clean |
| Alembic `check` on fresh DB | ✅ no drift (after new index migration) |
| Frontend `tsc --noEmit` | ✅ |
| Frontend unit tests | ✅ **13 Vitest + 5 node:test passed** |
| Frontend production build | ✅ |
| Playwright e2e | ✅ **9 passed** (run twice; previously flaky vs backend startup) |
| Endpoint probe (39 parameterless GETs, fresh DB) | ✅ 0 server errors |

Bugs found & fixed (details in CHANGELOG): safe-mode git write-flag
approval bypass; Windows `.env.`/`.env `/ADS protected-path bypass;
Gemini tool-call serialization loss; auth cookie/Bearer precedence and
scheme casing; custom-command `$10`/casing/`/budget`/`/init` goal bugs;
malformed MCP/custom settings 500s; missing `usage_ledger` indexes
(migration `e6f7a8b9c0d1`); `GET /api` SPA fallthrough; e2e startup race.
Optimizations: file tree/read off the event loop; Fernet instance cached
with key-rotation invalidation.

## 0.4.0 Universal Model Hub addendum — 2026-12-14

| Check | Result |
|---|---|
| Backend `ruff check app tests migrations` | ✅ All checks passed |
| Backend `pytest` | ✅ **182 passed, 8 skipped, 0 failed** (+29 hub tests in `tests/test_model_hub.py`, incl. agent-loop-on-gateway ledger tests and the 0.4.1 Phase-4 fallback/billing + Gmail state-machine tests) |
| Frontend `tsc --noEmit` | ✅ |
| Frontend unit tests (Vitest) | ✅ **13 passed** |
| Frontend production build | ✅ (Model Hub page is a separate lazy chunk; pre-existing vendor-chunk warning unchanged) |

The 19 hub tests cover: pricing honesty (missing prices are never classified free); router privacy/vision/free-only filters, benchmark-evidence ranking and pre-transmission budget refusal; error classification incl. `Retry-After`; circuit-breaker open/recover; stream fallback only before the first chunk; gateway ledger entries, refusal to duplicate an ambiguous possibly-billed paid request (`failed_possible_billing`), and safe local→cloud fallback; council synthesis preserving disagreements plus budget refusal; benchmark result persistence; capability-filtered tool conversion; local-engine probing against a loopback HTTP server; the native Anthropic adapter against a fake Anthropic HTTP server; and the `/api/hub/*` endpoints.

Hub verification uses fake adapters and loopback HTTP servers only — no real provider credentials exist in this environment, so live cloud validation remains pending. See `docs/MILESTONE_0.4.0_HUB.md` for the implemented-vs-deferred inventory.

## 0.4.0 audit-remediation addendum — 2026-12-14

Build: `0.4.0` (+ unreleased audit fixes). Environment: Windows 11, Python 3.14.6
throwaway venv built from `services/api/requirements.lock`, Node 24.22.1.

| Check | Result |
|---|---|
| Backend `ruff check app tests migrations` | ✅ All checks passed |
| Backend `pytest` | ✅ **153 passed, 8 skipped, 0 failed** (skips = live Ollama/cloud/GitHub/ComputerUse gates; includes the optimisation pass and the agent-intelligence tests: verification gate, repeat-failure breaker, memory ranking, stack/git detection) |
| Frontend `tsc --noEmit` (typecheck) | ✅ |
| Frontend unit/component tests (Vitest) | ✅ **13 passed** (6 lib + 5 component + 2 hook tests; the `usePolling` test fails against the pre-fix hook) |
| Frontend production build (`vite build`) | ✅ (pre-existing >500 kB vendor-chunk warning) |
| `npm audit --omit=dev` / `pip-audit -r requirements.lock` | ✅ 0 known vulnerabilities |
| CI workflow YAML syntax | ✅ parses (both `.github/workflows/*.yml`) |

Audit findings fixed and covered by the new tests above:

- **Workflow command nodes** (`workflow_engine.py`): a non-zero exit now fails the
  node and the run instead of reporting `completed`;
  `test_workflow_failing_command_node_fails_the_run` covers it. This also fixed
  the previously failing `test_workflow_loop_node_repeats_body` (now uses
  `sys.executable` instead of a bare `python` from PATH). Workflow commands no
  longer inherit `NEXUS_API_TOKEN`.
- **Database migrations** (`database.py`): a failed migration is logged at ERROR,
  additively repaired, and the live schema (tables **and** columns) is verified
  against the models; startup aborts loudly if incomplete instead of silently
  running on drifted tables. Pre-Alembic DBs are stamped at head only when the
  repaired schema is complete. Covered by 3 tests in `test_migrations.py`.
- Documentation reconciled with 0.4.0 (`README.md`, `IMPLEMENTATION_STATUS.md`,
  `SECURITY.md`, `CHANGELOG.md`, backend package version).

Not re-executed in this addendum (unchanged from the 0.2.0 report below):
Playwright E2E (9 tests), packaged-installer smoke, live Ollama/cloud/GitHub.
Still outstanding: a GitHub Actions run (no git remote configured), code
signing, and a clean-machine Windows install of the 0.4.0 installer.

---

## Archive — 0.2.0 validation report (2026-12-13/14)

Date: 2026-12-13 (Windows final validation: 2026-12-14, see `docs/RELEASE_VALIDATION_0.2.0.md`)
Build: `0.2.0`

## Environment

| Item | Value |
|---|---|
| OS | Debian GNU/Linux 12 (bookworm), headless |
| Python | 3.11.2 (system); 3.11.18 (PyInstaller build venv) |
| Node.js / npm | 22.23.1 / 10.9.8 |
| CPU / RAM | 2 vCPU / 4.1 GB |
| Ollama | 0.40.22 at `127.0.0.1:11434`, model `qwen2.5:0.5b` |
| Cloud provider credentials | Not available |
| Windows | Not available in this environment |

## Commands and results

### Backend static analysis

```bash
cd services/api && python3 -m ruff check app tests backend_entry.py
```

Result: **All checks passed.**

### Backend tests (offline)

```bash
cd services/api && python3 -m pytest
```

Result: **88 passed, 0 failed, 3 skipped**. The skipped tests are the live Ollama,
live OpenAI-compatible, and live application checks that require real endpoints.

### Backend tests (live Ollama)

```bash
cd services/api
NEXUS_LIVE_OLLAMA_URL=http://127.0.0.1:11434 python3 -m pytest
```

Result: **90 passed, 0 failed, 1 skipped** (27.7 s). The remaining skip is the
OpenAI-compatible cloud test, which requires `NEXUS_LIVE_OPENAI_BASE_URL` and
`NEXUS_LIVE_OPENAI_API_KEY`. One full-suite run failed the live agent tool-call assertion
while the model was under load; the isolated run and two subsequent full runs passed, so that
model-driven assertion should be treated as potentially flaky with a 0.5B model.

Live evidence:

- `tests/test_live_provider.py::test_live_ollama_discovery_chat_and_stream` passed:
  real `/api/tags` discovery, a real chat completion, and real streamed chunks from
  `qwen2.5:0.5b`.
- `tests/test_live_app.py::test_live_app_ollama_discovery_route_stream_and_tool_call` passed:
  - `POST /api/providers/ollama/discover` returned `ok: true` and real installed models.
  - `POST /api/providers/route` selected an `ollama::` model for a coding/tools request.
  - `POST /api/chat/stream` produced `delta` events and a `done` event with non-empty content.
  - `POST /api/agents/runs` completed against the real model, which called the real
    `write_file` tool and created `hello.txt` containing `NEXUS_LIVE_OK`.

Covered by the offline suite:

- Path guard: escape rejection, protected writes, root overwrite, symlink escape, backups, secret read protection.
- Permissions: safe commands, unknown commands, shell operators in safe and workspace modes, destructive command blocking, full mode.
- API: health, project CRUD, file write/read/search/delete, path and protected-path rejection, `/init` with non-destructive `--force`, built-in skills, settings round trip, sessions.
- Agent loop: tool call and completion, approval pause/resume, cancellation, missing model failure.
- Context compaction: token estimation, model-aware budgets, tool-group-safe cut points, history trimming, manual and automatic compaction, summary chaining, and compaction-failure fallback.
- Sub-agents: orchestrator delegation to a specialist run, parent/child context, sub-agent metrics, audit, and result integration.
- PTC batch: TypeScript execution with guarded file tools, direct filesystem denial, approval-required command rejection, and an end-to-end agent run through `run_batch`.
- User journey: agent writes a real file, runs a real command, records a checkpoint, and restores the session/project/memory from a fresh database session.
- Discovery guard: a remote provider without an API key is reported `ok: false` with a
  "Missing API key" reason, its stale models become unavailable, and the model router
  never selects it. A local provider without a key still works.
- Provider HTTP integration: Ollama and OpenAI-compatible mock servers covering discovery, streaming chat, registry serialization, and an agent run through the HTTP adapter.
- Workflows: CRUD, command node execution, human approval pause/resume.
- Memory: CRUD, scoped listing, and text search.
- Game Studio: engine catalog and presets, Godot/Unity/Blender scaffold generation, overwrite rejection, MCP tool namespacing, and agent execution of an MCP tool.
- Screenshot verification: PNG capture metadata, missing-tool error, provider-specific vision message formats, path confinement, vision model selection, permission gating, `/screenshot` success and failure responses, and agent tool availability.
- Terminal: WebSocket shell session streams command output and closes cleanly; repeated close cycles leave the API responsive.

### Screenshot verification validation

- Platform capture commands, PNG signature/dimension parsing, pruning, and error handling are covered by unit tests.
- A real capture was attempted in this headless Linux container; ImageMagick reported `unable to open X server`, and the API surfaced that error instead of claiming success.
- No vision-capable model is installed locally (`qwen2.5:0.5b` only), so real image analysis was not executed. The multimodal message path is tested with a fake adapter for Ollama, OpenAI-compatible, and Gemini formats.

### Reliability fixes

- Terminal WebSocket close no longer blocks the API event loop: the previous `PtyProcess.close()` path
  could perform a blocking `waitpid()` after EOF and freeze every later request. A regression test
  opens and closes three terminal sessions and then checks `/api/health`.
- Timed-out commands now kill the whole process group instead of leaving child processes running.
- Malformed NDJSON lines and blank lines no longer cause an infinite loop in the renderer stream
  reader, and callback errors such as server-sent `error` events are no longer swallowed.
- The static SPA file server rejects sibling-directory prefix escapes with `Path.is_relative_to`.
- Unhandled API exceptions return a generic message and log the stack trace instead of leaking
  internal paths.
- Electron only reuses an already-running backend when its protected endpoints are accessible, and
  compares origins exactly instead of using string prefixes.
- Single-provider discovery no longer contacts every configured provider, and dashboard tool
  versions are cached for five minutes.

### Game Studio generator validation

Real binaries were downloaded and used on the generated output:

- **Godot 4.3** (`Godot_v4.3-stable_linux.x86_64`): generated project launched with
  `--headless --path <project> --quit-after 120` and exited without script or scene errors.
- **Blender 4.3.2** (`blender-4.3.2-linux-x64`): `build_scene.py` executed in background
  mode and exported `exports/game_assets.glb` (197 KB) and `game_scene.blend`.
- **Unity**: no Unity Editor was available. The generated C# scripts and Editor builder were
  only checked statically and are **not** verified as compiling or producing a scene.
- **Engine MCP servers**: presets are documented and exposed by the API, but no real
  Unity/Blender/Godot MCP server was installed or connected in this environment.

### Performance optimizations

- **Renderer resilience.** A top-level error boundary replaces render crashes with a
  recoverable error panel instead of a blank window.
- **Renderer code splitting.** Routes are lazy-loaded and vendor code is split into
  `react-vendor`, `vendor`, `markdown`, and `terminal` chunks. The initial entry is
  24.67 kB, plus 283.08 kB of React vendor and 42.46 kB of other vendor code
  (about 113 kB gzip total). The 305.59 kB Markdown chunk and 330.51 kB terminal chunk
  load only when their pages open. The previous >500 kB chunk warning is gone.
- **List payload trimming.** `GET /api/sessions?include_messages=false` returns session
  metadata without message bodies, and `GET /api/agents/runs?include_events=false`
  returns run summaries without event payloads. The chat sidebar and agent monitor use
  these modes, then fetch full details only for the selected item. Measured with 50
  sessions/runs and 20 child records each: session responses shrank from 482,641 to
  12,691 bytes (**97.4% smaller**), and run responses from 189,991 to 17,541 bytes
  (**90.8% smaller**).
- **Eager loading.** Model registry, session lists, and run lists use `selectinload`
  where relationships are serialized, removing per-row lazy queries.
- **SQLite indexes.** Composite indexes cover messages by session/time, events by
  run/time, runs by project/time and session/time, models by provider/availability,
  memory by project/scope, workflow runs, and approvals by status/time. `init_db()`
  creates missing indexes on existing databases without a destructive migration.
- **Dashboard queries.** Removed six unused queries per dashboard request (five per-run
  event lookups and one recent-runs query).
- **Runtime reliability.** SQLite connections set `busy_timeout=5000`, API responses send
  `Cache-Control: no-store`, all responses send `X-Content-Type-Options: nosniff` and
  `Referrer-Policy: no-referrer`, and UI polling pauses while the document is hidden.

### Backend packaging

```bash
cd services/api
.venv-build-uv/bin/python -m PyInstaller --noconfirm --clean nexus-api.spec
```

Result: **PyInstaller onedir bundle built successfully on Linux** (85 MB, includes
`libpython3.11.so.1.0`). The bundled `nexus-api` binary was smoke-tested:

- `/api/health` returned `{"status":"ok","app":"NEXUS AI","version":"0.2.0"}`.
- `NEXUS_DATA_DIR` and `NEXUS_BACKEND_LOG` were honored.
- The parent-process watchdog exited the backend when the parent PID disappeared.
- `POST /api/providers/discover` from the packaged binary returned Ollama as the only
  live provider; every keyless remote provider reported a missing API key and only
  `ollama::qwen2.5:0.5b` was marked available.
- Uvicorn startup/access logs were written to the configured log file.
- The packaged binary created the new composite indexes on a fresh database and set
  `busy_timeout=5000`.

The Windows `nexus-api.exe` and NSIS installer were **not** built or executed here.

The Windows CI workflow now also:

- installs the built NSIS artifact silently into a temporary directory,
- launches `NEXUS AI.exe` with `NEXUS_SMOKE_TEST=1` and `--disable-gpu`,
- waits for the Electron smoke result (`{ok, origin, dataDir, packaged}`),
- verifies that the bundled backend initialized its database directory,
- uploads the smoke result as an artifact.

That CI job has not been run from this environment because there is no Git remote or
GitHub credential. GitHub's `windows-latest` image is Windows Server, not Windows 10/11, so
the manual VM checklist remains required for those client systems. `scripts/smoke-installed-app.ps1` repeats the same check on a real
Windows 10/11 machine after installation.

### Frontend static checks

```bash
npm run typecheck
```

Result: **Passed** (`tsc --noEmit`, no errors).

### Frontend unit tests

```bash
npm run test:ui
```

Result: **4 passed, 0 failed**.

Covered: class merging, byte formatting, relative time and short IDs, status tone mapping.

### Frontend production build

```bash
npm run build
```

Result: **Passed** (Vite production build). The build warns that the main chunk exceeds
500 kB; code splitting is a future optimization, not a failure.

### End-to-end UI harness

```bash
npx playwright install chromium
LD_LIBRARY_PATH=/tmp/chrome-libs/root/usr/lib/x86_64-linux-gnu npm run test:e2e
```

Result: **9 passed, 0 failed** (26.1 s after the dev server warmed up). The journey covers
the dashboard, diagnostics panel, provider discovery errors, project creation, chat empty state,
workflows, skills, a Game Studio run that scaffolds a real Godot project through the UI, the
screenshot permission toggle, and a console-error audit across every route.

Chromium needed five system libraries (`libatk-1.0`, `libatk-bridge-2.0`, `libatspi`,
`libXcomposite`, `libXdamage`). Because the container has no root, the Debian packages were
downloaded with `apt-get download` and extracted with `dpkg-deb -x` into `/tmp/chrome-libs`,
then exposed through `LD_LIBRARY_PATH`. The first run exposed a 60-second navigation timeout
while Vite compiled the renderer; `navigationTimeout` is now 120 seconds and the suite is green.

A CI job also runs `npx playwright install --with-deps chromium` followed by
`npm run test:e2e` on `ubuntu-latest`; that workflow has not been executed from this
environment.

## Not verified

- **Windows installer.** The NSIS configuration and Windows CI workflow exist, including a
  silent install plus packaged-app smoke step, but no Windows runner or clean Windows machine
  was available here. Installation, Electron ↔ FastAPI startup, upgrade, and uninstall
  behavior remain unverified until that workflow runs. Use
  [docs/WINDOWS_VALIDATION.md](docs/WINDOWS_VALIDATION.md) on a Windows 10/11 VM.
- **Cloud provider integration.** No credentials were available. The live OpenAI-compatible
  test remains skipped and is not counted as verified.
- **Playwright CI execution.** The journey passes locally with extracted system libraries;
  the GitHub Actions job has not been run because this environment has no remote or credentials.
- **Live engine MCP servers.** Unity, Blender, and Godot MCP presets are implemented but no
  real server was connected; tool discovery and calls against those engines are unverified.
- **Unity scene compilation.** The generated Unity Editor builder has not been compiled in Unity.
- **Screenshot capture on a graphical desktop.** The headless container has no display server; capture was only verified to fail honestly. Windows PowerShell and macOS paths are implemented but unexecuted.
- **Real vision analysis.** No vision model is installed, so `analyze_screenshot` has not been run against a real image model.
- **Electron window launch.** The container has no display server; Electron security was
  reviewed statically and the main process syntax was checked with `node --check`.
- **Windows-specific behavior.** PowerShell smoke scripts, Windows path handling, and
  installer data preservation require a Windows test machine.
- **Performance.** No profiling on the target i5-13500 / 32 GB / RTX 2060 configuration.

## Reproduction

```bash
python -m pip install -e "services/api[dev]"
npm install
cd services/api && python3 -m ruff check app tests && python3 -m pytest
cd ../.. && npm run typecheck && npm run test:ui && npm run build

# Real Ollama validation (requires a running Ollama server and an installed model)
cd services/api
NEXUS_LIVE_OLLAMA_URL=http://127.0.0.1:11434 python3 -m pytest

# Packaged backend (Linux validation only; Windows artifact requires CI)
cd services/api
.venv-build-uv/bin/python -m PyInstaller --noconfirm --clean nexus-api.spec
./dist/nexus-api/nexus-api

# Windows installer (requires a Windows runner or machine)
# .github/workflows/windows-build.yml
```

## Known test limitations

- Provider behavior is simulated with in-process fake adapters for orchestration tests;
  live Ollama calls are covered separately by the gated tests above.
- Cloud-provider wire compatibility is not verified in this environment.
- The test database is created in a temporary directory and is not cleaned up automatically
  after the process exits.

## Milestone 0.3.0 (2026-12-14)

Pillars A (GitHub Intelligence), B (Browser Automation), C (Advanced Multi-Agent) implemented as
additive backend services + routers + agent tools + one Intelligence page; full scope and limits in
[`docs/MILESTONE_0.3.0_PLAN.md`](docs/MILESTONE_0.3.0_PLAN.md).

Results on final code (Windows, Python 3.11.18 venv, portable Node 22.14.0):

- Backend: **120 tests — 113 passed, 7 skipped, 0 failed**; ruff clean.
- Live browser (real Chromium via Playwright, `NEXUS_LIVE_BROWSER=1`): **passed**.
- Frontend: typecheck passed, vitest 6/6, build passed, Playwright e2e **9/9** (first run raced a
  first-boot DB migration/agent-tool merge on the real data dir and failed 2 health-dependent
  tests; immediate rerun passed — recorded, not hidden).
- GitHub REST live calls: **not tested** (no token available); covered by fake-transport unit tests
  plus real local git/worktree tests.
- Version bumped to 0.3.0; the 0.2.0 installer was not rebuilt in this milestone.

## Milestone 0.4.0 — Persistent Intelligence & Computer Use (2026-12-14)

Phases A–H of [`docs/MILESTONE_0.4.0_PLAN.md`](docs/MILESTONE_0.4.0_PLAN.md) implemented additively on
0.3.0 (no working module rewritten, user data preserved via versioned migration `b7c1d9e4a532`).

Results on final code (Windows, Python 3.11.18 venv, Node 22.14.0):

- Backend: **147 tests — 138 passed, 9 skipped, 0 failed**; ruff clean.
- New coverage: capability registry (owner/unavailable/permission/model-trait logic + API),
  computer-use gates (disabled, emergency stop, allowlist + confirmation, user32 seam, audit),
  GitHub writes (prepare/execute single-use, scope check, no-token refusal, fake transport),
  browser-runtime detection and monitor aggregation, multi-agent persistence/restart recovery,
  workflow resume-skip and loop node.
- Live Computer Use (`NEXUS_LIVE_COMPUTER_USE=1`): **passed** on this machine — real window
  listing and real screen capture through the gated service.
- Live browser (`NEXUS_LIVE_BROWSER=1`): **passed** with the new per-run isolated context.
- Browser provision script: playwright-core staged and Chromium headless shell copied from the
  local Playwright cache; detection then reports `available: true` (source: provisioned data dir).
  The script's CDN download path was attempted first and failed in this environment
  (PowerShell `Invoke-WebRequest` 400; the same URLs answer 307 via curl) — recorded, not hidden.
- Frontend: typecheck passed, vitest 6/6, production build passed, Playwright e2e **9/9**
  (first run failed 2 tests because Vite became ready before the backend finished its first-boot
  migration on the real data dir — the already-documented 0.3.0 race; immediate rerun passed).
- GitHub REST live calls/writes: **not tested** (no token in this environment); covered by
  fake-transport tests plus real local git tests. Live test gated by `NEXUS_LIVE_GITHUB=1`.
- Version bumped to 0.4.0 (backend config, TitleBar, AppContext, all workspace package.json +
  lockfile). The 0.2.0 installer was not rebuilt in this milestone; the 0.2.0 external gates
  remain open exactly as recorded in `docs/RELEASE_VALIDATION_0.2.0.md`.

## Windows final validation (2026-12-14)

Full report: [`docs/RELEASE_VALIDATION_0.2.0.md`](docs/RELEASE_VALIDATION_0.2.0.md); raw evidence in `docs/release-evidence-0.2.0/`.

Environment: Windows build 26200; Python 3.11.18 (uv venv, CI-equivalent), portable Node v22.14.0;
Ollama 0.40.22 installed during validation with real `qwen2.5:0.5b`; no cloud credentials.

Results on final code:

- Backend (Python 3.11.18, `requirements.lock`): **98 tests — 92 passed, 6 skipped, 0 failed**; ruff clean; `pip-audit` 0 vulnerabilities.
- Live Ollama (real server, `NEXUS_LIVE_OLLAMA_URL`): **2 passed, 1 skipped** (cloud-gated) — discovery, chat, streaming, routing, agent tool call. Not mocked.
- Frontend: typecheck passed; vitest **6/6 passed**; `npm audit --omit=dev` 0 vulnerabilities.
- Playwright e2e: **9/9 passed** (run on port 5199 via `NEXUS_E2E_PORT` because an unrelated user process occupies 5173 on the validation host; that process was not touched).
- Production bundle headless-Chromium check: renders with **0 console/page errors** (this caught a real startup crash from Vite chunk splitting in the packaged build; fixed with a single vendor chunk).
- Windows installer `apps/desktop/release/NEXUS-AI-Setup-0.2.0.exe`, SHA-256 `BB434C09927AAB6412338251017A81BA0E9C9FB388505494F1EF8D4748EEA93B`: silent install, packaged GUI render, bundled-backend smoke (auth 401/401/200, `alembic_version=43fe787b9769`, secrets-dir ACL single ACE), stripped-`PATH` launch proving bundled Python/Node suffice, upgrade persistence, and clean uninstall with user-data preservation all passed.

Still blocked (not passed): actual GitHub Actions run of `windows-build.yml` (no remote/`gh` here; every step replicated locally), clean-Windows-VM install (no VM), cloud-provider live test (no credentials), code signing (unsigned installer). Decision: validated release candidate, formal RELEASE READY pending the GitHub Actions green run and one clean-VM install.
