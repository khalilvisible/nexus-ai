# Milestone 0.4.0 — Universal Model Hub & Intelligent AI Orchestration

Status: implemented and locally verified (2026-12-14). This extends the
existing Electron/React/FastAPI/SQLite multi-provider system — all previous
connectors, presets, discovery and API shapes are preserved.

## Audit summary (state before this milestone)

- Provider layer: generic OpenAI-compatible adapter + native Gemini/Ollama
  adapters behind `ProviderAdapter`; encrypted credential vault in SQLite;
  model registry with effective-capability detection.
- Gaps found: Anthropic had no adapter (not OpenAI-wire-compatible);
  pricing metadata was unsystematic (risks of showing `unknown` as free);
  model selection was a static profile resolver with no measured latency,
  budgets, privacy policy, circuit breakers or billing-honest fallback;
  no usage ledger; no multi-model council/pipeline; no benchmarks;
  several popular OpenAI-compatible endpoints (Mistral, Cerebras,
  Fireworks, Qwen/DashScope, GitHub Models, Hugging Face Inference,
  LocalAI, vLLM, Jan) had no presets.

## Key decisions

1. **Reuse, don't rebuild.** New code extends `ProviderAdapter`,
   discovery and the credential vault. New providers are presets on the
   proven generic adapter; only Anthropic needed a native adapter
   (Messages API, `x-api-key` + `anthropic-version`, system extraction,
   tool_use conversion) — `services/providers/anthropic.py`.
2. **LiteLLM evaluated, not adopted (yet).** LiteLLM would add a large
   dependency surface and its own retry/fallback loop, which conflicts
   with our billing-honesty rules (never blindly duplicate an ambiguous
   possibly-billed request, never claim failed requests are free). The
   generic adapter already covers every OpenAI-compatible endpoint
   LiteLLM would add. Revisit if a non-OpenAI-wire provider without a
   native adapter appears; keep the gateway interface as the seam.
3. **Honest pricing.** `services/pricing.py` classifies every model as
   `local_free`, `free_hosted`/`free_api_tier`, `paid`, `unknown` or
   `restricted`, using only provider-reported or explicitly configured
   prices (per-token values normalized from per-1K/per-million metadata).
   Missing prices stay `unknown` forever — never displayed or routed as
   free. OpenRouter-style zero pricing is only trusted with explicit
   zero-price metadata.
4. **Billing-honest fallback.** `services/fallback.py` classifies errors
   (auth, rate-limit with `Retry-After`, timeout, 5xx, transport, …).
   A 429/auth/malformed request rejected before transmission is safe to
   retry elsewhere; a timeout/5xx after transmission on a paid cloud
   model is `failed_possible_billing` and is **not** duplicated unless
   an explicit per-provider policy (`allow_ambiguous_retry`) opts in.
   Local failures are always safe to fall back from. Mid-stream failures
   never splice two providers' outputs (previous chunks are surfaced via
   `PartialStreamError`).
5. **Evidence-based routing.** `services/router.py` filters by hard
   requirements (tools/vision/code/reasoning/context/privacy), then
   ranks by pricing honesty, provider priority, measured ledger latency
   and benchmark success rates. No invented quality scores. Budgets are
   checked **before** transmission.
6. **Agent loop on the gateway (follow-up, done).** Every agent-loop
   model call now goes through `chat_via_gateway` with tool schemas
   passed through and an injected per-provider adapter factory: explicit
   model ids stay pinned to that model; `auto[:profile]` runs re-rank
   per iteration (bounded candidates) so fallback works mid-run, and run
   attribution follows the model that actually answered. Each iteration
   is ledgered under request id `agent:{run_id}:{iteration}` and budgets
   are enforced before transmission. Context compaction still uses the
   resolved adapter directly (best-effort summarization, unchanged).

## Implemented (mapped to the 0.4.0 brief)

