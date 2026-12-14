# NEXUS AI — Windows validation checklist

Use this checklist on a clean Windows 11 VM (or a test PC) to verify milestone `0.2.0`.
Do not install Python on the VM: the installer bundles the backend runtime.

## 1. Produce the installer

Preferred: run the GitHub Actions workflow.

```powershell
gh workflow run windows-build.yml --ref main
gh run watch
gh run download --name NEXUS-AI-Windows-installer
```

Alternative, on a Windows build machine with Python 3.11, Node 22, and Git:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build-windows.ps1
```

Expected artifact: `apps/desktop/release/NEXUS-AI-Setup-0.2.0.exe`.

## 2. Clean installation

- [ ] Snapshot the VM or note the baseline state.
- [ ] Confirm `python --version` and `py --version` are **not** available.
- [ ] Run the installer as a standard user (per-user install).
- [ ] If SmartScreen shows "Unknown publisher", confirm this is the expected unsigned build
      (or use a code-signed build with `CSC_LINK`/`CSC_KEY_PASSWORD`).
- [ ] Verify the desktop shortcut and Start menu entry exist.
- [ ] Verify the installed application icon is the NEXUS AI icon.
- [ ] Confirm the install directory contains `resources\backend\nexus-api.exe`,
      `resources\renderer\index.html`, and `resources\node\node.exe` (bundled
      Node 22 runtime for PTC batch execution; fetch it at build time with
      `scripts/fetch-node-runtime.ps1`).
- [ ] Confirm no `python.exe` is required from the system PATH.

## 3. First launch

Automated packaged-app smoke test (works from a normal user session):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/smoke-installed-app.ps1
```

It launches the installed app with `NEXUS_SMOKE_TEST=1`, waits for the bundled backend,
and verifies that the data directory is initialized. The GitHub Actions Windows job runs
the same check after a silent install; that job still does not replace the manual UI steps
below.

- [ ] Launch NEXUS AI from the desktop shortcut.
- [ ] Confirm the window opens and the dashboard renders.
- [ ] Confirm the backend starts automatically (dashboard shows healthy).
- [ ] Open **Settings → Diagnostics**:
  - [ ] Backend status is healthy.
  - [ ] Runtime mode reports packaged mode.
  - [ ] Data and log paths point under `%APPDATA%\NEXUS AI`.
  - [ ] The backend log tail is populated.
- [ ] Check Task Manager: exactly one `nexus-api.exe` process.
- [ ] Close the application and confirm `nexus-api.exe` exits (no orphan).

Capture if anything fails:

```powershell
Get-Process | Where-Object { $_.ProcessName -like "*nexus*" } | Format-List
Get-Content "$env:APPDATA\NEXUS AI\logs\backend.log" -Tail 100
```

## 4. PTC batch execution (bundled Node)

- [ ] With no system Node.js on PATH, ask the agent to run a `run_batch` script
      that writes a file (e.g. in a scratch project) and confirm the file exists.
- [ ] In **Settings → Diagnostics / System**, confirm the Node tool version is
      reported (it must resolve the bundled `resources\node\node.exe`).
- [ ] If Node is genuinely unavailable, confirm `run_batch` fails with an
      actionable "Node.js 22+ is required" message instead of a stack trace,
      and that other agent tools still work.

## 5. Real AI validation

- [ ] Install Ollama for Windows and pull a small model (`ollama pull qwen2.5:0.5b`).
- [ ] In NEXUS AI, open **Settings → Providers** and run discovery.
- [ ] Confirm Ollama is listed as connected and the installed model appears.
- [ ] Confirm remote providers without API keys are reported as unavailable
      (not as usable models).
- [ ] Select the Ollama model and send a prompt in **AI Chat**.
- [ ] Confirm the response streams token by token.
- [ ] Ask the agent to create a small project file and confirm the file exists on disk.
- [ ] Stop Ollama and confirm the UI reports the provider as unavailable instead of
      showing a fabricated success.

## 6. Persistence and restart

- [ ] Create a project in a folder outside the install directory.
- [ ] Create a chat session and save a checkpoint.
- [ ] Close the application completely.
- [ ] Relaunch and confirm the project, session, and memory are still present.
- [ ] Confirm the SQLite database and logs live under `%APPDATA%\NEXUS AI`, not in
      `Program Files` or a temporary folder.

## 7. Upgrade and uninstall

- [ ] Install the next build over the existing installation.
- [ ] Confirm projects, sessions, memory, and settings survive the upgrade.
- [ ] Uninstall NEXUS AI.
- [ ] Confirm shortcuts are removed.
- [ ] Confirm `%APPDATA%\NEXUS AI\data` and `logs` are preserved by default
      (`deleteAppDataOnUninstall` is `false`).
- [ ] Confirm no `nexus-api.exe` process remains.

## 8. Evidence to record

For each section, attach screenshots and the output of:

```powershell
Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*" |
  Where-Object { $_.DisplayName -like "*NEXUS*" } |
  Select-Object DisplayName, DisplayVersion, InstallLocation
Get-Content "$env:APPDATA\NEXUS AI\logs\backend.log" -Tail 200
```

Record pass/fail per item in `TEST_REPORT.md` and update
`IMPLEMENTATION_STATUS.md` only after the artifact has actually been tested.

Also record: the installer's SHA-256 (`Get-FileHash`), the exact Windows build
(`winver`), whether Node/Python were present on the machine, and the output of
`resources\node\node.exe --version` from the installed layout.
