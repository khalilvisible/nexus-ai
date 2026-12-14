# Security Policy

## Reporting a vulnerability

Do not open a public issue for a security problem. Email the maintainers privately with a description, affected version, reproduction steps, and impact. Include a proof of concept where possible. You can expect an initial response within a few business days.

## Threat model

NEXUS AI executes model-requested tools on the user's machine. The primary risks are:

1. Prompt injection causing destructive file or command operations.
2. Path traversal outside the project directory.
3. Secret exposure through file reads, logs, or API responses.
4. Renderer compromise leading to arbitrary system access.
5. Untrusted extensions (skills, MCP servers, plugins) requesting excessive permissions.
6. Credential theft from local storage.

## Controls implemented

### Renderer isolation

- `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`.
- Preload exposes only window controls, directory selection, external URL opening, and app info.
- IPC handlers verify the sender is the main window.
- Navigation and new windows are blocked; external `http(s)` links open in the system browser.
- Content Security Policy in packaged mode restricts scripts, connections, objects, and base URIs.

### API boundary

- API binds to `127.0.0.1` only.
- Packaged mode uses a random per-launch token in an HttpOnly, SameSite=Strict cookie; `/api` requests without it are rejected.
- CORS is limited to configured development origins.
- Provider API keys are encrypted with Fernet and never returned by the API. `has_api_key` is the only exposed signal.

### GitHub Intelligence and browser automation (0.3.0)

- GitHub tokens are read only from `NEXUS_GITHUB_TOKEN`/`GITHUB_TOKEN` in the backend process environment, sent as a bearer header to `api.github.com`, and never returned by the API (`/api/github/status` exposes only whether one is configured).
- Local git operations run the `git` CLI with argv lists (no shell) inside the registered project path; worktree creation restricts names, refuses existing paths, and removal refuses the main worktree and any unregistered path.
- Browser fetch/Playwright URLs are validated before use: only http(s), no embedded credentials, 2 MB page cap, manual redirect re-validation (max 5). Private, link-local (including cloud metadata `169.254.169.254`), reserved and multicast targets are always blocked; loopback requires an explicit `allow_local` opt-in (local dev targets).
- The agent-facing `browser_run` tool is gated by the `allow_browser` permission (default off); the Playwright Node subprocess is spawned with `NEXUS_API_TOKEN` stripped from its environment.

### Computer Use and GitHub writes (0.4.0)

- Windows Computer Use is disabled unless `allow_computer_use` is explicitly enabled (default off). A persisted emergency stop (`computer_use_emergency_stop` setting) is checked before every action and halts all automation until the user clears it. Application launches are additionally restricted to a persisted allowlist and require an explicit `confirmed=true` — agents cannot self-confirm. Every action is audited (`computer_use.action`).
- GitHub writes require the `allow_github_writes` permission (default off) for agent tools, and API writes use two-step prepare/execute operation ids that are single-use, expire after 10 minutes, are bound to the project they were prepared for, and re-check token scopes (`repo`/`public_repo`) before executing. Tokens are never exposed to agents or returned by the API.
- The browser runtime (playwright-core + Chromium) is staged into `resources/browser` at packaging time or provisioned into the data directory by `scripts/provision-browser-runtime.ps1`; detection reports the source honestly and automation remains unavailable (never faked) when the runtime is absent. Browser runs use a fresh incognito context per run and are audited (`browser.run`).

### Filesystem

- All agent and project file paths are resolved against the project root; escapes are rejected.
- `.git`, `.nexus`, `.env`, `.env.local`, `.env.production`, private keys, `credentials.json`, and `secrets.json` are protected from agent writes.
- Secret files are also blocked from agent reads.
- Writes create timestamped backups before overwriting.
- Project root cannot be overwritten or deleted.

### Commands

- Destructive commands (`rm -rf /`, `mkfs`, `format c:`, `shutdown`, registry deletion, etc.) are always blocked.
- Shell operators require approval outside full-access mode, including when a safe-list prefix is present.
- Safe mode permits only a fixed read-only/build/test allowlist; other commands require explicit approval.
- Approval decisions are persisted and audited.
- Command environment removes `NEXUS_API_TOKEN`.

### Extensions

- Skills declare permissions in frontmatter; imported skills are copied into the user data directory and never executed automatically.
- MCP servers require explicit configuration; connection tests report errors without exposing secrets.
- Marketplace installation is not implemented, so untrusted remote packages cannot be installed through this build.

### Audit and recovery

- Project, file, command, approval, agent, skill, and workflow actions write audit events.
- Agent runs and tool outputs are persisted for inspection.
- File backups support recovery; Git history is never reset automatically.

## Known gaps

- API keys are encrypted in SQLite, not stored in Windows Credential Manager. Database schema is managed by Alembic migrations (`services/api/migrations/`); pre-Alembic databases are stamped at head only after their repaired schema is verified against the models, and a failed migration whose schema remains incomplete now aborts startup loudly instead of running on drifted tables.
- Browser automation (SSRF-guarded Chromium runs), Windows Computer Use (allowlist + confirmation + persisted emergency stop) and GitHub API integration (env-only tokens, single-use prepare/execute writes) are implemented as described above; their live/cloud paths are not yet validated with real credentials.
- The installer bundles a frozen PyInstaller backend (no system Python needed) and a portable Node.js 22 runtime for PTC batch execution; the Node binary is fetched at packaging time by `scripts/fetch-node-runtime.ps1`.
- In development (`npm run dev:web`) the API token is unset and the API is unauthenticated: it stays bound to loopback (Vite now binds `127.0.0.1` only) and must never be exposed on a network.
- The Fernet master key lives in the `secrets/` data directory, ACL-restricted to the current Windows user (`icacls`, inheritance removed) or `0o700`/`0o600` on POSIX. This protects against other local accounts, not against compromise of the user account itself.
- No public security audit has been performed.

## Hardening recommendations

- Keep the API bound to loopback and do not expose it to a network.
- Use full-disk encryption on machines storing provider credentials.
- Review custom commands and skills before enabling them.
- Prefer local models for private code.
- Run untrusted projects in a container or separate OS user when possible.
