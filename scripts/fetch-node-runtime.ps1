# Downloads a portable Node.js 22 runtime into services/api/node-runtime/
# (gitignored) so electron-builder can bundle it as resources/node/.
# PTC batch execution needs Node 22+ for its --permission sandbox; without
# this step the packaged app degrades gracefully (run_batch reports that
# Node.js is missing) instead of failing.
$ErrorActionPreference = "Stop"

$NodeVersion = if ($env:NEXUS_NODE_VERSION) { $env:NEXUS_NODE_VERSION } else { "22.14.0" }
$Root = Split-Path -Parent $PSScriptRoot
$TargetDir = Join-Path $Root "services/api/node-runtime"
$NodeExe = Join-Path $TargetDir "node.exe"

if (Test-Path $NodeExe) {
    Write-Host "Node runtime already present: $NodeExe"
    & $NodeExe --version
    return
}

$ZipName = "node-v$NodeVersion-win-x64.zip"
$Url = "https://nodejs.org/dist/v$NodeVersion/$ZipName"
$ZipPath = Join-Path $env:TEMP $ZipName
$ExtractDir = Join-Path $env:TEMP "nexus-node-v$NodeVersion"

Write-Host "Downloading $Url"
Invoke-WebRequest -Uri $Url -OutFile $ZipPath
if (Test-Path $ExtractDir) { Remove-Item $ExtractDir -Recurse -Force }
Expand-Archive -Path $ZipPath -DestinationPath $ExtractDir

$SourceExe = Join-Path $ExtractDir "node-v$NodeVersion-win-x64/node.exe"
New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
Copy-Item $SourceExe $NodeExe -Force
Write-Host "Bundled Node runtime: $NodeExe"
& $NodeExe --version
