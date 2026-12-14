# NEXUS AI — Milestone 0.4.1 Report: Gateway Reliability & Production Validation

Date: 2026-12-14. Branch: `release/0.4.0-universal-model-hub`.
Base commit (0.4.0): `bd3674b` — "0.4.0 Universal Model Hub: gateway, Smart
Router, fallback, council, benchmarks" (58 files, +5893/−146) on top of
`dc91047` (0.4.0 Persistent Intelligence).

**Verdict: NOT release-ready.** Mandatory external validation (real Ollama,
live cloud providers, clean-VM install) remains incomplete on this machine.
Everything that could be verified locally was verified; nothing below claims
otherwise.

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

## Phase 3 — Real Ollama gateway validation ❌ BLOCKED (not faked)

Ollama is **not installed on this machine** (`ollama.exe` absent; stale PATH
entry only), its server does not answer on `127.0.0.1:11434`, and no other
local inference server is running (LM Studio/Jan binaries exist but servers
down, no model inventory confirmed — checked ports 1234/1337/8080/8000).

Therefore items 1–12 (discovery, gateway chat, streaming, agent executor,
tool calling, auto-routing, ledger attribution, cancellation, disconnect,
real dev task) were **not** executed live. The gated harness exists and
stays skipped: `NEXUS_LIVE_OLLAMA_URL=http://127.0.0.1:11434 pytest
tests/test_live_provider.py`. To unblock: install Ollama (or start
LM Studio/Jan with a tool-capable model served on its OpenAI-compatible
port) and re-run with that env var.

What is proven instead: the same paths against fake adapters and loopback
HTTP servers (175→182 tests), plus the packaged-backend smoke (Phase 6).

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

## Phase 5 — Cloud provider live validation ❌ NO CREDENTIALS (documented)

No production NEXUS database exists on this machine (only temp smoke/test
DBs were found), so the credential vault holds **zero** configured provider
keys. Live cloud tests therefore remain skipped by design; no successful
cloud validation is claimed or simulated.

Exact missing configuration (either path works):
- In-app: add an API key for a provider in Settings (stored encrypted in
  the backend vault), or
- Harness-only: `NEXUS_LIVE_OPENAI_BASE_URL` + `NEXUS_LIVE_OPENAI_API_KEY`
  env vars for `tests/test_live_provider.py`.

Anthropic and the generic OpenAI-compatible adapters are verified against
fake Anthropic/OpenAI HTTP servers only.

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
| 3 | Real Ollama tests pass | ❌ **blocked — Ollama not installed here** |
| 4 | Tool calls preserved | ✅ (fake-adapter + gateway passthrough tests; live Ollama tool call pending #3) |
| 5 | Routing/fallback correct | ✅ controlled tests |
| 6 | Billing ambiguity honest | ✅ |
| 7 | All regression tests pass | ✅ 182 passed / 8 skipped (skips are the live gates) |
| 8 | New Windows installer generated | ✅ 0.4.1 NSIS + smoke (unsigned, non-VM) |
| 9 | Documentation complete | ✅ this report |

## Remaining blockers (in order)

1. Install/start a local model server (Ollama recommended) and run the
   gated live suite (Phase 3) — blocks criterion 3.
2. Provide at least one cloud API key via Settings/env and run live cloud
   validation (Phase 5).
3. Push the branch and execute `windows-build.yml` on GitHub Actions.
4. Clean-Windows-VM install test; code-signing certificate for release.
5. Optional real Google OAuth client (`NEXUS_GOOGLE_CLIENT_ID/SECRET`) to
   exercise the pending→connected transition end to end.
