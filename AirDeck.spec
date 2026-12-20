# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

datas = [('assets/airdeck.ico', 'assets'), ('assets/airdeck.png', 'assets')]
datas += collect_data_files('customtkinter')
binaries = []
hiddenimports = ['pystray._win32', 'PIL._tkinter_finder']

version_info = VSVersionInfo(
    ffi=FixedFileInfo(
        filevers=(2, 3, 1, 0),
        prodvers=(2, 3, 1, 0),
        mask=0x3F,
        flags=0x0,
        OS=0x40004,
        fileType=0x1,
        subtype=0x0,
        date=(0, 0),
    ),
    kids=[
        StringFileInfo(
            [
                StringTable(
                    '040904B0',
                    [
                        StringStruct('CompanyName', 'wiseunion5'),
                        StringStruct('FileDescription', 'AirDeck - Virtual Android Controller'),
                        StringStruct('FileVersion', '2.3.1.0'),
                        StringStruct('InternalName', 'AirDeck'),
                        StringStruct('LegalCopyright', 'Copyright (c) 2026 wiseunion5 (MIT License)'),
                        StringStruct('OriginalFilename', 'AirDeck.exe'),
                        StringStruct('ProductName', 'AirDeck'),
                        StringStruct('ProductVersion', '2.3.1'),
                    ],
                )
            ]
        ),
        VarFileInfo([VarStruct('Translation', [1033, 1200])]),
    ],
)

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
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
    name='AirDeck',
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
    icon=['assets/airdeck.ico'],
    version=version_info,
)
