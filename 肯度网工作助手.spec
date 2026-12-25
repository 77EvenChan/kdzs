# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['app_web.py'],
    pathex=[],
    binaries=[],
    datas=[('webui', 'webui'), ('app_icon.ico', '.'), ('app_icon.png', '.')],
    hiddenimports=['v76_categories', 'v76_scoring', 'v76_export', 'v76_service', 'v76_routes', 'v76_enrich', 'tray'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='肯度助手',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['app_icon.ico'],
    version='version_info.txt',
)
