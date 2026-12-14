$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot

& "$PSScriptRoot/build-backend.ps1"
& "$PSScriptRoot/fetch-node-runtime.ps1"

Push-Location $Root
try {
  npm ci
  npm run typecheck
  npm run test:ui
  npm run build
  npm run package:win -w "@nexus/desktop"
}
finally {
  Pop-Location
}

Write-Host "Installer: $Root/apps/desktop/release/NEXUS-AI-Setup-0.2.0.exe"