| Area | Implementation |
|---|---|
| Unified provider gateway | `services/gateway.py` — routing, fallback, circuit breakers, secret redaction, usage ledger on every attempt |
| Provider presets (9 new) | Anthropic (native), Mistral, Cerebras, Fireworks, Qwen, GitHub Models, Hugging Face, LocalAI, vLLM, Jan in `discovery.py` presets |
| Dynamic model discovery | existing discovery + `/api/hub/discover/local` probe of Ollama/LM Studio/LocalAI/vLLM/Jan (`local_engines.py`), honest `detected` reporting |
| Model catalog & pricing | `GET /api/hub/catalog`, `pricing.classify_pricing` |
| Smart Router | profiles + privacy policies + budgets + measured evidence; `POST /api/hub/route`, `auto[:profile]` resolution |
| Fallback & resilience | error classification, circuit breakers, bounded backoff, stream guard; `GET /api/hub/overview` health |
| Multi-model council | `services/council.py` — parallel answers, judge synthesis preserving consensus/**disagreements**/limitations, hard budget pre-check |
| Multi-model pipeline | plan→implement→review… steps, each routed independently |
| Tool registry | `services/tool_registry.py` — core tools + skills + MCP entries, capability-filtered conversion per model; `GET /api/hub/tools`, `POST /api/hub/tools/convert` |
| Benchmark system | `services/benchmarks.py` — quick/coding/reasoning/full profiles, latency recorded, results stored and fed back into routing |
| Usage & cost ledger | `UsageLedgerEntry` (migration `d4e5f6a7b8c9`), status taxonomy incl. `not_transmitted` / `failed_possible_billing`; `GET /api/hub/usage` |
| Privacy policies | `local_only`, `cloud_allowed`, `local_first`, `selected_providers`, `no_external` enforced pre-transmission; prefs persisted |
| Google integration (identity only) | `services/gmail_integration.py` — honest `not_configured` until `NEXUS_GOOGLE_CLIENT_ID` is set; **no mailbox scanning, no key/token harvesting**; Gmail access always off |
| Hub UI | one lazy tabbed page (`ModelHubPage.tsx`, route `/hub`): Overview, Catalog, Smart Router, Council & Pipeline, Benchmarks, Usage & Cost, Tool Registry, Integrations |
| Slash commands | `/route /fallback /compare /ensemble /council /benchmark /usage /cost /budget /quota /integrations /privacy` |

## Verification

- 19 new backend tests in `tests/test_model_hub.py` (pricing honesty,
  router filters incl. benchmark evidence and budget refusal, error
  classification, circuit breaker, stream fallback, gateway ledger +
  ambiguous-billing refusal + local fallback, council synthesis +
  budget refusal, benchmark recording, tool conversion, local-engine
  probing against a real loopback HTTP server, native Anthropic
  conversion against a fake Anthropic HTTP server, hub endpoints).
- Full suites: backend **175 passed / 8 skipped**, frontend **13 passed**,
  `tsc --noEmit` clean, production build succeeds (Model Hub is its own
  lazy chunk), `ruff` clean. See `TEST_REPORT.md`. The agent-executor
  migration (decision 6) added 3 tests: gateway tool passthrough +
  adapter-factory injection, agent-loop ledger entries for an explicit
  model, and an `auto:local_only` agent run completing via the gateway.

## Honest remaining gaps (not claimed as done)

- **Live cloud validation** still needs real credentials (all cloud
  tests skipped by design); Anthropic/generic adapters are verified
  against local fake HTTP servers here.
- **Gmail OAuth** requires the operator's own Google client id/secret
  (`NEXUS_GOOGLE_CLIENT_ID/SECRET`, redirect `http://127.0.0.1:8765/...`);
  until then the integration reports `not_configured`. Mailbox reading
  is intentionally out of scope.
- **Code signing, clean-VM install, GitHub Actions run**: still pending
  (no git remote / signing cert in this environment).
- The brief's 15 sub-pages are delivered as one tabbed Hub page reusing
  existing UI patterns instead of 15 separate routes.
