$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Venv = "$Root/services/api/.venv-build"

if (-not (Test-Path "$Venv/Scripts/python.exe")) {
  python -m venv $Venv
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
