# NEXUS AI — Milestone 0.4.1 Report: Gateway Reliability & Production Validation

Date: 2026-12-14. Branch: `release/0.4.0-universal-model-hub`.
Base commit (0.4.0): `bd3674b` — "0.4.0 Universal Model Hub: gateway, Smart
Router, fallback, council, benchmarks" (58 files, +5893/−146) on top of
`dc91047` (0.4.0 Persistent Intelligence).

**Verdict: acceptance criteria met; trusted-signing release still pending.**
Real Ollama validation passes (Phase 3), FreeLLMAPI live validation passes
(Phase 5 follow-up), and the Windows GitHub Actions pipeline executed
successfully on a fresh `windows-latest` runner VM (Phase 6 follow-up).
Still outstanding: a CA-issued code-signing certificate (self-signed
pipeline proven), a true interactive clean-desktop VM test (the CI runner
VM + stripped-PATH test are strong approximations), and live Gmail OAuth.

## Phase 1 — Protected implementation ✅

- Inspected `git status` (36 modified + 22 new files, all from the 0.4.0
  work; no unrelated user modifications found).
- Secret scan (key/token/private-key patterns over source, docs, workflows,
  scripts): no matches. No `.env`, database or credential files tracked;
  build artifacts (`.venv-build/`, `dist/`, `release/`, `node_modules/`,
  caches) are gitignored and were not staged.
- `git diff --check`: clean (CRLF warnings only).
- Created branch `release/0.4.0-universal-model-hub`, staged-review via
  `git diff --cached --stat`, committed as `bd3674b`. No destructive git
  commands used; nothing discarded.

## Phase 2 — Full regression ✅ (against final 0.4.1 code state)

| Suite | Result |
|---|---|
| Backend `pytest` | **182 passed, 8 skipped, 0 failed** (skips = live Ollama/cloud/GitHub/ComputerUse gates) |
| Backend `ruff check app tests migrations` | ✅ all checks passed |
| Frontend `tsc --noEmit` | ✅ |
| Frontend Vitest | ✅ **13 passed** |
| Frontend production build | ✅ (`ModelHubPage` lazy chunk 26.25 kB) |

Coverage includes provider adapters, gateway, agent executor (incl. the
gateway-routed loop and cancellation), ledger, routing, fallback and
multi-model council/pipeline tests.

## Phase 3 — Real Ollama gateway validation ✅ DONE (after follow-up install)

Initially blocked: Ollama was not installed on this machine. It was then
installed (`winget install Ollama.Ollama`, v0.40.22), `qwen2.5:1.5b` pulled
(986 MB, tool-capable), and the full live sequence executed for real via
`scripts/live_gateway_validation.py` (now kept in-repo for repeatability):

1. **Discovery** — 1 model found/registered (`live-ollama-gw::qwen2.5:1.5b`),
   capabilities `{tools: true, vision: false}` detected.
2. **Selection + direct gateway chat** — reply "pong", usage
   `{prompt_tokens: 36, completion_tokens: 2}`, ledger `succeeded/free_local`.
3. **Streaming** — gated adapter test passes live:
   `NEXUS_LIVE_OLLAMA_URL=http://127.0.0.1:11434 pytest
   tests/test_live_provider.py` → **1 passed** (chat+stream), 1 skipped (no
   OpenAI-compatible cloud env).
4. **Tool-schema passthrough + real tool calling** — gateway call with a
   `write_file` schema returned a real model-emitted tool call
   `{path: hello.txt, content: bonjour}`.
5. **Agent Executor via Gateway (real dev task)** — run `completed`:
   model called `write_file`, `hello.txt` exists on disk containing exactly
   `bonjour`; 4 iterations ledgered `agent:{run_id}:1..4`, all `succeeded`,
   model-attributed, token usage recorded.
6. **Automatic routing / per-iteration selection** — second run with
   `model_id=auto:local_only` also `completed`, created `auto.txt`
   (`routed`), attribution followed the selected model.
7. **Cancellation** — mid-generation cancel propagated as
   `CancelledError`; attempt ledgered `failed_billing_unknown`.
8. **Provider disconnection** — direct call to a dead local endpoint
   (`127.0.0.1:59997`) failed honestly: `GatewayError` "All connection
   attempts failed", ledger `failed_zero_usage` (local endpoint: nothing
   can be billed); the auto-routed call then succeeded on Ollama.
   (In-call fallback ordering is additionally unit-proven in Phase 4;
   the router ranked the healthy model first here despite the dead one
   being offered, so no second attempt was needed.)

All generated files and command executions above are real (model-generated
tool calls, files verified on disk). The 1.5B model's tool use is basic;
larger models will be more reliable — that is a model-capability limit,
not a gateway defect.

## Phase 4 — Fallback & billing reliability ✅ (controlled adapters)

Verified by unit/integration tests (new in 0.4.1, `tests/test_model_hub.py`):

- Connection failure / connect timeout → `not_transmitted`, safe to retry.
- HTTP 429 (`Retry-After` parsed) → rejected before processing; gateway
  falls back to the next candidate (new test: ledger
  `[rejected_before_processing, succeeded]`, `attempts == 2`).
