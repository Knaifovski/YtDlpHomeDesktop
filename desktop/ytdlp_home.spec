# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for YtDlpHomeDesktop (macOS arm64 and Windows x64)."""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
VENDOR = ROOT / "desktop" / "vendor"
ASSETS = ROOT / "desktop" / "assets"

datas = [
    (str(ROOT / "app" / "static"), "app/static"),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    (str(ROOT / "licenses"), "licenses"),
]
datas += collect_data_files("webview")
if VENDOR.is_dir():
    datas.append((str(VENDOR), "vendor"))
for asset_name in ("icon.png", "icon.ico"):
    asset_path = ASSETS / asset_name
    if asset_path.is_file():
        datas.append((str(asset_path), "assets"))

hiddenimports = collect_submodules("uvicorn") + collect_submodules("webview")
if sys.platform == "darwin":
    hiddenimports += ["webview.platforms.cocoa"]
elif sys.platform.startswith("win"):
    hiddenimports += [
        "webview.platforms.edgechromium",
        "webview.platforms.win32",
        "webview.platforms.winforms",
    ]

icon_file = None
if sys.platform == "darwin" and (ASSETS / "icon.icns").is_file():
    icon_file = str(ASSETS / "icon.icns")
elif sys.platform.startswith("win") and (ASSETS / "icon.ico").is_file():
    icon_file = str(ASSETS / "icon.ico")

a = Analysis(
    [str(ROOT / "desktop" / "launcher.py")],
    pathex=[str(ROOT)],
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
    name="YtDlpHomeDesktop",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_file if sys.platform.startswith("win") else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="YtDlpHomeDesktop",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="YtDlpHomeDesktop.app",
        icon=icon_file,
        bundle_identifier="local.ytdlphome.desktop",
        info_plist={
            "CFBundleName": "YtDlpHomeDesktop",
            "CFBundleDisplayName": "YtDlpHomeDesktop",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
        },
    )
