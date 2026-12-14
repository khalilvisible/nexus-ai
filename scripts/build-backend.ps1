$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Venv = "$Root/services/api/.venv-build"

# Prefer the py launcher: bare `python` is often the Microsoft Store stub.
$PyLauncher = "python"
if (Get-Command py -ErrorAction SilentlyContinue) { $PyLauncher = "py" }

if (-not (Test-Path "$Venv/Scripts/python.exe")) {
  if ($PyLauncher -eq "py") { py -3 -m venv $Venv } else { python -m venv $Venv }
}

& "$Venv/Scripts/python.exe" -m pip install --upgrade pip
& "$Venv/Scripts/python.exe" -m pip install `
  -e "$Root/services/api[dev]" `
  "pyinstaller>=6.10" `
  "pyinstaller-hooks-contrib>=2024.8"

if (-not (Test-Path "$Root/apps/desktop/build/icon.ico")) {
  & "$Venv/Scripts/python.exe" "$Root/scripts/make-icon.py"
}

Push-Location "$Root/services/api"
try {
  & "$Venv/Scripts/python.exe" -m PyInstaller --noconfirm --clean nexus-api.spec
}
finally {
  Pop-Location
}

# Stage the production browser runtime (Milestone 0.4.0 Phase D):
# playwright-core from the desktop workspace + Chromium headless shell from
# the Playwright cache (or a previously provisioned data-dir runtime).
# electron-builder packages services/api/browser-runtime as resources/browser.
$BrowserRuntime = "$Root/services/api/browser-runtime"
$PwCoreSrc = "$Root/apps/desktop/node_modules/playwright-core"
if (-not (Test-Path $PwCoreSrc)) { $PwCoreSrc = "$Root/node_modules/playwright-core" }
if (Test-Path $PwCoreSrc) {
  $PwCoreDst = "$BrowserRuntime/node_modules/playwright-core"
  if (Test-Path $PwCoreDst) { Remove-Item -Recurse -Force $PwCoreDst }
  New-Item -ItemType Directory -Force -Path (Split-Path $PwCoreDst) | Out-Null
  Copy-Item -Recurse $PwCoreSrc $PwCoreDst
  Write-Host "Staged playwright-core -> $PwCoreDst"
} else {
  Write-Warning "playwright-core not found in node_modules; browser runtime will be incomplete"
}
$ShellDst = "$BrowserRuntime/chromium-headless-shell"
$ShellPresent = (Get-ChildItem -Recurse -Filter "chrome-headless-shell.exe" $ShellDst -ErrorAction SilentlyContinue)
if (-not $ShellPresent) {
  $CacheRoot = Join-Path $env:LOCALAPPDATA "ms-playwright"
  $ShellSrc = Get-ChildItem -Directory $CacheRoot -Filter "chromium_headless_shell-*" -ErrorAction SilentlyContinue |
    Sort-Object Name -Descending | Select-Object -First 1
  if ($ShellSrc) {
    New-Item -ItemType Directory -Force -Path $ShellDst | Out-Null
    Copy-Item -Recurse "$($ShellSrc.FullName)/*" $ShellDst
    Write-Host "Staged Chromium headless shell -> $ShellDst"
  } else {
    Write-Warning "No Chromium headless shell in the ms-playwright cache; run scripts/provision-browser-runtime.ps1"
  }
}
