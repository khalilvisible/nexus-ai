param(
  [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "Programs\NEXUS AI"),
  [int]$TimeoutSeconds = 90
)

$ErrorActionPreference = "Stop"

$Exe = Join-Path $InstallDir "NEXUS AI.exe"
if (-not (Test-Path $Exe)) {
  throw "Installed application not found: $Exe"
}

$Result = Join-Path $env:TEMP "nexus-smoke-result-$PID.json"
$DataDir = Join-Path $env:TEMP "nexus-smoke-data-$PID"
Remove-Item $Result -ErrorAction SilentlyContinue

$env:NEXUS_SMOKE_TEST = "1"
$env:NEXUS_SMOKE_RESULT = $Result
$env:NEXUS_DATA_DIR = $DataDir
# ELECTRON_RUN_AS_NODE=1 (leaked from some dev/CI shells) makes the
# Electron binary behave as plain Node and exit without running main.
$PreviousRunAsNode = $env:ELECTRON_RUN_AS_NODE
Remove-Item Env:\ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue

# NOTE: do not pass --disable-gpu here; current Electron rejects it as a
# bad option before main runs. Smoke mode already disables hardware
# acceleration via app.disableHardwareAcceleration() in main.cjs.
$App = Start-Process -FilePath $Exe -PassThru
try {
  $Deadline = (Get-Date).AddSeconds($TimeoutSeconds)
  while ((Get-Date) -lt $Deadline -and -not (Test-Path $Result)) {
    if ($App.HasExited) { break }
    Start-Sleep -Milliseconds 500
  }
  if (-not (Test-Path $Result)) {
    throw "NEXUS AI did not write a smoke result. Exit code: $($App.ExitCode)"
  }
  $Payload = Get-Content $Result -Raw | ConvertFrom-Json
  if (-not $Payload.ok) {
    throw "Packaged application smoke test failed: $($Payload.error)"
  }
  if (-not (Test-Path (Join-Path $DataDir "database"))) {
    throw "Backend did not initialize its data directory under $DataDir"
  }
  Write-Host "Packaged application smoke test passed: $($Payload | ConvertTo-Json -Compress)"
}
finally {
  Stop-Process -Id $App.Id -Force -ErrorAction SilentlyContinue
  if ($null -ne $PreviousRunAsNode) { $env:ELECTRON_RUN_AS_NODE = $PreviousRunAsNode }
  Remove-Item Env:\NEXUS_SMOKE_TEST -ErrorAction SilentlyContinue
  Remove-Item Env:\NEXUS_SMOKE_RESULT -ErrorAction SilentlyContinue
  Remove-Item Env:\NEXUS_DATA_DIR -ErrorAction SilentlyContinue
}
