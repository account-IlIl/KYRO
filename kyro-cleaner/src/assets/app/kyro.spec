# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

import glob
import os

datas = [('bg_head.png', '.'), ('logo_260.png', '.'), ('splash_bg.png', '.'),
         ('logo_66.png', '.'), ('logo_96.png', '.'), ('logo_32.png', '.'),
         ('kyro.ico', '.')]
datas += [(p, '.') for p in glob.glob('icon_*.png')]
datas += [(p, '.') for p in ('bg_backdrop_wide.png', 'bg_backdrop_tall.png',
                             'bg_backdrop_sq.png') if os.path.exists(p)]
datas += collect_data_files('customtkinter')


a = Analysis(
    ['kyro.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=['kyro_ui', 'kyro_cleaner', 'kyro_memory', 'kyro_settings',
                   'kyro_tray', 'kyro_updater'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PIL', 'pystray', 'numpy', 'yaml', 'setuptools', 'pkg_resources',
              'pip', 'unittest', 'doctest', 'pydoc', 'sqlite3',
              'xml', 'xmlrpc', 'test'],
    noarchive=False,
    optimize=2,
)

# tcl/tk ships editors, demos and link libraries the app never opens
DROP_DIRS = ('tcl/tix8.4.3', 'tcl/nmake', 'tcl/tcl8/', 'tcl/demos', 'tcl/msgs')
DROP_TAIL = ('.lib', '.sh', 'Config.sh')


def _keep(entry):
    name = entry[0].replace('\\', '/')
    if name.startswith(DROP_DIRS):
        return False
    return not name.endswith(DROP_TAIL)


a.datas = [d for d in a.datas if _keep(d)]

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
