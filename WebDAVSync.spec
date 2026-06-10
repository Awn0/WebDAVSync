# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller 打包配置 - WebDAV Sync
"""
import os
import sys

block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('icon.ico', '.'),
    ],
    hiddenimports=[
        # WebDAV
        'webdav3',
        'webdav3.client',
        'webdav3.exceptions',
        # Watchdog
        'watchdog',
        'watchdog.observers',
        'watchdog.events',
        # APScheduler
        'apscheduler',
        'apscheduler.schedulers',
        'apscheduler.schedulers.background',
        'apscheduler.triggers',
        'apscheduler.triggers.cron',
        # XML
        'lxml',
        'lxml.etree',
        'lxml._elementpath',
        # HTTP
        'requests',
        'dateutil',
        'dateutil.parser',
        # qfluentwidgets 完整模块
        'qfluentwidgets',
        'qfluentwidgets.common',
        'qfluentwidgets.common.config',
        'qfluentwidgets.common.style_sheet',
        'qfluentwidgets.common.icon',
        'qfluentwidgets.common.font',
        'qfluentwidgets.components',
        'qfluentwidgets.components.widgets',
        'qfluentwidgets.components.navigation',
        'qfluentwidgets.window',
        # GUI 模块
        'gui',
        'gui.main_window',
        'gui.styles',
        'gui.heatmap',
        'gui.time_picker',
        'gui.progress',
        # 其他
        'darkdetect',
        're',  # webdav_client 中使用
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'matplotlib',
        'numpy',
        'scipy',
        'pandas',
        'IPython',
        'notebook',
        'pytest',
        'pip',
        'setuptools',
        'wheel',
        'sqlalchemy',
        'PIL',
        'cffi',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='WebDAVSync',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,   # 不显示控制台窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='icon.ico',
)
