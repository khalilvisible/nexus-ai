# NEXUS AI environment check (Windows PowerShell 5.1+ or PowerShell 7+)
$ErrorActionPreference = "Stop"

function Test-Command($Name) {
    return $null -ne (Get-Command $Name -ErrorAction SilentlyContinue)
}

Write-Host "NEXUS AI environment check" -ForegroundColor Green

if (-not (Test-Command "python")) {
    Write-Host "[FAIL] Python 3.11+ not found on PATH" -ForegroundColor Red
    exit 1
}
$pythonVersion = python --version 2>&1
Write-Host "[OK]   $pythonVersion"

if (-not (Test-Command "node")) {
    Write-Host "[FAIL] Node.js 20.19+ not found on PATH" -ForegroundColor Red
    exit 1
}
$nodeVersion = node --version
Write-Host "[OK]   Node.js $nodeVersion"

if (-not (Test-Command "git")) {
    Write-Host "[WARN] Git not found; Git integration will be unavailable" -ForegroundColor Yellow
} else {
    $gitVersion = git --version
    Write-Host "[OK]   $gitVersion"
}

if (Test-Command "ollama") {
    Write-Host "[OK]   Ollama detected: $(ollama --version 2>&1)"
} else {
    Write-Host "[INFO] Ollama not found; cloud or other local providers can still be used" -ForegroundColor DarkGray
}

Write-Host "Environment check complete." -ForegroundColor Green