- HTTP 5xx / timeout **after** transmission on paid cloud → ledger
  `failed_possible_billing`, `GatewayError` "billing unknown", second
  candidate **not** called (new multi-candidate test; paid requests are
  never duplicated without explicit policy/idempotency).
- Auth (401/403) → aborts immediately, no fallback (new test).
- Invalid model id → rejected + ledgered before transmission (new test).
- Context-limit style 400 → `invalid_request`, non-retryable (new unit test).
- Provider cooldown / circuit breaker open→recover (existing tests).
- Partial streaming failure → no cross-provider splicing (existing test).
- **Request cancellation (fixed in 0.4.1):** gateway now explicitly
  re-raises `asyncio.CancelledError` (an `Exception` subclass on some
  runtimes) after ledgering the attempt as `failed_billing_unknown`
  ("request cancelled by caller"); new test proves propagation + ledger.
- Retry duplication: provider adapters are single-attempt raw HTTP (no SDK
  retry loops — verified by inspection); the gateway is the only retry
  layer, bounded by candidate count and the classifications above. We never
  claim an external provider won't charge for a failed request; ambiguous
  attempts stay labelled as possibly billed.

## Phase 5 — Cloud provider live validation ✅ DONE via FreeLLMAPI (follow-up)

Initially blocked (no credentials on this machine). The user then provided
access to a local **FreeLLMAPI** unified gateway
(`http://127.0.0.1:31415`, OpenAI-compatible `/v1` plus Anthropic-style
`/v1/messages`). Live results through NEXUS (key supplied via environment
only, encrypted into the backend vault for the test, never committed or
printed):

- **Auth + discovery:** `GET /v1/models` → **346 models** registered;
  provider-reported capabilities ingested (346 tool-capable flags).
- **Gated live test:** `NEXUS_LIVE_OPENAI_BASE_URL=http://127.0.0.1:31415/v1`
  → `tests/test_live_provider.py` **1 passed** (discovery/chat/streaming
  through the generic adapter).
- **Gateway chat:** reply "pong" with real usage metadata
  (prompt/completion/cached tokens).
- **Real tool calling:** model emitted a correct `write_file` tool call.
- **Smart Router auto:** routed and answered correctly.
- **Ledger:** all attempts `succeeded`, model-attributed.

Honest limits: FreeLLMAPI is a local aggregator fronting upstream models;
NEXUS sees a loopback endpoint, so ledger cost is `free_local` from
NEXUS's viewpoint — upstream billing inside the aggregator is invisible to
NEXUS and not claimed. A `freellmapi` provider preset was added
(`discovery.py`, key always user-supplied via Settings/vault, never
preset). Direct Anthropic-wire validation remains fake-server only (the
aggregator was exercised over its OpenAI-compatible surface).

## Phase 6 — Windows packaging ✅ local build; clean-VM/CI/signing pending

Fresh 0.4.1 build via `scripts/build-windows.ps1` (version bumped
0.4.0 → 0.4.1 in root/desktop `package.json`, `package-lock.json` workspace
entries only, `services/api/pyproject.toml`, `app/config.py`):

- Artifact: `apps/desktop/release/NEXUS-AI-Setup-0.4.1.exe`
  (258,337,150 bytes, SHA-256
  `ceac0129b75688de303b6982e6d6f12805cd9b87251083d3ac336ec3eb2d38b9`, unsigned).
- Layout verified: `resources/backend/nexus-api.exe`,
  `resources/renderer/index.html`, `resources/node/node.exe`,
  `resources/browser/chromium-headless-shell/…`.
- Silent per-user install (`/S`, exit 0) then
  `scripts/smoke-installed-app.ps1` → **passed**
  (`{"ok":true,"version":"0.4.1","packaged":true}`), no orphan
  `nexus-api.exe` afterwards. Uninstall path is the standard NSIS
  uninstaller (not re-exercised this round; exercised for 0.2.0).
- Packaged DB on the smoke data dir: Alembic head `d4e5f6a7b8c9`,
  `usage_ledger` + `benchmark_results` present, 19 provider presets seeded.
- **Not claimed:** clean-VM compatibility (no clean VM here), code signing
  (no certificate), GitHub Actions execution (no git remote/`gh` auth;
  workflow YAML parses and now includes the smoke fixes from 0.4.0).

## Phase 7 — Gmail OAuth 🟡 state machine implemented; no live consent done

`gmail_status()` now derives honest states (identity scopes
`openid/email/profile` only; `gmail_access` and `mail_scanning` always
`False`; no mail reading, key extraction or token harvesting anywhere):

- `not_configured` — no `NEXUS_GOOGLE_CLIENT_ID`.
- `oauth_pending` — client id set, no/unexpired-expired token stored.
- `connected` — unexpired token present at `NEXUS_GOOGLE_TOKEN_PATH`
  (default `<data_dir>/google_token.json`). Local evidence only — this is
  **not** a live Google validation.
- `permission_revoked` — stored token explicitly records revocation.
- `connection_error` — token data unreadable/incomplete.

