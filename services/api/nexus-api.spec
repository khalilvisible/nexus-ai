# -*- mode: python ; coding: utf-8 -*-
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

spec_dir = os.path.dirname(os.path.abspath(SPEC))

hiddenimports = [
    *collect_submodules("app"),
    *collect_submodules("uvicorn"),
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
]

_migration_files = [
    (
        os.path.join(root, name),
        os.path.join("migrations", os.path.relpath(root, os.path.join(spec_dir, "migrations"))),
    )
    for root, _dirs, names in os.walk(os.path.join(spec_dir, "migrations"))
    if "__pycache__" not in root
    for name in names
    if not name.endswith((".pyc", ".pyo"))
]

datas = [
    (os.path.join(spec_dir, "app/services/batch_runtime.mjs"), "app/services"),
    (os.path.join(spec_dir, "app/services/browser_runner.mjs"), "app/services"),
    (os.path.join(spec_dir, "alembic.ini"), "."),
    *_migration_files,
    *collect_data_files("mcp"),
    *collect_data_files("certifi"),
    *collect_data_files("alembic"),
]

a = Analysis(
    ["backend_entry.py"],
    pathex=[spec_dir],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="nexus-api",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(spec_dir, "../../apps/desktop/build/icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="nexus-api",
)
