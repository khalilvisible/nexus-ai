# Install NEXUS AI Python API dependencies (Windows PowerShell 5.1+ or PowerShell 7+)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Api = Join-Path $Root "services/api"

python -m pip install --upgrade pip
python -m pip install -e "$Api[dev]"
Write-Host "NEXUS AI API dependencies installed." -ForegroundColor Green