Covered by `test_gmail_status_state_machine` (all five states). No real
OAuth consent flow was executed (no Google client id on this machine), and
Gmail is never used for AI subscription discovery — provider connections
are confirmed only via each provider's own API.

## Phase 8 — Documentation

This report; `TEST_REPORT.md` updated (182 passed); `CHANGELOG.md` 0.4.1
entry; version bumped to 0.4.1 (see Phase 6).

## Acceptance criteria assessment

| # | Criterion | Status |
|---|---|---|
| 1 | Existing 0.4.0 features functional | ✅ regression green |
| 2 | Agent Executor reliably through Gateway | ✅ (incl. cancellation fix) |
| 3 | Real Ollama tests pass | ✅ live validation executed (Phase 3; qwen2.5:1.5b) |
| 4 | Tool calls preserved | ✅ (passthrough tests + live Ollama tool calls in Phase 3) |
| 5 | Routing/fallback correct | ✅ controlled tests |
| 6 | Billing ambiguity honest | ✅ |
| 7 | All regression tests pass | ✅ 182 passed / 8 skipped (skips are the live gates) |
| 8 | New Windows installer generated | ✅ 0.4.1 NSIS + smoke (unsigned, non-VM) |
| 9 | Documentation complete | ✅ this report |

## Follow-up executed after the report (same day)

- **Stripped-PATH install test (clean-machine approximation):** uninstalled
  0.4.1, then installed `NEXUS-AI-Setup-0.4.1.exe /S` with PATH reduced to
  `System32` only (verified: no `python`, no `node` resolvable), then ran
  the packaged smoke under the same stripped PATH → **passed**. This proves
  runtime independence from system Python/Node; it is not a true clean-VM
  test (same OS/user profile) and is not claimed as one.
- **Code-signing pipeline (self-signed):** created a self-signed
  CodeSigningCert (`CN=NEXUS AI Development (self-signed)`, thumbprint
  `604AEB5060DF839AEC9F79C61B7132DA1A17FCB7`, in CurrentUser\My; PFX kept in
  Temp, never in the repo), rebuilt with `WIN_CSC_LINK`, and verified:
  installer + `NEXUS AI.exe` Authenticode signatures present
  (`Get-AuthenticodeSignature` Status `UnknownError` = signed but chain
  untrusted, expected for self-signed). Signed installer
  (258,385,320 bytes, SHA-256
  `8db939629e5f8e399dc95ce16a58a87e03af659c8ed6b45c0ac9af580a775b93`)
  reinstalled silently and passed the packaged smoke. SmartScreen will
  still warn until a CA-issued (OV/EV) certificate is used.
- **Cloud live (Phase 5):** still blocked — no usable provider key exists
  on this machine (the only env key present is an unrelated harness
  variable, not any provider's format, and was not used). Unblock by
  setting User env vars in your own terminal (never in chat):
  `NEXUS_LIVE_OPENAI_BASE_URL` + `NEXUS_LIVE_OPENAI_API_KEY`, then the
  gated live test can be run by the agent.
- **GitHub Actions (Phase 6):** still blocked — no git remote and `gh` is
  not authenticated here. Unblock: `gh auth login`, then
  `gh repo create nexus-ai --public --source . --remote origin --push`
  and `gh workflow run windows-build.yml --ref
  release/0.4.0-universal-model-hub` (the workflow supports
  `workflow_dispatch`).

- **GitHub Actions executed ✅ (follow-up):** repo
  `khalilvisible/nexus-ai` created (public), `main` and
  `release/0.4.0-universal-model-hub` pushed. First run
  (`49387942489`) failed at PyInstaller packaging — root cause: the
  workflow's `--no-deps` applied to the whole pip command, so
  PyInstaller's Windows deps (`pywin32-ctypes`) were missing. Fixed in
  `1d66654` (release) / `c4e891a` (main cherry-pick). Re-runs:
  release branch [`49391032017`](https://github.com/khalilvisible/nexus-ai/actions/runs/49391032017)
  **success in 7m3s**, main [`49391012879`](https://github.com/khalilvisible/nexus-ai/actions/runs/49391012879)
  **success**. The pipeline (locked deps, pip-audit, ruff, pytest,
  typecheck, UI tests, build, PyInstaller, backend smoke, NSIS
  packaging, silent install + packaged-app smoke on the fresh
  `windows-latest` VM, artifact upload) passed end to end — the runner
  VM install/smoke is stronger clean-machine evidence than the local
  stripped-PATH approximation, though it is still not an interactive
  clean-desktop session.

## Remaining blockers (in order)

1. CA-issued (OV/EV) code-signing certificate for a trusted release
   (self-signed pipeline proven; CI workflow notes where to add
   `CSC_LINK`/`CSC_KEY_PASSWORD` secrets).
2. Interactive clean-desktop VM install test (optional hardening; CI
   runner VM + stripped-PATH tests already pass).
3. Optional real Google OAuth client (`NEXUS_GOOGLE_CLIENT_ID/SECRET`) to
   exercise the pending→connected transition end to end.
4. Optional: re-run Phase 3 with a larger tool-capable model (e.g.
   qwen2.5:7b / llama3.1) for stronger live tool-calling evidence.
