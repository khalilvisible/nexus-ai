<#
.SYNOPSIS
  Provision the production browser runtime for NEXUS AI (Milestone 0.4.0 Phase D):
  playwright-core (from the desktop workspace) and a Chromium headless shell
  downloaded from the Playwright CDN into the data directory
  (browser-runtime/). The backend detects this layout at runtime; nothing is
  executed except the browser binary during later browser automation runs.

.PARAMETER DataDir
  NEXUS data directory. Defaults to $env:NEXUS_DATA_DIR or %LOCALAPPDATA%\NEXUS-AI-DATA.
#>
param(
  [string]$DataDir = $env:NEXUS_DATA_DIR
)
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
if (-not $DataDir) { $DataDir = Join-Path $env:LOCALAPPDATA "NEXUS-AI-DATA" }
$Target = Join-Path $DataDir "browser-runtime"
New-Item -ItemType Directory -Force -Path $Target | Out-Null
Write-Host "Browser runtime target: $Target"

# 1) playwright-core from the workspace (npm workspaces hoist to the repo root).
$PwCoreSrc = Join-Path $Root "apps/desktop/node_modules/playwright-core"
if (-not (Test-Path $PwCoreSrc)) { $PwCoreSrc = Join-Path $Root "node_modules/playwright-core" }
if (Test-Path $PwCoreSrc) {
  $PwCoreDst = Join-Path $Target "node_modules/playwright-core"
  if (Test-Path $PwCoreDst) { Remove-Item -Recurse -Force $PwCoreDst }
  New-Item -ItemType Directory -Force -Path (Split-Path $PwCoreDst) | Out-Null
  Copy-Item -Recurse $PwCoreSrc $PwCoreDst
  $ver = (Get-Content (Join-Path $PwCoreSrc "package.json") -Raw | ConvertFrom-Json).version
  Write-Host "playwright-core $ver staged -> $PwCoreDst"
} else {
  Write-Warning "playwright-core not found (run npm install at the repo root first); skipped."
}

# 2) Chromium headless shell matching the playwright-core revision.
$BrowsersJson = Join-Path $PwCoreSrc "browsers.json"
$ShellDir = Join-Path $Target "chromium-headless-shell"
if ((Test-Path $BrowsersJson) -and -not (Test-Path (Join-Path $ShellDir "chrome-headless-shell.exe")) -and -not (Get-ChildItem -Recurse -Filter "chrome-headless-shell.exe" $ShellDir -ErrorAction SilentlyContinue)) {
  $browsers = (Get-Content $BrowsersJson -Raw | ConvertFrom-Json).browsers
  $entry = $browsers | Where-Object { $_.name -in @("chromium-headless-shell", "chromium") } | Select-Object -First 1
  if (-not $entry) { throw "playwright-core browsers.json has no chromium entry" }
  $rev = $entry.revision
  # Prefer an existing local Playwright cache build (offline-friendly).
  $CacheRoot = Join-Path $env:LOCALAPPDATA "ms-playwright"
  $CacheSrc = @("chromium_headless_shell-$rev", "chromium-$rev") |
    ForEach-Object { Join-Path $CacheRoot $_ } |
    Where-Object { Test-Path $_ } | Select-Object -First 1
  if ($CacheSrc) {
    Copy-Item -Recurse "$CacheSrc/*" $ShellDir
    Write-Host "Chromium revision $rev copied from local cache $CacheSrc -> $ShellDir"
    Write-Host "Done. The backend reports this runtime via GET /api/browser/capabilities."
    return
  }
  $urls = @(
    "https://cdn.playwright.dev/dbazure/download/playwright/builds/chromium/$rev/chromium-headless-shell-win64.zip",
    "https://cdn.playwright.dev/dbazure/download/playwright/builds/chromium/$rev/chromium-win64.zip",
    "https://playwright.azureedge.net/builds/chromium/$rev/chromium-headless-shell-win64.zip"
  )
  New-Item -ItemType Directory -Force -Path $ShellDir | Out-Null
  $zip = Join-Path $Target "chromium-$rev.zip"
  $downloaded = $false
  foreach ($url in $urls) {
    try {
      Write-Host "Downloading $url"
      Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
      $downloaded = $true
      break
    } catch {
      Write-Warning "Download failed ($url): $($_.Exception.Message)"
    }
  }
  if (-not $downloaded) { throw "Could not download Chromium revision $rev from any Playwright CDN mirror" }
  Expand-Archive -Path $zip -DestinationPath $ShellDir -Force
  Remove-Item $zip -Force
  Write-Host "Chromium revision $rev extracted -> $ShellDir"
} else {
  Write-Host "Chromium headless shell already present under $ShellDir"
}

Write-Host "Done. The backend reports this runtime via GET /api/browser/capabilities."
