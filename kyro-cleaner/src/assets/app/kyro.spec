# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

datas = [('bg.jpg', '.'), ('kyro.ico', '.'), ('logo.png', '.'), ('EULA.txt', '.')]
datas += collect_data_files('customtkinter')


a = Analysis(
    ['kyro.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=['kyro_ui', 'kyro_cleaner', 'kyro_memory', 'kyro_settings',
                   'pystray', 'pystray._win32'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['numpy', 'yaml', 'setuptools', 'pip'],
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
    name='KYRO Cleaner',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    uac_admin=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['kyro.ico'],
    version='kyro_version.txt',
)
