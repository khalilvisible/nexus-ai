# Release validation — 0.4.0 (local Windows build)

Date: 2026-12-14. Machine: Windows 11 dev machine (not a clean VM).
The 0.4.0 installer was rebuilt from this tree and exercised end-to-end
locally. Clean-VM install and code signing remain outstanding (see below).

## Build

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build-backend.ps1   # .venv-build pre-created with `py -3` (system `python` is the Store stub)
powershell -ExecutionPolicy Bypass -File scripts/build-windows.ps1   # backend + Node runtime fetch + npm ci + typecheck/tests/build + NSIS
```

Artifact: `apps/desktop/release/NEXUS-AI-Setup-0.4.0.exe`
(258,335,054 bytes, SHA-256
`506a2a790f643592b50390ef2cf1655298d927471108af2e5fc84fd4b7e21b48`, unsigned).

Packaged layout verified in `release/win-unpacked`:
`resources/backend/nexus-api.exe`, `resources/renderer/index.html`,
`resources/node/node.exe`, `resources/browser/chromium-headless-shell/…`
(playwright-core + Chromium headless shell staged by `build-backend.ps1`).

## Packaged backend smoke (fresh data dir)

`services/api/dist/nexus-api/nexus-api.exe` with a fresh `NEXUS_DATA_DIR`:

- `GET /api/health` → `{"status": "ok", "app": "NEXUS AI", "version": "0.4.0", …}`
- `GET /api/hub/overview`, `/api/hub/catalog`, `/api/hub/usage` → 200
  (19 seeded provider presets, empty catalog/ledger on a fresh DB)
- SQLite `alembic_version` = `d4e5f6a7b8c9` (Model Hub head); tables
  `usage_ledger` and `benchmark_results` created by the migration.

## Installed-app smoke (silent install + launch)

```
NEXUS-AI-Setup-0.4.0.exe /S        (per-user install, exit 0)
scripts/smoke-installed-app.ps1    → "Packaged application smoke test passed:
  {"ok":true,"app":"NEXUS AI","version":"0.4.0","packaged":true, …}"
```

No orphaned `nexus-api.exe` remained after the app exited.

### Bugs found and fixed during this validation

1. `scripts/smoke-installed-app.ps1` passed `--disable-gpu` to the app;
   current Electron rejects unknown options (`bad option: --disable-gpu`)
   before `main.cjs` runs. Removed (smoke mode already calls
   `app.disableHardwareAcceleration()`).
2. Both the smoke script and the Windows CI workflow inherited a leaked
   `ELECTRON_RUN_AS_NODE=1`, which makes the Electron binary behave as
   plain Node and exit silently. Both now clear it for the app process.
3. `scripts/build-windows.ps1` still printed a stale `0.2.0` artifact
   name; now prints a wildcard.

## Still outstanding for a signed public release

- Clean-Windows-VM install test (no Python/Node on PATH).
- Code signing (`CSC_LINK`/`CSC_KEY_PASSWORD`) — SmartScreen will warn
  "Unknown publisher" for this unsigned build.
- A real GitHub Actions run of `windows-build.yml` (no git remote or
  `gh` auth in this environment; workflow YAML re-validated locally).
- Live cloud-provider validation (no credentials available).
