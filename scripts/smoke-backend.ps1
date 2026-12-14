param(
  [int]$Port = 8791
)

$ErrorActionPreference = "Stop"

$Exe = Join-Path $PSScriptRoot "../services/api/dist/nexus-api/nexus-api.exe"
if (-not (Test-Path $Exe)) {
  throw "Backend runtime not found. Run scripts/build-backend.ps1 first."
}

$env:NEXUS_PORT = "$Port"
$env:NEXUS_DATA_DIR = Join-Path $env:TEMP "nexus-smoke-$PID"
$Process = Start-Process -FilePath $Exe -PassThru -WindowStyle Hidden

try {
  Start-Sleep -Seconds 8
  $Health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 10
  if ($Health.app -ne "NEXUS AI") {
    throw "Unexpected health payload: $($Health | ConvertTo-Json -Compress)"
  }
  Write-Host "Backend smoke test passed: $($Health | ConvertTo-Json -Compress)"
}
finally {
  Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
}
