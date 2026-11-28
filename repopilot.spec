# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for the RepoPilot desktop app.

Build from the repository root:

    pip install pyinstaller
    pyinstaller repopilot.spec

The windowed build is written to ``dist/RepoPilot/RepoPilot.exe``.
"""

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("keyring.backends") + ["PySide6.QtSvg"]

a = Analysis(
    ["main.py"],
    pathex=["src", "."],
    binaries=[],
    datas=[("assets", "assets"), ("docs", "docs")],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RepoPilot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="RepoPilot",
)
